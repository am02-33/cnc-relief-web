import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter
import trimesh
import os

# 이미지를 이 크기 이하로 자동 축소 (메모리/속도 보호)
MAX_DIM = 300


def _save_debug_gray(arr_01: np.ndarray, path: str):
    flipped = np.flipud(arr_01)
    img = Image.fromarray((np.clip(flipped, 0, 1) * 255).astype(np.uint8), mode="L")
    img.save(path)


def _build_mesh(z: np.ndarray) -> trimesh.Trimesh:
    """
    높이맵 z (H×W float) 로 완전 밀폐 solid mesh를 생성합니다.
    Python 루프 없이 numpy 벡터 연산만 사용 → 빠르고 메모리 효율적.
    """
    H, W = z.shape

    # ── 버텍스 ─────────────────────────────────────
    cols_1d = np.arange(W, dtype=np.float32)
    rows_1d = np.arange(H, dtype=np.float32)
    col_g, row_g = np.meshgrid(cols_1d, rows_1d)   # (H, W)

    flat_col = col_g.ravel()
    flat_row = row_g.ravel()
    flat_z   = z.ravel()
    zeros    = np.zeros(H * W, dtype=np.float32)

    top_verts = np.stack([flat_col, flat_row, flat_z], axis=1)   # (H*W, 3)
    bot_verts = np.stack([flat_col, flat_row, zeros],  axis=1)   # (H*W, 3)
    verts = np.vstack([top_verts, bot_verts]).astype(np.float32)  # (2HW, 3)

    offset = H * W   # bot 버텍스 시작 인덱스

    # ── 인덱스 헬퍼 ────────────────────────────────
    def top(r, c): return r * W + c
    def bot(r, c): return offset + r * W + c

    faces_list = []

    # ── 상단 면 (+Z 법선) ──────────────────────────
    rr, cc = np.meshgrid(np.arange(H-1), np.arange(W-1), indexing='ij')
    rr, cc = rr.ravel(), cc.ravel()
    tl = top(rr,   cc);   tr = top(rr,   cc+1)
    bl = top(rr+1, cc);   br = top(rr+1, cc+1)
    faces_list.append(np.stack([tl, tr, bl], axis=1))
    faces_list.append(np.stack([tr, br, bl], axis=1))

    # ── 하단 면 (-Z 법선) ──────────────────────────
    tl = bot(rr,   cc);   tr = bot(rr,   cc+1)
    bl = bot(rr+1, cc);   br = bot(rr+1, cc+1)
    faces_list.append(np.stack([tl, bl, tr], axis=1))
    faces_list.append(np.stack([tr, bl, br], axis=1))

    # ── Front 벽 row=0, -Y 법선 ────────────────────
    c = np.arange(W-1)
    t0 = top(0, c);   t1 = top(0, c+1)
    b0 = bot(0, c);   b1 = bot(0, c+1)
    faces_list.append(np.stack([t0, b0, t1], axis=1))
    faces_list.append(np.stack([t1, b0, b1], axis=1))

    # ── Back 벽 row=H-1, +Y 법선 ───────────────────
    t0 = top(H-1, c);  t1 = top(H-1, c+1)
    b0 = bot(H-1, c);  b1 = bot(H-1, c+1)
    faces_list.append(np.stack([t0, t1, b0], axis=1))
    faces_list.append(np.stack([t1, b1, b0], axis=1))

    # ── Left 벽 col=0, -X 법선 ─────────────────────
    r = np.arange(H-1)
    t0 = top(r,   0);  t1 = top(r+1, 0)
    b0 = bot(r,   0);  b1 = bot(r+1, 0)
    faces_list.append(np.stack([t0, t1, b0], axis=1))
    faces_list.append(np.stack([t1, b1, b0], axis=1))

    # ── Right 벽 col=W-1, +X 법선 ──────────────────
    t0 = top(r,   W-1);  t1 = top(r+1, W-1)
    b0 = bot(r,   W-1);  b1 = bot(r+1, W-1)
    faces_list.append(np.stack([t0, b0, t1], axis=1))
    faces_list.append(np.stack([t1, b0, b1], axis=1))

    faces = np.vstack(faces_list).astype(np.int32)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def image_to_stl(
    input_path: str,
    output_path: str,
    mode: str = "engrave",
    smoothing_sigma: float = 3.0,
    min_height: float = 0.0,
    max_height: float = 10.0,
    base_thickness: float = 18.0,
    sigma_large: float = 6.0,
    sigma_small: float = 1.5,
    shape_strength: float = 0.85,
    detail_strength: float = 0.15,
    dark_line_limit: float = 0.25,
    portrait_gamma: float = 0.8,
    dark_floor: float = 0.45,
    dark_threshold: float = 0.35,
    dark_detail_strength: float = 0.05,
    dark_line_raise_enabled: bool = True,
    dark_line_raise_strength: float = 0.5,
    dark_line_width: float = 1.5,
) -> dict:

    # ──────────────────────────────────────────────
    # Step 1: 로드 + 리사이즈 (MAX_DIM 이하)
    # ──────────────────────────────────────────────
    img = Image.open(input_path).convert("L")
    orig_w, orig_h = img.size
    if max(orig_w, orig_h) > MAX_DIM:
        scale   = MAX_DIM / max(orig_w, orig_h)
        new_w   = max(2, int(orig_w * scale))
        new_h   = max(2, int(orig_h * scale))
        img     = img.resize((new_w, new_h), Image.LANCZOS)
        print(f"[resize] {orig_w}×{orig_h} → {new_w}×{new_h}")

    pixels = np.array(img, dtype=np.float32) / 255.0
    H, W   = pixels.shape
    print(f"[image_to_stl] 최종 크기 {W}×{H}, mode={mode}")

    # ──────────────────────────────────────────────
    # Step 2: 상하 반전
    # ──────────────────────────────────────────────
    pixels = np.flipud(pixels)

    # ──────────────────────────────────────────────
    # Step 3: 모드별 heightmap 계산
    # ──────────────────────────────────────────────
    if mode == "engrave":
        smoothed  = gaussian_filter(pixels, sigma=smoothing_sigma)
        inverted  = 1.0 - smoothed
        lo, hi    = inverted.min(), inverted.max()
        processed = (inverted - lo) / (hi - lo + 1e-6)

    elif mode == "emboss":
        smoothed  = gaussian_filter(pixels, sigma=smoothing_sigma)
        lo, hi    = smoothed.min(), smoothed.max()
        processed = (smoothed - lo) / (hi - lo + 1e-6)

    elif mode == "portrait_emboss":
        dbg = output_path.replace("_output.stl", "")

        print("=" * 55)
        print(f"  dark_line_raise_enabled  = {dark_line_raise_enabled}")
        print(f"  dark_line_raise_strength = {dark_line_raise_strength}")
        print(f"  dark_line_width          = {dark_line_width}")
        print(f"  dark_threshold           = {dark_threshold}")
        print(f"  dark_floor               = {dark_floor}")
        print(f"  pixels min/max           = {pixels.min():.3f}/{pixels.max():.3f}")

        # (1) 블렌딩
        large_shape  = gaussian_filter(pixels, sigma=sigma_large)
        fine_detail  = gaussian_filter(pixels, sigma=sigma_small)
        detail_layer = fine_detail - large_shape
        blended      = large_shape * shape_strength + detail_layer * detail_strength
        lo, hi       = blended.min(), blended.max()
        blended_norm = (blended - lo) / (hi - lo + 1e-6)
        clipped      = np.clip(blended_norm, dark_line_limit, 1.0)
        c2lo, c2hi   = clipped.min(), clipped.max()
        heightmap    = (clipped - c2lo) / (c2hi - c2lo + 1e-6)

        # (2) 어두운 마스크
        dark_mask  = pixels < dark_threshold
        dark_count = int(dark_mask.sum())
        print(f"  dark_mask 픽셀 수        = {dark_count}/{H*W} ({100*dark_count/(H*W):.1f}%)")
        _save_debug_gray(dark_mask.astype(np.float32), dbg + "_debug_dark_mask.png")

        # (3) dark_floor: 어두운 영역 최소 높이
        heightmap = np.where(dark_mask, np.maximum(heightmap, dark_floor), heightmap)

        # (4) 머리카락 결 복원
        if dark_detail_strength > 0.0:
            very_fine    = gaussian_filter(pixels, sigma=max(sigma_small * 0.5, 0.3))
            hair_texture = very_fine - fine_detail
            heightmap    = np.where(dark_mask,
                                    heightmap + hair_texture * dark_detail_strength,
                                    heightmap)
            heightmap = np.clip(heightmap, 0.0, 1.0)

        # (5) 어두운 선 양각화 ──────────────────────
        # 이진 마스크를 blur → 부드러운 릿지 프로파일
        dark_raise_mask = gaussian_filter(
            dark_mask.astype(np.float32), sigma=dark_line_width
        )
        # 최댓값 정규화 (0~1)
        drm_max = dark_raise_mask.max()
        if drm_max > 1e-8:
            dark_raise_mask = dark_raise_mask / drm_max
        else:
            dark_raise_mask = np.zeros_like(dark_raise_mask)

        print(f"  dark_raise_mask max      = {drm_max:.6f}")
        _save_debug_gray(dark_raise_mask, dbg + "_debug_dark_raise_mask.png")

        hm_before = heightmap.copy()
        print(f"  heightmap before raise   = {hm_before.min():.4f}/{hm_before.max():.4f}")
        _save_debug_gray(hm_before, dbg + "_debug_before_dark_raise.png")

        if dark_line_raise_enabled and dark_line_raise_strength > 0.0:
            heightmap = heightmap + dark_raise_mask * dark_line_raise_strength
            heightmap = np.clip(heightmap, 0.0, 1.0)

        hm_after = heightmap.copy()
        print(f"  heightmap after raise    = {hm_after.min():.4f}/{hm_after.max():.4f}")
        print(f"  최대 변화량              = {np.abs(hm_after - hm_before).max():.6f}")
        print("=" * 55)
        _save_debug_gray(hm_after, dbg + "_debug_after_dark_raise.png")

        # (6) 감마
        processed = np.power(heightmap, portrait_gamma)

    else:
        raise ValueError(f"알 수 없는 모드: {mode}")

    # ──────────────────────────────────────────────
    # Step 4: Z 높이맵
    # ──────────────────────────────────────────────
    relief_range = max(max_height - min_height, 0.1)
    z = (base_thickness + min_height + processed * relief_range).astype(np.float32)

    # ──────────────────────────────────────────────
    # Step 5: 디버그 PNG
    # ──────────────────────────────────────────────
    debug_path = output_path.replace(".stl", "_debug.png")
    _save_debug_gray(processed, debug_path)

    # ──────────────────────────────────────────────
    # Step 6: mesh 생성 (numpy 벡터 연산)
    # ──────────────────────────────────────────────
    mesh = _build_mesh(z)
    mesh.export(output_path)
    print(f"[image_to_stl] STL 저장 완료: {output_path}")

    return {"stl_path": output_path, "debug_png": debug_path, "width": W, "height": H}