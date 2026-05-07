import os
import uuid
import shutil
from pathlib import Path

from fastapi import FastAPI, File, UploadFile, Form
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from converter import image_to_stl

# ── 기준 경로: main.py 파일이 있는 디렉터리 ──────────────
BASE_DIR = Path(__file__).resolve().parent

UPLOAD_DIR  = BASE_DIR / "uploads"
OUTPUT_DIR  = BASE_DIR / "outputs"
STATIC_DIR  = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"

# Render 등 서버 환경에서도 폴더 자동 생성
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
STATIC_DIR.mkdir(exist_ok=True)

# ── FastAPI 앱 ────────────────────────────────────────────
app = FastAPI()
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(TEMPLATE_DIR / "index.html"))


@app.post("/upload")
async def upload_image(
    file: UploadFile = File(...),
    # 공통
    mode:            str   = Form("engrave"),
    smoothing:       float = Form(3.0),
    min_height:      float = Form(0.0),
    max_height:      float = Form(10.0),
    base_thickness:  float = Form(18.0),
    # portrait 블렌딩
    sigma_large:      float = Form(6.0),
    sigma_small:      float = Form(1.5),
    shape_strength:   float = Form(0.85),
    detail_strength:  float = Form(0.15),
    dark_line_limit:  float = Form(0.25),
    portrait_gamma:   float = Form(0.8),
    # 어두운 영역 보호
    dark_floor:           float = Form(0.45),
    dark_threshold:       float = Form(0.35),
    dark_detail_strength: float = Form(0.05),
    # 어두운 선 양각화
    dark_line_raise_enabled:  str   = Form("true"),
    dark_line_raise_strength: float = Form(0.5),
    dark_line_width:          float = Form(1.5),
):
    uid         = uuid.uuid4().hex
    input_path  = str(UPLOAD_DIR / f"{uid}_{file.filename}")
    output_path = str(OUTPUT_DIR / f"{uid}_output.stl")

    # 업로드 파일 저장
    with open(input_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    raise_enabled = dark_line_raise_enabled.strip().lower() == "true"

    try:
        result = image_to_stl(
            input_path=input_path,
            output_path=output_path,
            mode=mode,
            smoothing_sigma=smoothing,
            min_height=min_height,
            max_height=max_height,
            base_thickness=base_thickness,
            sigma_large=sigma_large,
            sigma_small=sigma_small,
            shape_strength=shape_strength,
            detail_strength=detail_strength,
            dark_line_limit=dark_line_limit,
            portrait_gamma=portrait_gamma,
            dark_floor=dark_floor,
            dark_threshold=dark_threshold,
            dark_detail_strength=dark_detail_strength,
            dark_line_raise_enabled=raise_enabled,
            dark_line_raise_strength=dark_line_raise_strength,
            dark_line_width=dark_line_width,
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        # 업로드 파일 정리
        try:
            os.remove(input_path)
        except Exception:
            pass
        return JSONResponse(status_code=500, content={"error": str(e)})

    # 입력 파일 즉시 삭제 (디스크 절약)
    try:
        os.remove(input_path)
    except Exception:
        pass

    stl_path = result["stl_path"]

    # STL 파일을 메모리로 읽은 뒤 응답 — 응답 후 파일 삭제
    stl_data = Path(stl_path).read_bytes()
    try:
        os.remove(stl_path)
    except Exception:
        pass

    from fastapi.responses import Response
    return Response(
        content=stl_data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="relief_output.stl"'},
    )


# ── 로컬 실행용 (python main.py) ─────────────────────────
if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)