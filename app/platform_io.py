"""Things that work differently on macOS and Windows: picking files, notifications,
opening folders and files. Everything else in the app is the same on both."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW: no black console flashing up


def _run(args, **kw):
    if IS_WIN:
        kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run(args, **kw)


def _popen(args, **kw):
    if IS_WIN:
        kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.Popen(args, **kw)


# ---------------- choosing folders and files ----------------

def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pick_mac(kind: str, start: str, prompt: str) -> list[str]:
    loc = ""
    if start:
        d = Path(start).expanduser()
        d = d if d.is_dir() else d.parent
        if d.is_dir():
            loc = f" default location (POSIX file {_q(str(d))})"
    pr = f" with prompt {_q(prompt)}" if prompt else ""
    types = ' of type {"public.png", "public.jpeg", "public.tiff", "org.webmproject.webp"}'
    if kind == "folder":
        body = f"return POSIX path of (choose folder{pr}{loc})"
    elif kind == "files":
        body = (f"set fs to choose file{pr}{types}{loc} with multiple selections allowed\n"
                "set out to \"\"\nrepeat with f in fs\nset out to out & POSIX path of f & linefeed\nend repeat\nreturn out")
    else:
        body = f"return POSIX path of (choose file{pr}{types}{loc})"
    script = f'tell application "System Events"\nactivate\n{body}\nend tell'
    r = _run(["osascript", "-e", script], capture_output=True, text=True)
    paths = [p for p in r.stdout.split("\n") if p.strip()]
    return [p.rstrip("/") if kind == "folder" and len(p) > 1 else p for p in paths]


_TK_PICKER = r"""
import sys, json, tkinter as tk
from tkinter import filedialog
kind, start, title = sys.argv[1], sys.argv[2], sys.argv[3]
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True); root.update()
types = [("Images", "*.jpg *.jpeg *.png *.tif *.tiff *.webp"), ("All files", "*.*")]
if kind == "folder":
    r = filedialog.askdirectory(parent=root, initialdir=start or None, title=title)
    out = [r] if r else []
elif kind == "files":
    out = list(filedialog.askopenfilenames(parent=root, initialdir=start or None, title=title, filetypes=types))
else:
    r = filedialog.askopenfilename(parent=root, initialdir=start or None, title=title, filetypes=types)
    out = [r] if r else []
print(json.dumps(out))
"""


def _pick_win(kind: str, start: str, prompt: str) -> list[str]:
    import json
    d = ""
    if start:
        p = Path(start).expanduser()
        d = str(p if p.is_dir() else p.parent)
    r = _run([sys.executable, "-c", _TK_PICKER, kind, d, prompt or "Studio Background"],
             capture_output=True, text=True, encoding="utf-8")
    try:
        return [str(Path(x)) for x in json.loads(r.stdout.strip() or "[]")]
    except Exception:
        return []


def pick(kind: str, start: str = "", prompt: str = "") -> list[str]:
    return _pick_win(kind, start, prompt) if IS_WIN else _pick_mac(kind, start, prompt)


# ---------------- notifications ----------------

_WIN_TOAST = r"""
$t = '{TITLE}'; $m = '{TEXT}'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$([Security.SecurityElement]::Escape($t))</text><text>$([Security.SecurityElement]::Escape($m))</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(title: str, text: str):
    try:
        if IS_WIN:
            ps = _WIN_TOAST.replace("{TITLE}", title.replace("'", "''")).replace("{TEXT}", text.replace("'", "''"))
            _popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif IS_MAC:
            _popen(["osascript", "-e", f'display notification {_q(text)} with title {_q(title)} sound name "Glass"'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


# ---------------- opening things ----------------

def open_path(p: Path):
    """Open a folder in Finder / Explorer, or a file with its usual app."""
    if IS_WIN:
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        _run(["open", str(p)])


def reveal(p: Path):
    """Show a file selected in Finder / Explorer."""
    if IS_WIN:
        _run(["explorer", "/select,", str(p)])
    else:
        _run(["open", "-R", str(p)])
