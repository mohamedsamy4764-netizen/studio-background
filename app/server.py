"""Local dashboard server for Studio Background. Run: .venv/bin/python app/server.py"""
from __future__ import annotations

import base64
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).parent))
import engine  # noqa: E402
import lightroom  # noqa: E402
import platform_io  # noqa: E402
import photoshop as photoshop_mod  # noqa: E402

ROOT = engine.ROOT
STATIC = Path(__file__).parent / "static"
DATA = ROOT / "data"
SETTINGS = DATA / "settings.json"
PRESETS = DATA / "presets.json"
OVERRIDES = DATA / "overrides.json"
PORT_FILE = DATA / "port.txt"
PORT = 8765

BG_KEYS = ("bg_mode", "center", "edge", "rad_size", "rad_soft", "rad_x", "rad_y", "rad_shape")
APPROVED = {k: engine.DEFAULTS[k] for k in BG_KEYS}
OLD_BG_KEYS = ("white_area", "softness", "center_y", "rx", "ry")

lock = threading.RLock()
job = {"kind": "", "running": False, "total": 0, "done": 0, "current": "", "phase": "",
       "eta": None, "errors": [], "message": "", "out_dir": "", "written": 0, "id": 0}
queue: list[dict] = []
results: dict[str, dict] = {}        # path -> {"status", "notes", "error"}
version = {"n": 0, "settings": 0, "reason": ""}
cancel_current = threading.Event()
wake = threading.Event()
last_client = {"t": 0.0}
server_ref = {}


def bump():
    with lock:
        version["n"] += 1


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception:
        return default


def write_json(p: Path, data):
    DATA.mkdir(exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(p)


def settings_now() -> dict:
    return engine.merged(read_json(SETTINGS, {}))


def overrides() -> dict:
    return read_json(OVERRIDES, {})


def presets():
    p = read_json(PRESETS, None)
    if p is None:
        p = {"الخلفية المعتمدة": APPROVED}
        write_json(PRESETS, p)
    changed = False
    for name, v in p.items():  # presets saved before the radial was rebuilt
        if any(k in v for k in OLD_BG_KEYS):
            v["rad_y"] = v.get("center_y", APPROVED["rad_y"])
            for k in OLD_BG_KEYS:
                v.pop(k, None)
            for k in BG_KEYS:
                v.setdefault(k, APPROVED[k])
            changed = True
    if changed:
        write_json(PRESETS, p)
    return p


_i18n = {}


def tr(text: str) -> str:
    """English version of an Arabic message, when the interface is set to English."""
    import re
    try:
        if not text or settings_now().get("lang") != "en" or not re.search("[\u0600-\u06FF]", text):
            return text
        if not _i18n:
            d = json.loads((STATIC / "i18n.json").read_text("utf-8"))
            _i18n["exact"] = d["exact"]
            _i18n["pat"] = [(re.compile(a), b.replace("$1", "\\1")) for a, b in d["patterns"]]
            keys = sorted((k for k in d["exact"] if len(k) >= 3), key=len, reverse=True)
            _i18n["keys"] = [(re.compile("(?<![\u0600-\u06FF])" + re.escape(k) + "(?![\u0600-\u06FF])"), d["exact"][k]) for k in keys]
        t = text.strip()
        if t in _i18n["exact"]:
            return text.replace(t, _i18n["exact"][t])
        out = text
        for rx, rep in _i18n["pat"]:
            out = rx.sub(rep, out)
        if re.search("[\u0600-\u06FF]", out):
            for rx, rep in _i18n["keys"]:
                out = rx.sub(lambda m, rep=rep: rep, out)
        return out
    except Exception:
        return text


def notify(title: str, text: str):
    platform_io.notify(title, tr(text))


notice = {"id": 0, "text": "", "detail": ""}
# Nothing is cut until the person presses Start; Stop really stops and nothing restarts.
run_state = {"active": False}
activity = {"t": time.time()}
IDLE_QUIT_MINUTES = 30


def idle_watch():
    """Close the app by itself when nobody has used it for a while and nothing is running,
    so it does not sit in the background (and the cache gets cleaned on the way out)."""
    while True:
        time.sleep(60)
        with lock:
            busy = job["running"] or bool(queue)
        last = max(activity["t"], last_client["t"])
        if not busy and time.time() - last > IDLE_QUIT_MINUTES * 60:
            server_ref["srv"].shutdown()
            return


def on_quit():
    """Housekeeping when the app closes."""
    try:
        if settings_now().get("clear_on_quit", True):
            engine.clean_cache(everything=True)
        else:
            engine.clean_cache()
    except Exception:
        pass


def trim_log():
    log = DATA / "server.log"
    try:
        if log.exists() and log.stat().st_size > 1024 * 1024:
            log.write_bytes(log.read_bytes()[-200_000:])
    except OSError:
        pass


def engine_notice(title: str, text: str, detail: str = ""):
    notify(title, text)
    with lock:
        notice.update(id=notice["id"] + 1, text=text, detail=detail)


engine.on_notice = engine_notice


# ---------------- background worker ----------------

def enqueue(kind: str, s: dict, files: list[Path], plan=None, label=""):
    with lock:
        if kind == "prepare" and not run_state["active"]:
            return
        if kind == "prepare":
            if job["running"] and job["kind"] == "prepare" and job.get("key") == source_key(s):
                return
            queue[:] = [j for j in queue if j["kind"] != "prepare"]
            queue.append({"kind": kind, "s": s, "files": files, "plan": plan, "label": label, "key": source_key(s)})
        else:
            queue[:] = [j for j in queue if j["kind"] != "prepare"]
            queue.insert(sum(1 for j in queue if j["kind"] == "export"),
                         {"kind": kind, "s": s, "files": files, "plan": plan, "label": label})
            if job["running"] and job["kind"] == "prepare":
                cancel_current.set()
    wake.set()


def source_key(s: dict) -> str:
    return json.dumps([s["src_mode"], s["src"], s["src_files"], s["recursive"]], ensure_ascii=False)


def worker():
    while True:
        wake.wait()
        with lock:
            if not queue:
                wake.clear()
                continue
            j = queue.pop(0)
            cancel_current.clear()
            photoshop_mod.cancel_event.clear()
            job.update(kind=j["kind"], running=True, total=len(j["files"]), done=0, current="",
                       phase="بيبدأ", eta=None, errors=[], message="", out_dir="", written=0,
                       id=job["id"] + 1, key=j.get("key"), label=j.get("label", ""))
        try:
            if j["kind"] == "prepare":
                run_prepare(j)
            elif j["kind"] == "inplace":
                run_inplace(j)
            else:
                run_export(j)
        except Exception as e:  # never let the worker die
            with lock:
                job.update(phase="خطأ", message=f"حصلت مشكلة: {e}")
        finally:
            with lock:
                job.update(running=False, current="")
                activity["t"] = time.time()
            try:
                engine.clean_cache()
            except Exception:
                pass
            bump()


def eta_update(t0: float, done: int, total: int):
    if done:
        per = (time.time() - t0) / done
        job["eta"] = round(per * (total - done))


def run_prepare(j):
    s, ov = j["s"], overrides()
    t0, counted = None, 0
    for i, f in enumerate(j["files"]):
        if cancel_current.is_set():
            with lock:
                job["phase"] = "اتوقف"
            return
        sf = engine.with_override(s, ov.get(str(f)))
        if engine.cached_meta(f, sf) is not None:
            with lock:
                job["done"] = i + 1
            continue
        with lock:
            job.update(phase="بيجهّز", current=f.name)
            if not engine._sessions:
                job["phase"] = "بيجهّز موديل القص (أول مرة بس بينزّل حوالي ١ جيجا)"
        try:
            engine.get_mask(f, sf)
        except photoshop_mod.Cancelled:
            with lock:
                job["phase"] = "اتوقف"
            return
        except Exception as e:
            with lock:
                results[str(f)] = {"status": "error", "error": str(e), "notes": []}
        if t0 is None:
            t0 = time.time()
        else:
            counted += 1
        with lock:
            job["done"] = i + 1
            if counted:
                job["eta"] = round((time.time() - t0) / counted * (len(j["files"]) - i - 1))
        bump()
    with lock:
        job["phase"] = "خلص"


def run_export(j):
    s, files, plan, ov = j["s"], j["files"], j["plan"], overrides()
    with lock:
        job["out_dir"] = str(plan[0][0].parent.parent if len(s["variants"]) > 1 else plan[0][0].parent)
        job["phase"] = "بيجهّز موديل القص (أول مرة بس بينزّل حوالي ١ جيجا)" if not engine._sessions else "شغال"
    t0 = time.time()
    written = 0
    for i, (f, targets) in enumerate(zip(files, plan)):
        if cancel_current.is_set():
            with lock:
                job["phase"] = "اتوقف"
            break
        with lock:
            job["current"] = f.name
        try:
            w, notes, meta = engine.export_file(f, targets, engine.with_override(s, ov.get(str(f))), seed=i)
            written += len(w)
            with lock:
                results[str(f)] = {"status": "exported", "notes": notes, "error": ""}
        except photoshop_mod.Cancelled:
            with lock:
                job["phase"] = "اتوقف"
            break
        except engine.UserError as e:
            with lock:
                job.update(phase="خطأ", message=str(e))
            return
        except Exception as e:
            with lock:
                job["errors"].append(f"{f.name}: {e}")
                results[str(f)] = {"status": "error", "error": str(e), "notes": []}
        with lock:
            job["done"] = i + 1
            job["written"] = written
            job["phase"] = "شغال"
            eta_update(t0, i + 1, len(files))
        bump()
    else:
        with lock:
            job["phase"] = "خلص"
    if s["notify"]:
        errs = len(job["errors"])
        msg = f"خلص {job['done']} صورة" + (f"، و{errs} فيهم مشكلة" if errs else "")
        if job["phase"] == "اتوقف":
            msg = f"اتوقف بعد {job['done']} صورة"
        notify("Studio Background", msg)


def run_inplace(j):
    """Lightroom «Edit In»: change the files Lightroom made, in place."""
    s, files, ov = j["s"], j["files"], overrides()
    with lock:
        job["out_dir"] = str(files[0].parent)
        job["phase"] = "بيجهّز موديل القص (أول مرة بس بينزّل حوالي ١ جيجا)" if not engine._sessions else "شغال"
    t0 = time.time()
    for i, f in enumerate(files):
        if cancel_current.is_set():
            with lock:
                job["phase"] = "اتوقف"
            break
        with lock:
            job["current"] = f.name
        try:
            note, _meta = engine.export_inplace(f, engine.with_override(s, ov.get(str(f))), seed=i)
            with lock:
                results[str(f)] = {"status": "exported", "notes": [note] if note else [], "error": ""}
        except photoshop_mod.Cancelled:
            with lock:
                job["phase"] = "اتوقف"
            break
        except engine.UserError as e:
            with lock:
                job.update(phase="خطأ", message=str(e))
                results[str(f)] = {"status": "error", "error": str(e), "notes": []}
            break
        except Exception as e:
            with lock:
                job["errors"].append(f"{f.name}: {e}")
                results[str(f)] = {"status": "error", "error": str(e), "notes": []}
        with lock:
            job["done"] = i + 1
            job["written"] = i + 1
            job["phase"] = "شغال"
            eta_update(t0, i + 1, len(files))
        bump()
    else:
        with lock:
            job["phase"] = "خلص"
    if s["notify"]:
        errs = len(job["errors"])
        notify("Studio Background", f"Lightroom: خلص {job['done']} صورة" + (f"، و{errs} فيهم مشكلة" if errs else ""))


# ---------------- previews and thumbnails ----------------

_pv_cache: OrderedDict = OrderedDict()
_thumb_cache: OrderedDict = OrderedDict()


def lru_put(c: OrderedDict, k, v, n):
    c[k] = v
    c.move_to_end(k)
    while len(c) > n:
        c.popitem(last=False)


def to_data_url(img, q=90) -> str:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


_single = {"seq": 0}
_single_lock = threading.Lock()


def cut_one(f: Path, sf: dict):
    """While stopped: cut only the photo being looked at, one at a time, newest wins."""
    with lock:
        _single["seq"] += 1
        me = _single["seq"]
    with _single_lock:
        if _single["seq"] != me:
            return False          # the user already moved to another photo
        if not job["running"]:
            photoshop_mod.cancel_event.clear()   # an old Stop shouldn't block this one photo
        engine.get_mask(f, sf)
    bump()
    return True


def preview(body: dict):
    s = engine.merged(body.get("settings"))
    f = Path(body.get("path", ""))
    if not f.is_file():
        raise engine.UserError("الصورة دي مش موجودة.")
    sf = engine.with_override(s, overrides().get(str(f)))
    vi = int(body.get("variant", -1))
    variant = s["variants"][vi] if 0 <= vi < len(s["variants"]) else dict(engine.DEFAULT_VARIANT, resize="none")
    long = max(400, min(8000, int(body.get("long") or 1600)))
    if not run_state["active"] and not engine.is_cut(f, sf) and not cut_one(f, sf):
        img, _ = engine.open_image(f, max_long=long)
        W, H = engine.full_size(f)
        return {"skipped": True, "before": to_data_url(img), "after": to_data_url(img), "flags": [],
                "note": "", "same_frame": True, "full": [W, H], "size": list(img.size)}
    key = (str(f), f.stat().st_mtime_ns, sf["model"], bool(sf["hair"]), long)
    hit = _pv_cache.get(key)
    if hit is None:
        mask, fgfix, meta = engine.get_mask(f, sf)
        W, H = engine.full_size(f)
        img, _ = engine.open_image(f, max_long=long)
        hit = (img, mask.resize(img.size, Image.LANCZOS), fgfix, meta, max(img.size) / max(W, H), (W, H))
        lru_put(_pv_cache, key, hit, 6)
    img, mask, fgfix, meta, scale, full = hit
    fg, alpha = engine.prepare(img, mask, fgfix, sf, scale)
    out, note = engine.render(fg, alpha, sf, variant, meta, size_scale=scale)
    if max(out.size) > long:
        out = engine.resize_long(out, long)
    bump()
    q = 92 if long > 1600 else 90
    return {"before": to_data_url(img, q), "after": to_data_url(out, q), "flags": meta.get("flags", []),
            "note": note, "same_frame": out.size == img.size, "full": list(full), "size": list(out.size)}


def layers(body: dict):
    """The person and the background apart, so the page can drag the person smoothly."""
    s = engine.merged(body.get("settings"))
    f = Path(body.get("path", ""))
    if not f.is_file():
        raise engine.UserError("الصورة دي مش موجودة.")
    sf = engine.with_override(s, overrides().get(str(f)))
    if not run_state["active"] and not engine.is_cut(f, sf) and not cut_one(f, sf):
        raise engine.UserError("اتنقلت لصورة تانية.")
    mask, fgfix, meta = engine.get_mask(f, sf)
    W, H = engine.full_size(f)
    img, _ = engine.open_image(f, max_long=1100)
    scale = max(img.size) / max(W, H)
    fg, alpha = engine.prepare(img, mask.resize(img.size, Image.LANCZOS), fgfix, sf, scale)
    rgba = np.concatenate([np.clip(fg + 0.5, 0, 255), np.clip(alpha * 255 + 0.5, 0, 255)], axis=2).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", compress_level=1)
    w, h = img.size
    dx, _dy, sc, _n = engine.placement(sf, meta, w, h)
    face_x = ((engine.subject_x(meta) * w - w / 2) * sc + w / 2 + dx) / w
    bg = Image.fromarray(np.clip(engine.background(sf, w, h, 0, face_x) + 0.5, 0, 255).astype(np.uint8))
    return {"fg": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "bg": to_data_url(bg), "head_cx": engine.subject_x(meta),
            "touch": meta.get("touch", {}), "bbox": meta.get("bbox")}


def bg_preview(body: dict):
    """The background alone, for the empty screen before any photo is chosen."""
    s = engine.merged(body.get("settings"))
    w = max(60, min(900, int(body.get("w") or 420)))
    h = max(60, min(1200, int(body.get("h") or 560)))
    bg = Image.fromarray(np.clip(engine.background(s, w, h, 0, 0.5) + 0.5, 0, 255).astype(np.uint8))
    return {"bg": to_data_url(bg)}


def thumb(path: Path, size: int) -> bytes:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, size)
    if key in _thumb_cache:
        return _thumb_cache[key]
    im = Image.open(path)
    if im.format == "JPEG":
        im.draft("RGB", (size * 2, size * 2))
    im = ImageOps.exif_transpose(im)
    im.thumbnail((size, size))
    buf = io.BytesIO()
    if im.mode in ("RGBA", "LA", "P"):
        im.convert("RGBA").save(buf, "PNG")
    else:
        im.convert("RGB").save(buf, "JPEG", quality=82)
    data = buf.getvalue()
    lru_put(_thumb_cache, key, data, 600)
    return data


def file_list(s: dict, start_prepare=True):
    files = engine.sources(s)
    ov = overrides()
    out, missing = [], []
    for f in files:
        sf = engine.with_override(s, ov.get(str(f)))
        meta = engine.cached_meta(f, sf)
        r = results.get(str(f), {})
        if r.get("status") == "error":
            status = "error"
        elif meta is None:
            status = "pending"
            missing.append(f)
        elif meta.get("flags"):
            status = "flag"
        else:
            status = "ready"
        out.append({"path": str(f), "name": f.name, "status": status,
                    "flags": (meta or {}).get("flags", []), "override": str(f) in ov, "ov": ov.get(str(f)),
                    "exported": r.get("status") == "exported", "notes": r.get("notes", []),
                    "error": r.get("error", "")})
    if start_prepare and missing and run_state["active"]:
        enqueue("prepare", s, missing)
    return out


def pick(kind: str, start: str = "", prompt: str = "") -> list[str]:
    return platform_io.pick(kind, start, prompt)


# ---------------- http ----------------

import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def allowed(self) -> bool:
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        origin = self.headers.get("Origin")
        return origin in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self.send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/i18n.json":
            return self.send(200, (STATIC / "i18n.json").read_bytes(), "application/json; charset=utf-8")
        if u.path == "/api/cache":
            return self.send(200, {"size": engine.cache_size()})
        if u.path == "/api/ping":
            return self.send(200, {"app": "studio-background"})
        if u.path == "/api/init":
            import photoshop
            return self.send(200, {"settings": settings_now(), "defaults": engine.DEFAULTS,
                                   "presets": presets(), "lightroom": lightroom.status(),
                                   "photoshop": bool(photoshop.installed()),
                                   "platform": "win" if platform_io.IS_WIN else "mac"})
        if u.path == "/api/status":
            last_client["t"] = time.time()
            with lock:
                return self.send(200, {"job": {k: v for k, v in job.items() if k != "key"},
                                       "queue": sum(1 for j in queue if j["kind"] == "export"),
                                       "version": version["n"], "settings_rev": version["settings"],
                                       "settings_reason": version["reason"],
                                       "notice": dict(notice), "active": run_state["active"]})
        if u.path == "/api/thumb":
            qs = parse_qs(u.query)
            p = Path(qs.get("path", [""])[0]).expanduser()
            size = max(40, min(1000, int(qs.get("size", ["200"])[0])))
            if p.suffix.lower() in engine.EXTS and p.is_file():
                try:
                    data = thumb(p, size)
                    return self.send(200, data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
                except Exception:
                    pass
            return self.send(404, {"error": "not found"})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed() or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            self.send(200, self.route(urlparse(self.path).path, body))
        except engine.UserError as e:
            self.send(400, {"error": str(e)})
        except Exception as e:
            self.send(500, {"error": f"حصلت مشكلة: {e}"})

    def route(self, path, b):
        if path == "/api/settings":
            write_json(SETTINGS, engine.merged(b))
            if b.get("_reload"):  # changed from outside the page: tell open pages to reload
                with lock:
                    version["settings"] += 1
                    version["reason"] = str(b.get("_reason") or "")
            return {"ok": True}
        if path == "/api/pick":
            return {"paths": pick(b.get("kind", "folder"), b.get("start", ""), b.get("prompt", ""))}
        if path == "/api/files":
            s = engine.merged(b)
            return {"files": file_list(s)}
        if path == "/api/preview":
            return preview(b)
        if path == "/api/layers":
            return layers(b)
        if path == "/api/bgpreview":
            return bg_preview(b)
        if path == "/api/override":
            ov = overrides()
            p = b.get("path", "")
            if b.get("values"):
                ov[p] = {k: b["values"][k] for k in engine.OVERRIDE_KEYS if k in b["values"]}
            else:
                ov.pop(p, None)
            write_json(OVERRIDES, ov)
            bump()
            return {"ok": True}
        if path == "/api/export":
            s = engine.merged(b.get("settings"))
            only = [Path(p) for p in b.get("only") or []]
            if only:
                all_files = engine.sources(s)
                idx = {str(f): i for i, f in enumerate(all_files)}
                files, plan = engine.validate(s, all_files)
                pick_i = [idx[str(f)] for f in only if str(f) in idx]
                files, plan = [files[i] for i in pick_i], [plan[i] for i in pick_i]
                if not files:
                    raise engine.UserError("الصورة دي مش ضمن الصور المختارة.")
            else:
                files, plan = engine.validate(s)
                write_json(SETTINGS, s)
            enqueue("export", s, files, plan)
            return {"ok": True, "count": len(files)}
        if path == "/api/inbox":
            files = [Path(p) for p in b.get("files") or [] if Path(p).suffix.lower() in engine.EXTS | {".psd", ".psb"}]
            files = [f for f in files if f.is_file()]
            if not files:
                raise engine.UserError("مفيش صور في اللي اتبعت.")
            s = settings_now()
            s.update(src_mode="files", src_files=[str(f) for f in files])
            write_json(SETTINGS, s)
            if b.get("inplace"):
                bad = [f.name for f in files if f.suffix.lower() in (".psd", ".psb")]
                if bad:
                    notify("Studio Background", "Lightroom بعت PSD. خلّي صيغة Edit In تبقى TIFF.")
                    raise engine.UserError("خلّي صيغة Edit In في Lightroom تبقى TIFF.")
                enqueue("inplace", s, files, None, label="Lightroom Edit In")
            print(f"[inbox] {time.strftime('%H:%M:%S')} Lightroom sent {len(files)} photos", flush=True)
            with lock:
                version["settings"] += 1
                version["reason"] = "lightroom_ip" if b.get("inplace") else "lightroom"
            bump()
            if time.time() - last_client["t"] > 6:
                webbrowser.open(f"http://127.0.0.1:{self.server.server_address[1]}/")
            return {"ok": True}
        if path in ("/api/cancel", "/api/stop"):
            with lock:
                run_state["active"] = False
                queue[:] = []
            cancel_current.set()
            photoshop_mod.cancel_event.set()
            bump()
            return {"ok": True, "active": False}
        if path == "/api/start":
            with lock:
                run_state["active"] = True
            photoshop_mod.cancel_event.clear()
            s = engine.merged(b) if b else settings_now()
            file_list(s)          # queues the photos that aren't cut yet
            bump()
            return {"ok": True, "active": True}
        if path == "/api/photoshop":
            s = engine.with_override(engine.merged(b.get("settings")), overrides().get(b.get("path", "")))
            f = Path(b.get("path", ""))
            dest = engine.cutouts_root(s, f) / (f.stem + ".png")
            engine.cutout_png(f, s, dest)
            import photoshop
            if not photoshop.open_file(dest):
                platform_io.reveal(dest)
                return {"message": "Photoshop مش متسطب على الجهاز ده، فتحتلك مكان الملف الشفاف."}
            return {"message": "اتفتحت في Photoshop."}
        if path == "/api/presets/save":
            name = (b.get("name") or "").strip()
            if not name:
                raise engine.UserError("اكتب اسم للـ preset.")
            p = presets()
            p[name] = {k: v for k, v in engine.merged(b.get("settings")).items()
                       if k not in ("src", "out_dir", "src_files", "src_mode", "recursive", "lang")}
            write_json(PRESETS, p)
            return {"presets": p}
        if path == "/api/presets/delete":
            p = presets()
            p.pop(b.get("name", ""), None)
            write_json(PRESETS, p)
            return {"presets": p}
        if path == "/api/open":
            target = Path(b.get("path", "")).expanduser()
            if target.exists():
                platform_io.open_path(target)
            return {"ok": True}
        if path == "/api/lightroom/install":
            return lightroom.install(ROOT)
        if path == "/api/quit":
            threading.Thread(target=lambda: (time.sleep(0.3), server_ref["srv"].shutdown()), daemon=True).start()
            return {"ok": True}
        if path == "/api/cache/clear":
            with lock:
                if job["running"] or queue:
                    raise engine.UserError("استنى لما الشغل اللي شغال يخلص.")
            freed = engine.clean_cache(everything=True)
            _pv_cache.clear()
            bump()
            return {"freed": freed, "size": engine.cache_size()}
        raise engine.UserError("طلب مش معروف")


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1) as r:
            return b"studio-background" in r.read()
    except Exception:
        return False


def main():
    DATA.mkdir(exist_ok=True)
    url = f"http://127.0.0.1:{PORT}/"
    if already_running(PORT):
        print(tr("البرنامج شغال بالفعل، بنفتح الصفحة."))
        if "--no-browser" not in sys.argv:
            webbrowser.open(url)
        return
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    PORT_FILE.write_text(str(port))
    server_ref["srv"] = srv
    try:
        if not os.environ.get("STUDIO_KEEP_APPS"):   # test copies set this so they don't take over Lightroom's helper
            lightroom.ensure_app(ROOT)
    except Exception as e:
        print(tr("ما قدرناش نجهّز برنامج Lightroom:"), e)
    trim_log()
    try:
        engine.clean_cache()
    except Exception:
        pass
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=idle_watch, daemon=True).start()
    print(tr(f"Studio Background شغال على {url}"))
    print(tr("سيب الشباك ده مفتوح طول ما إنت شغال. اقفله لما تخلص."))
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        on_quit()
        try:
            if PORT_FILE.read_text() == str(port):
                PORT_FILE.unlink()
        except Exception:
            pass
        os._exit(0)


if __name__ == "__main__":
    main()
