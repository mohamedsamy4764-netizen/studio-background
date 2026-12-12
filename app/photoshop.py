"""Cut the subject out with the person's own Photoshop (Select Subject), in the background.

Photoshop is opened without being brought to the front, each photo is opened, Select
Subject is run, the selection is saved as a grey mask PNG, and the photo is closed
without saving. Nothing the person has open in Photoshop is touched.
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

IS_WIN = sys.platform.startswith("win")

BUNDLE_ID = "com.adobe.Photoshop"

JSX = r"""
(function () {
    var inPath = __IN__, outPath = __OUT__;
    var oldUnits = app.preferences.rulerUnits;
    var oldDialogs = app.displayDialogs;
    app.preferences.rulerUnits = Units.PIXELS;
    app.displayDialogs = DialogModes.NO;
    var doc = null, m = null;
    try {
        doc = app.open(new File(inPath));
        if (doc.mode != DocumentMode.RGB) { doc.changeMode(ChangeMode.RGB); }
        if (doc.layers.length > 1) { doc.flatten(); }
        var d = new ActionDescriptor();
        d.putBoolean(stringIDToTypeID("sampleAllLayers"), false);
        executeAction(stringIDToTypeID("autoCutout"), d, DialogModes.NO);
        var ch = doc.channels.add();
        doc.selection.store(ch, SelectionType.REPLACE);
        doc.selection.deselect();
        doc.activeChannels = [ch];
        doc.selection.selectAll();
        doc.selection.copy();
        m = app.documents.add(doc.width, doc.height, doc.resolution, "studio-mask",
                              NewDocumentMode.GRAYSCALE, DocumentFill.WHITE);
        m.paste();
        m.flatten();
        var o = new PNGSaveOptions();
        o.compression = 1;
        m.saveAs(new File(outPath), o, true, Extension.LOWERCASE);
        return "ok";
    } catch (e) {
        return "error: " + e;
    } finally {
        try { if (m) { m.close(SaveOptions.DONOTSAVECHANGES); } } catch (e2) {}
        try { if (doc) { doc.close(SaveOptions.DONOTSAVECHANGES); } } catch (e3) {}
        app.preferences.rulerUnits = oldUnits;
        app.displayDialogs = oldDialogs;
    }
})();
"""


class PhotoshopError(Exception):
    pass


class Cancelled(Exception):
    """The person pressed Stop."""


cancel_event = threading.Event()   # set by the app when the person presses Stop


def installed() -> str | None:
    """Path of the newest Photoshop app, or None."""
    if IS_WIN:
        bases = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", r"C:\Program Files")]
        apps = sorted({a for b in bases for a in glob.glob(os.path.join(b, "Adobe", "Adobe Photoshop*", "Photoshop.exe"))})
        return apps[-1] if apps else None
    apps = sorted(glob.glob("/Applications/Adobe Photoshop*/Adobe Photoshop*.app"))
    return apps[-1] if apps else None


def _run_jsx_windows(jsx: Path, timeout: float) -> str:
    """Run a script in Photoshop through COM (Windows). Photoshop starts by itself if needed."""
    result, error = {}, {}

    def work():
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                app = win32com.client.Dispatch("Photoshop.Application")
                result["v"] = str(app.DoJavaScriptFile(str(jsx)))
            finally:
                pythoncom.CoUninitialize()
        except Exception as e:  # noqa: BLE001
            error["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t0 = time.time()
    while t.is_alive():
        if cancel_event.is_set():
            raise Cancelled()
        if time.time() - t0 > timeout:
            raise PhotoshopError("Photoshop اتأخر جداً في الرد.")
        t.join(0.2)
    if "e" in error:
        raise PhotoshopError(f"Photoshop رجّع خطأ: {str(error['e'])[:160]}")
    return result.get("v", "")


def open_file(path: Path) -> bool:
    """Open a file in Photoshop (for the person to edit). False if Photoshop isn't there."""
    exe = installed()
    if not exe:
        return False
    if IS_WIN:
        subprocess.Popen([exe, str(path)])
        return True
    r = subprocess.run(["open", "-b", BUNDLE_ID, str(path)], capture_output=True)
    return r.returncode == 0


def _running() -> bool:
    if IS_WIN:
        return True
    r = subprocess.run(["osascript", "-e", f'application id "{BUNDLE_ID}" is running'],
                       capture_output=True, text=True)
    return r.stdout.strip() == "true"


def _js_str(p: str) -> str:
    return '"' + p.replace("\\", "/").replace('"', '\\"') + '"'


def ensure_running(timeout: float = 120) -> None:
    if not installed():
        raise PhotoshopError("Photoshop مش متسطب.")
    if IS_WIN:
        return  # COM starts Photoshop on first use
    if _running():
        return
    # -g: open in the background, without bringing it to the front
    subprocess.run(["open", "-g", "-b", BUNDLE_ID], capture_output=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        if _running():
            # give it a moment to finish starting before talking to it
            r = subprocess.run(["osascript", "-e", f'tell application id "{BUNDLE_ID}" to get name'],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                return
    raise PhotoshopError("Photoshop ما فتحش في الوقت المتوقع.")


def mask(image_path: Path, timeout: float = 240) -> "Image.Image":
    """Full-size subject mask (L image) from Photoshop's Select Subject."""
    from PIL import Image
    ensure_running()
    with tempfile.TemporaryDirectory(prefix="studio-ps-") as tmp:
        out = Path(tmp) / "mask.png"
        jsx = Path(tmp) / "cut.jsx"
        jsx.write_text(JSX.replace("__IN__", _js_str(str(image_path))).replace("__OUT__", _js_str(str(out))),
                       encoding="utf-8")
        if IS_WIN:
            res = _run_jsx_windows(jsx, timeout).strip()
            r = None
        else:
            script = (f'with timeout of {int(timeout)} seconds\n'
                      f'tell application id "{BUNDLE_ID}" to do javascript file (POSIX file "{jsx}")\n'
                      f'end timeout')
            proc = subprocess.Popen(["osascript", "-e", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            t0 = time.time()
            while proc.poll() is None:
                if cancel_event.is_set():
                    proc.kill()
                    raise Cancelled()
                if time.time() - t0 > timeout + 15:
                    proc.kill()
                    raise PhotoshopError("Photoshop اتأخر جداً في الرد.")
                time.sleep(0.2)
            out_s, err_s = proc.communicate()

            class _R:
                returncode, stdout, stderr = proc.returncode, out_s, err_s
            r = _R()
            res = (r.stdout or "").strip()
        if r is not None and r.returncode != 0:
            err = (r.stderr or "").strip()
            if "-1743" in err or "not allowed" in err.lower():
                raise PhotoshopError("الماك مش سامح للبرنامج يتحكم في Photoshop. اسمح له من System Settings ← Privacy & Security ← Automation.")
            raise PhotoshopError(f"Photoshop رجّع خطأ: {err[:160]}")
        if not res.startswith("ok") or not out.exists():
            raise PhotoshopError(f"Photoshop ما قدرش يقص الصورة: {res[:160]}")
        m = Image.open(out)
        m.load()
        return m.convert("L")
