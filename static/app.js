// ══════════════════════════════════════════════════
// Three.js 초기화
// ══════════════════════════════════════════════════
const canvas      = document.getElementById('three-canvas');
const previewArea = document.getElementById('preview-area');

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0a0a1a);

const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 5000);
camera.position.set(0, -250, 180);
camera.up.set(0, 1, 0);
camera.lookAt(0, 0, 0);

const controls = new THREE.OrbitControls(camera, renderer.domElement);
controls.enableDamping   = true;
controls.dampingFactor   = 0.08;
controls.minDistance     = 20;
controls.maxDistance     = 1500;
controls.minAzimuthAngle = -Infinity;
controls.maxAzimuthAngle =  Infinity;
controls.minPolarAngle   = 0;
controls.maxPolarAngle   = Math.PI;

// 조명
scene.add(new THREE.AmbientLight(0xffffff, 0.4));
const dir = new THREE.DirectionalLight(0xffffff, 0.9);
dir.position.set(100, -100, 200);
scene.add(dir);
const fill = new THREE.DirectionalLight(0x8888ff, 0.3);
fill.position.set(-100, 100, 50);
scene.add(fill);

function resizeRenderer() {
  const w = previewArea.clientWidth;
  const h = previewArea.clientHeight;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
resizeRenderer();
window.addEventListener('resize', resizeRenderer);

(function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderer.render(scene, camera);
})();

// ══════════════════════════════════════════════════
// 상태
// ══════════════════════════════════════════════════
let selectedFile  = null;
let stlBlob       = null;
let currentMesh   = null;
let debounceTimer = null;

const statusEl    = document.getElementById('status');
const btnConvert  = document.getElementById('btn-convert');
const btnDownload = document.getElementById('btn-download');
const hint        = document.getElementById('preview-hint');
const overlay     = document.getElementById('loading-overlay');

function setStatus(msg, type = '') {
  statusEl.textContent = msg;
  statusEl.className   = type;
}

// ══════════════════════════════════════════════════
// 파일 선택
// ══════════════════════════════════════════════════
const fileInput  = document.getElementById('file-input');
const dropZone   = document.getElementById('drop-zone');
const fileNameEl = document.getElementById('file-name');

fileInput.addEventListener('change', e => {
  if (e.target.files[0]) handleFile(e.target.files[0]);
});
dropZone.addEventListener('dragover',  e => { e.preventDefault(); dropZone.classList.add('drag-over'); });
dropZone.addEventListener('dragleave', ()  => dropZone.classList.remove('drag-over'));
dropZone.addEventListener('drop', e => {
  e.preventDefault();
  dropZone.classList.remove('drag-over');
  if (e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]);
});

function handleFile(file) {
  selectedFile           = file;
  fileNameEl.textContent = file.name;
  btnConvert.disabled    = false;
  setStatus('파일 선택됨 — 자동 변환 시작...', 'loading');
  doConvert();
}

// ══════════════════════════════════════════════════
// 모드 버튼
// ══════════════════════════════════════════════════
let currentMode = 'engrave';

document.querySelectorAll('.mode-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentMode = btn.dataset.mode;
    document.getElementById('portrait-panel')
      .classList.toggle('visible', currentMode === 'portrait_emboss');
    scheduleUpdate();
  });
});

// ══════════════════════════════════════════════════
// 슬라이더 ↔ 숫자 동기화
// ══════════════════════════════════════════════════
const pairs = [
  ['smoothing',                'smoothing-num'],
  ['min-height',               'min-height-num'],
  ['max-height',               'max-height-num'],
  ['base-thickness',           'base-thickness-num'],
  ['sigma-large',              'sigma-large-num'],
  ['sigma-small',              'sigma-small-num'],
  ['shape-strength',           'shape-strength-num'],
  ['detail-strength',          'detail-strength-num'],
  ['dark-line-limit',          'dark-line-limit-num'],
  ['portrait-gamma',           'portrait-gamma-num'],
  ['dark-floor',               'dark-floor-num'],
  ['dark-threshold',           'dark-threshold-num'],
  ['dark-detail-strength',     'dark-detail-strength-num'],
  ['dark-line-raise-strength', 'dark-line-raise-strength-num'],
  ['dark-line-width',          'dark-line-width-num'],
];

pairs.forEach(([sliderId, numId]) => {
  const slider = document.getElementById(sliderId);
  const num    = document.getElementById(numId);
  if (!slider || !num) return;
  slider.addEventListener('input',  () => { num.value    = slider.value; scheduleUpdate(); });
  num.addEventListener('input',     () => { slider.value = num.value;    scheduleUpdate(); });
  num.addEventListener('change',    () => { slider.value = num.value;    scheduleUpdate(); });
});

// ══════════════════════════════════════════════════
// 체크박스: 어두운 선 양각화 ON/OFF
// ══════════════════════════════════════════════════
const raiseCheckbox = document.getElementById('dark-line-raise-enabled');
const raiseSub      = document.getElementById('raise-sub');

function syncRaiseCheckbox() {
  raiseSub.classList.toggle('disabled', !raiseCheckbox.checked);
}
syncRaiseCheckbox();

raiseCheckbox.addEventListener('change', () => {
  syncRaiseCheckbox();
  scheduleUpdate();
});

// ══════════════════════════════════════════════════
// 디바운스 (500ms)
// ══════════════════════════════════════════════════
function scheduleUpdate() {
  if (!selectedFile) return;
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(doConvert, 500);
}

btnConvert.addEventListener('click', doConvert);

// ══════════════════════════════════════════════════
// 변환 실행
// ══════════════════════════════════════════════════
function gv(id) {
  return parseFloat(document.getElementById(id).value);
}

async function doConvert() {
  if (!selectedFile) {
    setStatus('먼저 이미지를 선택하세요.', 'err');
    return;
  }

  // ── FormData 구성 ────────────────────────────────
  const raiseEnabled = raiseCheckbox.checked;
  const raiseStr     = raiseEnabled ? 'true' : 'false';

  const fd = new FormData();
  fd.append('file',                     selectedFile);
  fd.append('mode',                     currentMode);
  fd.append('smoothing',                gv('smoothing'));
  fd.append('min_height',               gv('min-height'));
  fd.append('max_height',               gv('max-height'));
  fd.append('base_thickness',           gv('base-thickness'));
  fd.append('sigma_large',              gv('sigma-large'));
  fd.append('sigma_small',              gv('sigma-small'));
  fd.append('shape_strength',           gv('shape-strength'));
  fd.append('detail_strength',          gv('detail-strength'));
  fd.append('dark_line_limit',          gv('dark-line-limit'));
  fd.append('portrait_gamma',           gv('portrait-gamma'));
  fd.append('dark_floor',               gv('dark-floor'));
  fd.append('dark_threshold',           gv('dark-threshold'));
  fd.append('dark_detail_strength',     gv('dark-detail-strength'));
  fd.append('dark_line_raise_enabled',  raiseStr);                          // "true" / "false"
  fd.append('dark_line_raise_strength', gv('dark-line-raise-strength'));
  fd.append('dark_line_width',          gv('dark-line-width'));

  // ── 브라우저 콘솔에도 출력 ───────────────────────
  console.log('[doConvert] 전송 파라미터:', {
    mode:                    currentMode,
    dark_line_raise_enabled: raiseStr,
    dark_line_raise_strength:gv('dark-line-raise-strength'),
    dark_line_width:         gv('dark-line-width'),
    dark_threshold:          gv('dark-threshold'),
    dark_floor:              gv('dark-floor'),
  });

  setStatus('변환 중...', 'loading');
  overlay.classList.add('visible');
  btnConvert.disabled  = true;
  btnDownload.disabled = true;

  try {
    const res = await fetch('/upload', { method: 'POST', body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: res.statusText }));
      throw new Error(err.error || res.statusText);
    }
    stlBlob = await res.blob();
    setStatus('✅ 변환 완료! 3D 미리보기 로드 중...', 'ok');
    load3DPreview(stlBlob);
    btnDownload.disabled = false;
  } catch (e) {
    setStatus('❌ 오류: ' + e.message, 'err');
    console.error('[doConvert] 오류:', e);
    overlay.classList.remove('visible');
  } finally {
    btnConvert.disabled = false;
  }
}

// ══════════════════════════════════════════════════
// Three.js STL 미리보기
// ══════════════════════════════════════════════════
function load3DPreview(blob) {
  const url    = URL.createObjectURL(blob);
  const loader = new THREE.STLLoader();
  loader.load(url, geometry => {
    URL.revokeObjectURL(url);

    if (currentMesh) {
      scene.remove(currentMesh);
      currentMesh.geometry.dispose();
      currentMesh.material.dispose();
      currentMesh = null;
    }

    geometry.computeBoundingBox();
    const box = geometry.boundingBox;
    geometry.translate(
      -(box.max.x + box.min.x) / 2,
      -(box.max.y + box.min.y) / 2,
      -(box.max.z + box.min.z) / 2,
    );

    geometry.computeBoundingSphere();
    const r = geometry.boundingSphere.radius;
    camera.position.set(0, -r * 2.2, r * 1.4);
    camera.lookAt(0, 0, 0);
    controls.target.set(0, 0, 0);
    controls.update();

    const material = new THREE.MeshPhongMaterial({
      color: 0xd4a96a, specular: 0x333333, shininess: 40, side: THREE.DoubleSide,
    });
    currentMesh = new THREE.Mesh(geometry, material);
    scene.add(currentMesh);

    hint.style.display = 'none';
    overlay.classList.remove('visible');
    setStatus('✅ 변환 완료!', 'ok');
  }, undefined, err => {
    overlay.classList.remove('visible');
    setStatus('❌ 3D 로드 실패: ' + err.message, 'err');
  });
}

// ══════════════════════════════════════════════════
// 다운로드
// ══════════════════════════════════════════════════
btnDownload.addEventListener('click', () => {
  if (!stlBlob) return;
  const a    = document.createElement('a');
  a.href     = URL.createObjectURL(stlBlob);
  a.download = 'relief_output.stl';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
});