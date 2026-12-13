"""Image processing for Studio Background.

Cut the subject out once (cached), then put any background behind it, reframe to
other aspect ratios without cutting the person, add a logo and export.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"

import os as _os  # noqa: E402
# Keep the big cutout models inside the app folder (not in the home folder), so the whole
# app can live on an external drive.
_os.environ.setdefault("REMBG_HOME", str(ROOT / "data" / "models" / "rembg"))
EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
FORMAT_EXT = {"jpg": ".jpg", "png": ".png", "tiff": ".tif", "webp": ".webp"}
ASPECTS = {"original": None, "4:5": 4 / 5, "1:1": 1.0, "9:16": 9 / 16, "16:9": 16 / 9,
           "2:3": 2 / 3, "3:2": 3 / 2}
CUT_KEYS = ("engine", "model", "hair", "refine", "feather", "edge_shift")
PLACE_KEYS = ("auto_center", "center_fit", "subj_x", "subj_y", "subj_scale")
OVERRIDE_KEYS = CUT_KEYS + PLACE_KEYS

DEFAULT_VARIANT = {"name": "Client", "aspect": "original", "resize": "none", "long_edge": 2048,
                   "format": "jpg", "quality": 95}

DEFAULTS = {
    "src_mode": "folder", "src": "", "src_files": [], "recursive": False,
    "bg_mode": "radial",
    "center": "#FCFCFC", "edge": "#E8E8E8",
    "rad_size": 80, "rad_soft": 75, "rad_x": 50, "rad_y": 42, "rad_shape": "circle",
    "lin_start": "#FCFCFC", "lin_end": "#E2E2E2", "lin_angle": 180, "lin_from": 25, "lin_to": 100,
    "rad_follow": False,
    "wrap_on": True, "wrap_amt": 30, "wrap_size": 50,
    "mid_on": False, "mid": "#DED3C4", "mid_pos": 50,
    "floor_on": False, "floor_amt": 35, "floor_h": 35,
    "cv_dark": "#5F6C70", "cv_light": "#A9B3B1", "cv_scale": 50, "cv_glow": 45, "cv_texture": 25, "cv_seed": 7,
    "solid": "#F5F5F5", "bg_image": "",
    "engine": "auto", "model": "birefnet-portrait", "hair": False, "refine": True, "feather": 1, "edge_shift": 0,
    "auto_center": False, "center_fit": "limit", "subj_x": 0, "subj_y": 0, "subj_scale": 100,
    "logo_on": False, "logo": "", "logo_pos": "br", "logo_size": 12,
    "logo_opacity": 85, "logo_margin": 3,
    "out_mode": "same", "out_dir": "", "subfolder_on": True, "subfolder": "final",
    "variants": [DEFAULT_VARIANT],
    "naming": "keep", "suffix": "_final", "custom_name": "", "start_num": 1,
    "conflict": "number", "keep_meta": True, "cutouts": False, "cutouts_dir": "PNG", "notify": True,
    "clear_on_quit": False,
    "lang": "ar",
}


class UserError(Exception):
    """A problem the person can fix from the dashboard; the message is shown as is."""


def merged(settings: dict) -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    s.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    vs = []
    for v in s.get("variants") or []:
        if isinstance(v, dict):
            vv = dict(DEFAULT_VARIANT)
            vv.update({k: v[k] for k in DEFAULT_VARIANT if k in v})
            if vv["aspect"] not in ASPECTS:
                vv["aspect"] = "original"
            if vv["format"] not in FORMAT_EXT:
                vv["format"] = "jpg"
            vs.append(vv)
    s["variants"] = vs or [dict(DEFAULT_VARIANT)]
    if not isinstance(s["src_files"], list):
        s["src_files"] = []
    return s


def with_override(s: dict, override: dict | None) -> dict:
    if not override:
        return s
    s2 = dict(s)
    s2.update({k: override[k] for k in OVERRIDE_KEYS if k in override})
    return s2


def hex_rgb(h: str) -> np.ndarray:
    h = (h or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)
    except ValueError:
        return np.array([255, 255, 255], dtype=np.float32)


# ---------------- sources and outputs ----------------

def list_images(src: str, recursive: bool, exclude: list[Path] | None = None) -> list[Path]:
    root = Path(src).expanduser()
    if not src or not root.is_dir():
        raise UserError("اختار فولدر الصور الأول.")
    it = root.rglob("*") if recursive else root.iterdir()
    ex = [e.resolve() for e in (exclude or [])]
    out = []
    for p in it:
        if p.name.startswith(".") or not p.is_file() or p.suffix.lower() not in EXTS:
            continue
        rp = p.resolve()
        if any(e == rp.parent or e in rp.parents for e in ex):
            continue
        out.append(p)
    return sorted(out, key=lambda p: str(p).lower())


def sources(s: dict) -> list[Path]:
    if s["src_mode"] == "files":
        files = [Path(f).expanduser() for f in s["src_files"]]
        return [f for f in files if f.is_file() and f.suffix.lower() in EXTS and not f.name.startswith(".")]
    return list_images(s["src"], s["recursive"], exclude=output_roots_for_folder(s))


def output_roots_for_folder(s: dict) -> list[Path]:
    """Output folders inside the source folder, so they are not picked up as sources."""
    if s["src_mode"] != "folder" or not s["src"]:
        return []
    probe = Path(s["src"]).expanduser() / "x"
    try:
        roots = [cutouts_root(s, probe)]
        if not (s["out_mode"] == "same" and not s["subfolder_on"]):
            roots.append(out_base(s, probe))
        return roots
    except UserError:
        return []


def out_base(s: dict, f: Path) -> Path:
    if s["out_mode"] == "other":
        if not s["out_dir"]:
            raise UserError("اختار فولدر الحفظ، أو خليه يحفظ في نفس فولدر الصور.")
        base = Path(s["out_dir"]).expanduser()
    elif s["src_mode"] == "folder" and s["src"]:
        base = Path(s["src"]).expanduser()
    else:
        base = f.parent
    if s["subfolder_on"]:
        name = (s["subfolder"] or "final").strip().strip("/") or "final"
        base = base / name
    return base


def safe_name(n: str) -> str:
    n = "".join(c for c in (n or "") if c not in '/\\:*?"<>|').strip()
    return n or "export"


def planned_name(f: Path, idx: int, s: dict, fmt: str) -> str:
    ext = FORMAT_EXT[fmt]
    if s["naming"] == "suffix":
        return f"{f.stem}{s['suffix']}{ext}"
    if s["naming"] == "custom":
        base = (s["custom_name"] or "photo").strip()
        return f"{base}_{int(s['start_num']) + idx:03d}{ext}"
    return f.stem + ext


def plan_outputs(files: list[Path], s: dict) -> list[list[Path]]:
    """For every file, the target path of every variant."""
    multi = len(s["variants"]) > 1
    src_root = Path(s["src"]).expanduser() if s["src_mode"] == "folder" and s["src"] else None
    originals = {p.resolve() for p in files}
    plan, seen = [], set()
    for i, f in enumerate(files):
        rel = Path()
        if src_root and s["recursive"]:
            try:
                rel = f.parent.relative_to(src_root)
            except ValueError:
                rel = Path()
        row = []
        for v in s["variants"]:
            d = out_base(s, f)
            if multi:
                d = d / safe_name(v["name"])
            t = d / rel / planned_name(f, i, s, v["format"])
            if t.resolve() in originals:
                raise UserError("الإعدادات دي هتكتب فوق الصور الأصلية. فعّل «حطهم في فولدر جديد» أو غيّر الاسم أو الصيغة.")
            if t in seen:
                raise UserError("فيه صورتين هيطلعوا بنفس الاسم. غيّر طريقة التسمية أو أسماء المقاسات.")
            seen.add(t)
            row.append(t)
        plan.append(row)
    return plan


def cutouts_root(s: dict, f: Path) -> Path:
    """Transparent PNGs go in their own folder inside the export folder (PNG by default)."""
    return out_base(s, f) / safe_name(str(s.get("cutouts_dir") or "PNG"))


def resolve_conflict(target: Path, mode: str) -> Path | None:
    if not target.exists() or mode == "overwrite":
        return target
    if mode == "skip":
        return None
    n = 1
    while True:
        cand = target.with_name(f"{target.stem}-{n}{target.suffix}")
        if not cand.exists():
            return cand
        n += 1


def validate(s: dict, files: list[Path] | None = None) -> tuple[list[Path], list[list[Path]]]:
    files = sources(s) if files is None else files
    if not files:
        raise UserError("مفيش صور (JPG أو PNG أو TIFF أو WebP) في المكان اللي اخترته.")
    if s["logo_on"] and not (s["logo"] and Path(s["logo"]).expanduser().is_file()):
        raise UserError("اختار ملف اللوجو، أو اقفل خيار اللوجو.")
    if s["bg_mode"] == "image" and not (s["bg_image"] and Path(s["bg_image"]).expanduser().is_file()):
        raise UserError("اختار صورة الخلفية.")
    if s["naming"] == "custom" and not str(s["custom_name"]).strip():
        raise UserError("اكتب الاسم الجديد للصور.")
    names = [safe_name(v["name"]).lower() for v in s["variants"]]
    if len(s["variants"]) > 1 and len(set(names)) != len(names):
        raise UserError("كل مقاس لازم يبقى ليه اسم مختلف.")
    return files, plan_outputs(files, s)


# ---------------- images ----------------

def open_image(path: Path, max_long: int | None = None) -> tuple[Image.Image, dict]:
    raw = Image.open(path)
    info = {"icc": raw.info.get("icc_profile"), "exif": None, "full_size": None}
    try:
        ex = raw.getexif()
        if ex:
            ex[0x0112] = 1  # orientation gets applied below
            info["exif"] = ex.tobytes()
    except Exception:
        pass
    if max_long and raw.format == "JPEG":
        raw.draft("RGB", (max_long, max_long))
    img = ImageOps.exif_transpose(raw)
    if img.mode in ("I;16", "I;16L", "I;16B", "I", "F"):
        img = Image.fromarray((np.asarray(img, dtype=np.float32) / 257).clip(0, 255).astype(np.uint8))
    img = img.convert("RGB")
    if max_long:
        img = resize_long(img, max_long)
    return img, info


def resize_long(img: Image.Image, long_edge: int) -> Image.Image:
    w, h = img.size
    if max(w, h) <= long_edge:
        return img
    k = long_edge / max(w, h)
    return img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)


def full_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        w, h = im.size
        try:
            if im.getexif().get(0x0112) in (5, 6, 7, 8):
                w, h = h, w
        except Exception:
            pass
    return w, h


# ---------------- background ----------------

def background(s: dict, w: int, h: int, seed: int = 0, focus_x: float | None = None) -> np.ndarray:
    """HxWx3 float32 background, 0..255, with a tiny dither against banding.
    focus_x: where the person's face is (0..1), used when the light follows the person."""
    mode = s["bg_mode"]
    if mode == "image":
        p = Path(s["bg_image"]).expanduser()
        if not s["bg_image"] or not p.is_file():
            raise UserError("اختار صورة الخلفية.")
        im = ImageOps.fit(ImageOps.exif_transpose(Image.open(p)).convert("RGB"), (w, h), Image.LANCZOS)
        return np.asarray(im, dtype=np.float32)
    fx = focus_x if (s.get("rad_follow") and focus_x is not None) else None
    if mode == "solid":
        bg = np.broadcast_to(hex_rgb(s["solid"]), (h, w, 3)).astype(np.float32)
    elif mode == "canvas":
        bg = canvas_bg(s, w, h, fx)
    elif mode == "linear":
        bg = three_stop(hex_rgb(s["lin_start"]), hex_rgb(s["lin_end"]), linear_t(s, w, h), s)
    else:
        bg = three_stop(hex_rgb(s["center"]), hex_rgb(s["edge"]), radial_t(s, w, h, fx), s)
    if s.get("floor_on"):
        bg = bg * floor_factor(s, w, h)[:, :, None]
    rng = np.random.default_rng(seed)
    return bg + rng.uniform(-0.5, 0.5, size=(h, w, 1)).astype(np.float32)


def three_stop(a: np.ndarray, b: np.ndarray, t: np.ndarray, s: dict) -> np.ndarray:
    """a→b, or a→mid→b when a middle colour is on."""
    t = t[:, :, None]
    if not s.get("mid_on"):
        return a + (b - a) * t
    m = hex_rgb(s["mid"])
    p = min(max(float(s["mid_pos"]) / 100, 0.05), 0.95)
    first = a + (m - a) * np.clip(t / p, 0, 1)
    second = m + (b - m) * np.clip((t - p) / (1 - p), 0, 1)
    return np.where(t <= p, first, second)


def floor_factor(s: dict, w: int, h: int) -> np.ndarray:
    """Darkens towards the bottom, like a floor under the backdrop."""
    start = 1 - float(s["floor_h"]) / 100
    ys = np.arange(h, dtype=np.float32)[:, None] / max(h - 1, 1)
    t = np.clip((ys - start) / max(1 - start, 1e-6), 0, 1)
    t = t * t * (3 - 2 * t)
    return np.broadcast_to(1 - float(s["floor_amt"]) / 100 * t, (h, w)).astype(np.float32)


def _fractal(seed: int, gw: int, gh: int, base: float, octaves: int = 5) -> np.ndarray:
    """Soft cloudy noise on a small grid, the same for the same seed and frame shape."""
    rng = np.random.default_rng(seed)
    out = np.zeros((gh, gw), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        cells = max(2, int(base * 2 ** o))
        cw, ch = max(2, round(cells * gw / max(gw, gh))) + 1, max(2, round(cells * gh / max(gw, gh))) + 1
        layer = Image.fromarray((rng.random((ch, cw)) * 255).astype(np.uint8)).resize((gw, gh), Image.BICUBIC)
        out += amp * np.asarray(layer, np.float32) / 255
        total += amp
        amp *= 0.5
    out /= total
    return (out - out.min()) / max(out.max() - out.min(), 1e-6)


def canvas_bg(s: dict, w: int, h: int, focus_x: float | None) -> np.ndarray:
    """A painted canvas backdrop: cloudy mix of two colours, a soft glow behind the person,
    and a fine grain. Built small and enlarged, so every photo of a session gets the same canvas."""
    gw = 640 if w >= h else max(8, round(640 * w / h))
    gh = 640 if h > w else max(8, round(640 * h / w))
    seed = int(s["cv_seed"])
    base = 1.5 + 6 * (1 - float(s["cv_scale"]) / 100)
    n = _fractal(seed, gw, gh, base)
    small = hex_rgb(s["cv_dark"]) + (hex_rgb(s["cv_light"]) - hex_rgb(s["cv_dark"])) * n[:, :, None]
    glow = float(s["cv_glow"]) / 100
    if glow > 0:
        s2 = dict(s, rad_size=85, rad_soft=90, rad_shape="circle")
        light = 1 - radial_t(s2, gw, gh, focus_x)
        small = small * (1 - 0.35 * glow + 0.7 * glow * light[:, :, None])
    im = Image.fromarray(np.clip(small, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
    bg = np.asarray(im.resize((w, h), Image.BICUBIC), np.float32)
    tex = float(s["cv_texture"]) / 100
    if tex > 0:
        rng = np.random.default_rng(seed + 1)
        gsz = (max(2, h // 2), max(2, w // 2))
        grain = Image.fromarray(np.clip(rng.normal(128, 40, gsz), 0, 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)
        bg = bg + (np.asarray(grain, np.float32)[:, :, None] - 128) / 128 * 10 * tex
    return bg


def radial_t(s: dict, w: int, h: int, focus_x: float | None = None) -> np.ndarray:
    """0 in the middle of the circle, 1 at and beyond its edge, with a smooth fade.
    Sizes are in half-diagonals of the frame, so 100% reaches the corners."""
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    cx = w * (focus_x if focus_x is not None else float(s["rad_x"]) / 100)
    cy = h * float(s["rad_y"]) / 100
    half_diag = 0.5 * float(np.hypot(w, h))
    if s.get("rad_shape") == "ellipse":
        dx = (xs - cx) / (0.5 * w * np.sqrt(2))
        dy = (ys - cy) / (0.5 * h * np.sqrt(2))
    else:
        dx = (xs - cx) / half_diag
        dy = (ys - cy) / half_diag
    r = np.sqrt(dx * dx + dy * dy)
    outer = max(float(s["rad_size"]) / 100, 0.02)
    inner = outer * (1 - min(max(float(s["rad_soft"]), 1), 100) / 100)
    t = np.clip((r - inner) / max(outer - inner, 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def linear_t(s: dict, w: int, h: int) -> np.ndarray:
    """Like CSS linear-gradient: 0° goes up, 90° to the right, 180° down."""
    ang = np.deg2rad(float(s["lin_angle"]))
    sx, sy = np.sin(ang), -np.cos(ang)
    length = abs(w * sx) + abs(h * sy)
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    p = ((xs - w / 2) * sx + (ys - h / 2) * sy) / max(length, 1e-6) + 0.5
    a, b = float(s["lin_from"]) / 100, float(s["lin_to"]) / 100
    if b < a:
        a, b = b, a
    t = np.clip((p - a) / max(b - a, 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


# ---------------- cache housekeeping ----------------
# Every cut is kept in data/cache so changing the look never cuts a photo again.
# It is cleaned: files not used for a few days go, the whole cache is kept under a size
# limit (least recently used go first), and it is emptied when the app is closed.

CACHE_MAX_BYTES = 1 * 1024 ** 3
CACHE_MAX_AGE_DAYS = 3


def _touch(*paths: Path):
    import os
    for p in paths:
        try:
            if p.exists():
                os.utime(p)
        except OSError:
            pass


def cache_size() -> int:
    if not CACHE.exists():
        return 0
    return sum(f.stat().st_size for f in CACHE.iterdir() if f.is_file())


def clean_cache(everything: bool = False, keep: set | None = None) -> int:
    """Delete the cache — only when the person asks for it (everything=True).
    No automatic trimming by size or age: with a big session (400+ photos) trimming deleted
    cut photos while the person was still working. Returns the bytes freed."""
    import time as _t
    if not CACHE.exists() or not everything:
        return 0
    files = [f for f in CACHE.iterdir() if f.is_file()]
    freed = 0
    if everything:
        for f in files:
            try:
                freed += f.stat().st_size
                f.unlink()
            except OSError:
                pass
        return freed
    now = _t.time()
    entries = []
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        entries.append((st.st_mtime, st.st_size, f))
    alive = []
    for mtime, size, f in entries:
        if now - mtime > CACHE_MAX_AGE_DAYS * 86400:
            try:
                f.unlink()
                freed += size
            except OSError:
                pass
        else:
            alive.append((mtime, size, f))
    total = sum(sz for _, sz, _ in alive)
    recent_cut = now - 600   # never trim what was used in the last 10 minutes
    for mtime, size, f in sorted(alive):
        if total <= CACHE_MAX_BYTES:
            break
        if mtime > recent_cut:
            continue
        try:
            f.unlink()
            freed += size
            total -= size
        except OSError:
            pass
    return freed


# ---------------- face, for centering ----------------

FACE_MODEL = ROOT / "data" / "models" / "face_detection_yunet_2023mar.onnx"
FACE_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
_face_lock = threading.Lock()


def _face_model() -> Path | None:
    if FACE_MODEL.exists() and FACE_MODEL.stat().st_size > 100_000:
        return FACE_MODEL
    try:
        import urllib.request
        FACE_MODEL.parent.mkdir(parents=True, exist_ok=True)
        tmp = FACE_MODEL.with_suffix(".part")
        urllib.request.urlretrieve(FACE_URL, tmp)
        if tmp.stat().st_size > 100_000:
            tmp.replace(FACE_MODEL)
            return FACE_MODEL
    except Exception:
        pass
    return None


def detect_face(img: Image.Image) -> dict | None:
    """The biggest face and its middle line: halfway between the eyes, which is where the
    nose bridge is. Returned as fractions of the image size, or None when there is no face."""
    try:
        import cv2
    except ImportError:
        return None
    model = _face_model()
    if model is None:
        return None
    small = resize_long(img, 960)
    w, h = small.size
    bgr = np.ascontiguousarray(np.asarray(small)[:, :, ::-1])
    with _face_lock:
        det = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.6, 0.3, 50)
        det.setInputSize((w, h))
        _, faces = det.detect(bgr)
    if faces is None or not len(faces):
        return None
    f = max(faces, key=lambda r: r[2] * r[3])
    x, y, fw, fh = f[:4]
    eye_r, eye_l, nose = f[4:6], f[6:8], f[8:10]
    mouth_r, mouth_l = f[10:12], f[12:14]
    eyes_mid = (eye_r[0] + eye_l[0]) / 2
    mouth_mid = (mouth_r[0] + mouth_l[0]) / 2
    mid = 0.6 * eyes_mid + 0.25 * nose[0] + 0.15 * mouth_mid
    return {"face_cx": float(mid / w), "face_cy": float((eye_r[1] + eye_l[1]) / 2 / h),
            "face_box": [float(x / w), float(y / h), float(fw / w), float(fh / h)],
            "face_score": float(f[14])}


# ---------------- cutting, with a cache ----------------

_sessions: dict = {}
_infer_lock = threading.Lock()
_key_locks: dict = {}
_key_locks_guard = threading.Lock()


def get_session(model: str):
    if model not in _sessions:
        from rembg import new_session
        _sessions[model] = new_session(model)
    return _sessions[model]


def cache_key(path: Path, s: dict, engine: str | None = None) -> str:
    st = path.stat()
    eng = engine or effective_engine(s)
    cut = "photoshop" if eng == "photoshop" else s["model"]
    raw = f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}|{cut}|{bool(s['hair'])}|{bool(s.get('refine', True))}|v3"
    return hashlib.sha1(raw.encode()).hexdigest()


# ---------------- which cutter: the person's Photoshop, or ours ----------------

_ps_down_until = 0.0
on_notice = None  # set by the server: called with (title, message)


def effective_engine(s: dict) -> str:
    if s.get("engine", "auto") != "auto":
        return "local"
    import time as _t
    import photoshop
    if _t.time() < _ps_down_until or not photoshop.installed():
        return "local"
    return "photoshop"


def _photoshop_failed(reason: str):
    """Stop trying Photoshop for a while, and tell the person once."""
    global _ps_down_until
    import time as _t
    first = _t.time() >= _ps_down_until
    _ps_down_until = _t.time() + 600
    if first and on_notice:
        on_notice("Studio Background",
                  "حاولت أفتح Photoshop عشان أطلعلك أحسن نتيجة قص، بس ما اشتغلش. "
                  "هكمّل دلوقتي بالقص اللي جوّه البرنامج.", reason)


def cached_meta(path: Path, s: dict) -> dict | None:
    try:
        p = CACHE / (cache_key(path, s) + ".json")
        if not p.exists():
            p = CACHE / (cache_key(path, s, "local") + ".json")
        return json.loads(p.read_text()) if p.exists() else None
    except Exception:
        return None


def analyze(mask: Image.Image) -> dict:
    """Cheap checks that point at cutouts worth a second look."""
    from scipy import ndimage
    small = np.asarray(resize_long(mask, 512), dtype=np.float32) / 255.0
    h, w = small.shape
    solid = small > 0.5
    area = float(solid.mean())
    flags = []
    if area < 0.04:
        flags.append("القص لقى جزء صغير أوي من الصورة، ممكن يكون مالقاش الشخص.")
    elif area > 0.92:
        flags.append("القص أخد الصورة كلها تقريباً، ممكن ما فصلش الخلفية.")
    edge = solid ^ ndimage.binary_erosion(solid)
    soft = float(((small > 0.08) & (small < 0.92)).sum())
    ratio = soft / max(float(edge.sum()), 1.0)
    if ratio > 7:
        flags.append("الحواف مش واضحة في أماكن كتير، غالباً شعر أو حاجة شفافة. بُص على الحواف.")
    lab, n = ndimage.label(solid)
    if n > 1:
        sizes = np.bincount(lab.ravel())[1:]
        extra = (sizes / (h * w) > 0.004).sum() - 1
        if extra > 0:
            flags.append("فيه أجزاء منفصلة عن الشخص، ممكن تكون حاجة من الخلفية أو ستاند.")
    touch = {"top": float(solid[0].mean()), "bottom": float(solid[-1].mean()),
             "left": float(solid[:, 0].mean()), "right": float(solid[:, -1].mean())}
    cols = np.where(solid.any(axis=0))[0]
    cx = float(cols.mean() / w) if cols.size else 0.5
    # full width of the person, soft edges (fingers, hair) included
    any_part = small > 0.15
    pc = np.where(any_part.any(axis=0))[0]
    pr = np.where(any_part.any(axis=1))[0]
    bbox = ([float(pc[0] / w), float((pc[-1] + 1) / w), float(pr[0] / h), float((pr[-1] + 1) / h)]
            if pc.size and pr.size else None)
    return {"flags": flags, "touch": touch, "cx": cx, "head_cx": head_center(solid), "bbox": bbox,
            "area": area, "soft_ratio": round(ratio, 2)}


def head_center(solid: np.ndarray) -> float:
    """Horizontal middle of the top of the person (the head), as a fraction of the width."""
    rows = np.where(solid.any(axis=1))[0]
    if not rows.size:
        return 0.5
    y0, y1 = rows[0], rows[-1]
    band = solid[y0:y0 + max(2, int((y1 - y0) * 0.18))]
    ys, xs = np.nonzero(band)
    return float(xs.mean() / solid.shape[1]) if xs.size else 0.5


class _UsePhotoshopInstead(Exception):
    pass


def _photoshop_mask(path: Path, img: Image.Image) -> Image.Image:
    import photoshop
    st = path.stat()
    base = f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}|photoshop"
    rp = CACHE / (hashlib.sha1(f"{base}|raw1".encode()).hexdigest() + "_raw.png")
    if rp.exists():
        try:
            m = Image.open(rp)
            m.load()
            if m.size == img.size:
                _touch(rp)
                return m.convert("L")
        except Exception:
            pass
    with _infer_lock:
        import time as _t
        if _t.time() < _ps_down_until:   # failed while this photo was waiting its turn
            raise photoshop.PhotoshopError("Photoshop متوقف مؤقتاً بعد آخر محاولة.")
        m = photoshop.mask(path)
    if m.size != img.size:
        m = m.resize(img.size, Image.LANCZOS)
    CACHE.mkdir(parents=True, exist_ok=True)
    m.save(rp, "PNG")
    return m


def _model_mask(path: Path, img: Image.Image, s: dict, engine: str = "local") -> Image.Image:
    """The cutter's own mask (Photoshop's or ours), cached on its own, so changing the
    edge options later does not cut the photo again."""
    if engine == "photoshop":
        return _photoshop_mask(path, img)
    from rembg import remove
    st = path.stat()
    base = f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}|{s['model']}"
    rp = CACHE / (hashlib.sha1(f"{base}|raw1".encode()).hexdigest() + "_raw.png")
    legacy = CACHE / (hashlib.sha1(f"{base}|False|v2".encode()).hexdigest() + ".png")
    for p in (rp, legacy):
        if p.exists():
            try:
                m = Image.open(p)
                m.load()
                if m.size == img.size:
                    _touch(p)
                    return m.convert("L")
            except Exception:
                pass
    with _infer_lock:
        mask = remove(img, session=get_session(s["model"]), only_mask=True, post_process_mask=False)
    mask = mask.convert("L")
    if mask.size != img.size:
        mask = mask.resize(img.size, Image.LANCZOS)
    CACHE.mkdir(parents=True, exist_ok=True)
    mask.save(rp, "PNG")
    return mask


def _compute_mask(path: Path, s: dict, engine: str = "local") -> tuple[Image.Image, Image.Image | None]:
    img, _ = open_image(path)
    mask = _model_mask(path, img, s, engine)
    fgfix = None
    if s["hair"]:
        mask, fgfix = _refine_hair(img, mask)
    if s.get("refine", True):
        import refine as studio_refine
        with _infer_lock:
            mask2, fg2, info = studio_refine.refine(img, mask)
        if info.get("refined"):
            mask, fgfix = mask2, fg2
    return mask, fgfix


def _refine_hair(img: Image.Image, mask: Image.Image):
    """ViTMatte for soft edges, plus foreground colours without the old background mixed in."""
    from rembg.bg import decontaminate_cutout
    from rembg.matting import vitmatte_alpha
    work = 2048
    img_s = resize_long(img, work)
    mask_s = mask.resize(img_s.size, Image.LANCZOS)
    erode = max(6, round(max(img_s.size) / 200))
    with _infer_lock:
        alpha_s = vitmatte_alpha(img_s, mask_s, erode_size=erode).convert("L")
    fg_s = decontaminate_cutout(img_s, alpha_s).convert("RGB")
    alpha = alpha_s.resize(img.size, Image.LANCZOS)
    return alpha, fg_s


def face_meta(path: Path) -> dict:
    try:
        img, _ = open_image(path, max_long=1200)
        face = detect_face(img)
    except Exception:
        face = None
    return {"face_v": 1, **(face or {"face_cx": None})}


def get_mask(path: Path, s: dict) -> tuple[Image.Image, Image.Image | None, dict]:
    """Subject mask at full size (cached), the edge colours if any, and the checks.
    Uses Photoshop when it is there and allowed; if Photoshop fails, falls back to ours."""
    import photoshop
    engine = effective_engine(s)
    if engine == "photoshop":
        try:
            return _get_mask(path, s, "photoshop")
        except (UserError, photoshop.Cancelled):
            raise
        except Exception as e:
            _photoshop_failed(str(e))
            if photoshop.cancel_event.is_set():
                raise photoshop.Cancelled()
    return _get_mask(path, s, "local")


def is_cut(path: Path, s: dict) -> bool:
    """Is this photo already cut (so showing it costs nothing)?"""
    return cached_meta(path, s) is not None


def cutter_used(path: Path, s: dict) -> str:
    """Which cutter the cached result came from, for the review panel."""
    for eng in ("photoshop", "local"):
        if (CACHE / f"{cache_key(path, s, eng)}.json").exists():
            return eng
    return ""


def _get_mask(path: Path, s: dict, engine: str):
    key = cache_key(path, s, engine)
    with _key_locks_guard:
        lock = _key_locks.setdefault(key, threading.Lock())
    with lock:
        mp, jp, fp = CACHE / f"{key}.png", CACHE / f"{key}.json", CACHE / f"{key}_fg.jpg"
        if mp.exists() and jp.exists():
            try:
                mask = Image.open(mp)
                mask.load()
                _touch(mp, jp, fp)
                fg = None
                if (s["hair"] or s.get("refine", True)) and fp.exists():
                    fg = Image.open(fp)
                    fg.load()
                meta = json.loads(jp.read_text())
                if "face_v" not in meta or "bbox" not in meta:  # cached by an older version
                    face = {k: meta[k] for k in meta if k.startswith("face")} if "face_v" in meta else face_meta(path)
                    meta = analyze(mask)
                    meta.update(face)
                    jp.write_text(json.dumps(meta, ensure_ascii=False))
                return mask, fg, meta
            except Exception:
                pass
        import photoshop
        if photoshop.cancel_event.is_set():   # Stop was pressed: don't start cutting
            raise photoshop.Cancelled()
        mask, fg = _compute_mask(path, s, engine)
        meta = analyze(mask)
        meta.update(face_meta(path))
        CACHE.mkdir(parents=True, exist_ok=True)
        mask.save(mp, "PNG")
        if fg is not None:
            fg.save(fp, "JPEG", quality=95)
        jp.write_text(json.dumps(meta, ensure_ascii=False))
        return mask, fg, meta


def shape_alpha(mask: Image.Image, s: dict, scale: float = 1.0) -> Image.Image:
    """Move the edge in or out and soften it. A round tool and a light smoothing after,
    so the edge stays natural (no stair steps), at any size, previews included."""
    import cv2
    r = float(s["edge_shift"]) * scale
    feather = float(s["feather"]) * scale
    if abs(r) < 0.05 and feather <= 0.05:
        return mask
    a = np.asarray(mask, dtype=np.float32) / 255.0
    if abs(r) >= 0.05:
        k = max(1, int(np.ceil(abs(r))))
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
        moved = cv2.erode(a, ker) if r < 0 else cv2.dilate(a, ker)
        moved = a + (moved - a) * (abs(r) / k)          # sub-pixel amounts
        moved = cv2.GaussianBlur(moved, (0, 0), max(0.6, abs(r) * 0.35))
        a = np.minimum(a, moved) if r < 0 else np.maximum(a, moved)
    if feather > 0.05:
        a = cv2.GaussianBlur(a, (0, 0), feather)
    return Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))


# ---------------- compose ----------------

def prepare(img, mask: Image.Image, fgfix: Image.Image | None, s: dict, scale: float = 1.0):
    """Foreground pixels and alpha (float32) ready to be put on any background.
    img is a PIL image, or a float array 0..255 (to keep 16-bit detail)."""
    if isinstance(img, np.ndarray):
        fg = img.astype(np.float32, copy=False)
        size = (fg.shape[1], fg.shape[0])
    else:
        fg = np.asarray(img, dtype=np.float32)
        size = img.size
    if mask.size != size:
        mask = mask.resize(size, Image.LANCZOS)
    alpha = np.asarray(shape_alpha(mask, s, scale), dtype=np.float32)[:, :, None] / 255.0
    if fgfix is not None:
        fix = np.asarray(fgfix.resize(size, Image.LANCZOS), dtype=np.float32)
        band = ((alpha > 0.02) & (alpha < 0.97)).astype(np.float32)
        band = np.asarray(Image.fromarray((band[:, :, 0] * 255).astype(np.uint8))
                          .filter(ImageFilter.GaussianBlur(2)), dtype=np.float32)[:, :, None] / 255.0
        fg = fg * (1 - band) + fix * band
    return fg, alpha


def reframe(fg: np.ndarray, alpha: np.ndarray, aspect: str, meta: dict):
    """Change the frame to another aspect ratio, adding background where it is safe and
    cropping only where adding would show a cut edge of the person."""
    target = ASPECTS.get(aspect)
    H, W = alpha.shape[:2]
    if not target or abs(W / H - target) < 0.004:
        return fg, alpha, "", (0, 0)
    t = meta.get("touch", {})
    touches = lambda side: t.get(side, 0) > 0.02  # noqa: E731
    if target > W / H:  # wider
        if touches("left") or touches("right"):
            H2 = max(1, round(W / target))
            top = 0 if touches("bottom") else (H - H2) // 2
            return fg[top:top + H2], alpha[top:top + H2], "اتقصت من تحت عشان الدراعات لامسة جوانب الصورة.", (0, -top)
        W2 = round(H * target)
        x0 = (W2 - W) // 2
        fg2 = np.zeros((H, W2, 3), np.float32)
        a2 = np.zeros((H, W2, 1), np.float32)
        fg2[:, x0:x0 + W] = fg
        a2[:, x0:x0 + W] = alpha
        return fg2, a2, "", (x0, 0)
    # taller
    if touches("top"):
        W2 = max(1, round(H * target))
        cx = int(meta.get("cx", 0.5) * W)
        x0 = int(np.clip(cx - W2 // 2, 0, W - W2))
        return fg[:, x0:x0 + W2], alpha[:, x0:x0 + W2], "اتقصت من الجوانب عشان الراس لامسة أعلى الصورة.", (-x0, 0)
    H2 = round(W / target)
    y0 = H2 - H if touches("bottom") else (H2 - H) // 2
    fg2 = np.zeros((H2, W, 3), np.float32)
    a2 = np.zeros((H2, W, 1), np.float32)
    fg2[y0:y0 + H] = fg
    a2[y0:y0 + H] = alpha
    return fg2, a2, "", (0, y0)


def add_logo(img: Image.Image, s: dict) -> Image.Image:
    p = Path(s["logo"]).expanduser()
    if not s["logo"] or not p.is_file():
        raise UserError("اختار ملف اللوجو، أو اقفل خيار اللوجو.")
    logo = Image.open(p).convert("RGBA")
    W, H = img.size
    lw = max(1, round(W * float(s["logo_size"]) / 100))
    lh = max(1, round(logo.height * lw / logo.width))
    logo = logo.resize((lw, lh), Image.LANCZOS)
    op = float(s["logo_opacity"]) / 100
    if op < 1:
        logo.putalpha(logo.getchannel("A").point(lambda v: round(v * op)))
    m = round(min(W, H) * float(s["logo_margin"]) / 100)
    pos = s["logo_pos"] if s["logo_pos"] in {a + b for a in "tmb" for b in "lcr"} else "br"
    x = {"l": m, "c": (W - lw) // 2, "r": W - lw - m}[pos[1]]
    y = {"t": m, "m": (H - lh) // 2, "b": H - lh - m}[pos[0]]
    out = img.convert("RGBA")
    out.alpha_composite(logo, (x, y))
    return out.convert("RGB")


def subject_x(meta: dict) -> float:
    """Middle of the face if one was found, else middle of the top of the person (0..1)."""
    for k in ("face_cx", "head_cx", "cx"):
        if meta.get(k) is not None:
            return float(meta[k])
    return 0.5


def placement(s: dict, meta: dict, w: int, h: int):
    """Where the person goes: shift (px) and scale about the bottom middle of the frame,
    plus notes when a cut edge of the person would show."""
    sc = max(float(s["subj_scale"]), 10) / 100
    dx = float(s["subj_x"]) / 100 * w
    dy = float(s["subj_y"]) / 100 * h
    t = meta.get("touch", {})
    notes = []
    if s["auto_center"]:
        hx = subject_x(meta)
        dxa = -(hx - 0.5) * w * sc
        bb = meta.get("bbox")
        fit = s.get("center_fit", "limit")
        if bb and fit != "allow":
            # sides where the person is whole in the photo must stay inside the frame
            free_l, free_r = t.get("left", 0) <= 0.02, t.get("right", 0) <= 0.02
            if fit == "shrink":
                lims = [sc]
                if free_l and hx > bb[0]:
                    lims.append(0.49 / (hx - bb[0]))
                if free_r and bb[1] > hx:
                    lims.append(0.49 / (bb[1] - hx))
                sc2 = max(0.1, min(lims))
                if sc2 < sc - 1e-3:
                    notes.append(f"الشخص اتصغّر لـ {round(sc2 * 100)}% عشان يتسنتر من غير ما يتقص.")
                    sc = sc2
                    dxa = -(hx - 0.5) * w * sc
            else:
                m = 0.01 * w
                base_l = (bb[0] * w - w / 2) * sc + w / 2 + dx
                base_r = (bb[1] * w - w / 2) * sc + w / 2 + dx
                lo = m - base_l if free_l else -1e12
                hi = (w - m) - base_r if free_r else 1e12
                if lo <= hi:
                    new = min(max(dxa, lo), hi)
                    if abs(new - dxa) > 0.5:
                        notes.append("السنتر اتقلّل شوية عشان ما يقصش إيد أو جزء من الشخص.")
                    dxa = new
        dx += dxa
    if t.get("bottom", 0) > 0.02 and dy < 0:
        dy = 0.0  # lifting a half-body would show where the photo cuts it
    if t.get("left", 0) > 0.02 and w / 2 * (1 - sc) + dx > 1:
        notes.append("طرف الشخص المقصوص بقى باين على الشمال.")
    if t.get("right", 0) > 0.02 and w / 2 * (1 + sc) + dx < w - 1:
        notes.append("طرف الشخص المقصوص بقى باين على اليمين.")
    if t.get("top", 0) > 0.02 and h * (1 - sc) + dy > 1:
        notes.append("الراس كانت لامسة فوق، وفوقها بقى باين مقصوص.")
    return dx, dy, sc, notes


def _shift(arr: np.ndarray, ix: int, iy: int) -> np.ndarray:
    """Move by whole pixels: every pixel is copied as it is, nothing is redrawn."""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    if abs(ix) >= w or abs(iy) >= h:
        return out
    out[max(0, iy):h + min(0, iy), max(0, ix):w + min(0, ix)] = \
        arr[max(0, -iy):h - max(0, iy), max(0, -ix):w - max(0, ix)]
    return out


def move_subject(fg: np.ndarray, alpha: np.ndarray, dx: float, dy: float, sc: float):
    """Place the person: scaled about the bottom middle of the frame, then moved.
    Without scaling the move is in whole pixels, so the person keeps every pixel exactly.
    Scaling has to redraw pixels; it uses Lanczos at full precision (16-bit safe)."""
    h, w = alpha.shape[:2]
    if abs(sc - 1) < 1e-3:
        ix, iy = int(round(dx)), int(round(dy))
        if ix == 0 and iy == 0:
            return fg, alpha
        return _shift(fg, ix, iy), _shift(alpha, ix, iy)
    import cv2
    nw, nh = max(1, round(w * sc)), max(1, round(h * sc))
    fg_s = np.clip(cv2.resize(fg.astype(np.float32), (nw, nh), interpolation=cv2.INTER_LANCZOS4), 0, 255)
    a_s = np.clip(cv2.resize(alpha[:, :, 0].astype(np.float32), (nw, nh), interpolation=cv2.INTER_LANCZOS4), 0, 1)
    ox, oy = int(round(w / 2 - nw / 2 + dx)), int(round(h - nh + dy))
    fg2 = np.zeros((h, w, 3), np.float32)
    a2 = np.zeros((h, w), np.float32)
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(w, ox + nw), min(h, oy + nh)
    if x1 > x0 and y1 > y0:
        fg2[y0:y1, x0:x1] = fg_s[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
        a2[y0:y1, x0:x1] = a_s[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    return fg2, a2[:, :, None]

def light_wrap(fg: np.ndarray, a: np.ndarray, bg: np.ndarray, s: dict) -> np.ndarray:
    """A little of the new background's light on the person's outer edge, so the person sits
    in the new background instead of looking pasted on. Very light by default; only a thin
    band at the edge changes, the rest of the person is untouched."""
    if not s.get("wrap_on") or float(s.get("wrap_amt", 0)) <= 0:
        return fg
    import cv2
    h, w = a.shape[:2]
    k = 4 if max(h, w) > 2000 else 1          # work small: the light is soft anyway
    sw, sh = max(8, w // k), max(8, h // k)
    width = max(1.0, max(sw, sh) * 0.0045 * float(s.get("wrap_size", 50)) / 50)
    a_s = cv2.resize(a[:, :, 0], (sw, sh), interpolation=cv2.INTER_AREA)
    bg_s = cv2.resize(bg, (sw, sh), interpolation=cv2.INTER_AREA)
    # light coming from the background around the person (background only, no person)
    out_w = 1 - a_s
    num = cv2.GaussianBlur(bg_s * out_w[:, :, None], (0, 0), width * 1.5)
    den = cv2.GaussianBlur(out_w, (0, 0), width * 1.5)[:, :, None]
    light = num / np.maximum(den, 1e-4)
    # where: just inside the edge, fading inwards
    near = cv2.GaussianBlur(out_w, (0, 0), width)
    band = np.clip(near * 2, 0, 1) * a_s
    weight = band * (float(s.get("wrap_amt", 30)) / 100) * 0.6
    light = cv2.resize(light, (w, h), interpolation=cv2.INTER_LINEAR)
    weight = cv2.resize(weight, (w, h), interpolation=cv2.INTER_LINEAR)[:, :, None]
    return fg + (light - fg) * weight


def compose_array(fg, alpha, s: dict, variant: dict, meta: dict, seed: int = 0):
    """The finished picture as a float array 0..255, before resizing and the logo."""
    h0, w0 = alpha.shape[:2]
    dx, dy, sc, pnotes = placement(s, meta, w0, h0)
    fg, alpha = move_subject(fg, alpha, dx, dy, sc)
    fg2, a2, note, (ox, _oy) = reframe(fg, alpha, variant["aspect"], meta)
    note = " ".join([*pnotes, note]).strip()
    h, w = a2.shape[:2]
    face_x = ((subject_x(meta) * w0 - w0 / 2) * sc + w0 / 2 + dx + ox) / w
    bg = background(s, w, h, seed, face_x)
    fg2 = light_wrap(fg2, a2, bg, s)
    return fg2 * a2 + bg * (1 - a2), note


def render(fg, alpha, s: dict, variant: dict, meta: dict, seed: int = 0, size_scale: float = 1.0):
    h0, w0 = alpha.shape[:2]
    dx, dy, sc, pnotes = placement(s, meta, w0, h0)
    fg, alpha = move_subject(fg, alpha, dx, dy, sc)
    fg2, a2, note, (ox, _oy) = reframe(fg, alpha, variant["aspect"], meta)
    note = " ".join([*pnotes, note]).strip()
    h, w = a2.shape[:2]
    face_x = ((subject_x(meta) * w0 - w0 / 2) * sc + w0 / 2 + dx + ox) / w
    bg = background(s, w, h, seed, face_x)
    fg2 = light_wrap(fg2, a2, bg, s)
    out = Image.fromarray(np.clip(fg2 * a2 + bg * (1 - a2) + 0.5, 0, 255).astype(np.uint8))
    del bg, fg2, a2
    if variant["resize"] == "long":
        out = resize_long(out, max(1, round(int(variant["long_edge"]) * size_scale)))
    if s["logo_on"]:
        out = add_logo(out, s)
    return out, note


def save_image(img: Image.Image, path: Path, variant: dict, s: dict, info: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = variant["format"]
    kw: dict = {}
    if info.get("icc"):
        kw["icc_profile"] = info["icc"]
    if s["keep_meta"] and info.get("exif") and fmt in ("jpg", "webp", "png"):
        kw["exif"] = info["exif"]
    q = int(variant["quality"])
    tmp = path.with_name("." + path.name + ".part")
    if fmt == "jpg":
        img.save(tmp, "JPEG", quality=q, subsampling=0 if q >= 90 else 2, optimize=True, **kw)
    elif fmt == "webp":
        img.save(tmp, "WEBP", quality=q, method=5, **kw)
    elif fmt == "png":
        img.save(tmp, "PNG", **kw)
    else:
        img.save(tmp, "TIFF", compression="tiff_lzw", **kw)
    tmp.replace(path)


TIFF_COMPRESSION = {1: None, 5: "lzw", 8: "zlib", 32946: "zlib", 50000: "zstd"}


def export_inplace(path: Path, s: dict, seed: int = 0) -> tuple[str, dict]:
    """For Lightroom «Edit In»: replace the background in the file Lightroom made and save it
    over itself, same format, size, bit depth and colour profile. No logo, no resizing."""
    import os
    ext = path.suffix.lower()
    if ext in (".psd", ".psb"):
        raise UserError("Lightroom بعت الصورة PSD. في إعدادات Edit In خلّي الصيغة TIFF.")
    s = dict(s, logo_on=False)
    variant = dict(DEFAULT_VARIANT, aspect="original", resize="none")
    mask, fgfix, meta = get_mask(path, s)
    tmp = path.with_name("." + path.stem + ".studio-part" + path.suffix)
    if ext in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as tf:
            page = tf.pages[0]
            arr = page.asarray()
            tags = page.tags
            orient = tags[274].value if 274 in tags else 1
            icc = tags[34675].value if 34675 in tags else None
            xmp = tags[700].value if 700 in tags else None
            comp = TIFF_COMPRESSION.get(int(page.compression), "zlib")
            res = None
            if 282 in tags and 283 in tags:
                res = (tags[282].value, tags[283].value)
            unit = int(tags[296].value) if 296 in tags else 2
        if int(orient) not in (0, 1) or arr.ndim != 3 or arr.shape[2] < 3:
            raise UserError("الصورة دي مش TIFF عادي (RGB ومعدولة). جرّب صيغة TIFF عادية من إعدادات Edit In.")
        if arr.dtype == np.uint16:
            maxv = 65535.0
        elif arr.dtype == np.uint8:
            maxv = 255.0
        else:
            raise UserError("الـ TIFF ده 32-bit. خلّي عمق الألوان 16-bit في إعدادات Edit In.")
        fg_arr = arr[:, :, :3].astype(np.float32) * (255.0 / maxv)
        fg, alpha = prepare(fg_arr, mask, fgfix, s)
        out, note = compose_array(fg, alpha, s, variant, meta, seed)
        data = np.clip(out * (maxv / 255.0) + 0.5, 0, maxv).astype(arr.dtype)
        extratags = []
        if icc is not None:
            b = bytes(icc)
            extratags.append((34675, 7, len(b), b, True))
        if xmp is not None:
            b = bytes(xmp) if not isinstance(xmp, str) else xmp.encode()
            extratags.append((700, 1, len(b), b, True))
        kw = {}
        if res:
            kw["resolution"] = (res[0], res[1])
            kw["resolutionunit"] = unit
        tifffile.imwrite(tmp, data, photometric="rgb", compression=comp, extratags=extratags,
                         metadata=None, **kw)
    else:
        img, info = open_image(path)
        fg, alpha = prepare(img, mask, fgfix, s)
        out, note = compose_array(fg, alpha, s, variant, meta, seed)
        pil = Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8))
        fmt = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png", ".webp": "webp"}.get(ext, "png")
        save_image(pil, tmp, dict(variant, format=fmt, quality=98), dict(s, keep_meta=True), info)
    os.replace(tmp, path)
    return note, meta


def cutout_png(path: Path, s: dict, dest: Path) -> Path:
    img, _ = open_image(path)
    mask, fgfix, _ = get_mask(path, s)
    fg, alpha = prepare(img, mask, fgfix, s)
    rgba = np.concatenate([np.clip(fg + 0.5, 0, 255), np.clip(alpha * 255 + 0.5, 0, 255)], axis=2).astype(np.uint8)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(dest, "PNG")
    return dest


def export_file(path: Path, targets: list[Path], s: dict, seed: int = 0) -> tuple[list[str], list[str], dict]:
    """Export one photo to all its variants. Returns (written paths, notes, meta)."""
    img, info = open_image(path)
    mask, fgfix, meta = get_mask(path, s)
    fg, alpha = prepare(img, mask, fgfix, s)
    written, notes = [], []
    for v, target in zip(s["variants"], targets):
        dest = resolve_conflict(target, s["conflict"])
        if dest is None:
            continue
        out, note = render(fg, alpha, s, v, meta, seed)
        save_image(out, dest, v, s, info)
        written.append(str(dest))
        if note:
            notes.append(f"{v['name']}: {note}")
    if s["cutouts"]:
        rgba = np.concatenate([np.clip(fg + 0.5, 0, 255), np.clip(alpha * 255 + 0.5, 0, 255)], axis=2).astype(np.uint8)
        cpath = resolve_conflict(cutouts_root(s, path) / (path.stem + ".png"), s["conflict"])
        if cpath is not None:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(rgba, "RGBA").save(cpath, "PNG")
            written.append(str(cpath))
    return written, notes, meta
