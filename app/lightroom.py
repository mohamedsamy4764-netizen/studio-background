"""The small Mac app that Lightroom's «After Export» opens, and its link into Lightroom.

The app (Studio Background.app) is compiled with osacompile from an AppleScript that
knows where this folder is. Opened with photos (by Lightroom, or by dropping photos on
its icon) it hands them to the dashboard, which exports them with the current settings.
Opened on its own, it just opens the dashboard without a Terminal window.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")

APP_NAME = "Studio Background.app"
EDIT_APP_NAME = "Studio Background Edit-In.app"
STAMP = "Contents/Resources/studio_root.txt"
if IS_WIN:
    EXPORT_ACTIONS = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "Adobe" / "Lightroom" / "Export Actions"
else:
    EXPORT_ACTIONS = Path.home() / "Library/Application Support/Adobe/Lightroom/Export Actions"
# The two small helper apps live on the Mac's own disk. The app folder itself may be on an
# external drive (ExFAT), where macOS cannot keep an app's signature intact.
APPS_DIR = Path.home() / "Applications" / "Studio Background"
# The Python environment lives on the Mac's own disk too: an external ExFAT drive
# breaks Python package installs (macOS adds hidden "._" files next to every file).
ENV_DIR = Path.home() / "Library" / "Application Support" / "Studio Background" / "venv"
ENV_PY = ENV_DIR / "bin" / "python"


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _script(root: Path, flag: str = "") -> str:
    py = str(ENV_PY)
    handoff = str(root / "app/handoff.py")
    setup = str(root / "Setup.command")
    return f'''
property rootPy : {_q(py)}
property handoffPy : {_q(handoff)}
property setupCmd : {_q(setup)}
property rootFolder : {_q(str(root))}

on run
	my handOff({{}})
end run

on open theItems
	set ps to {{}}
	repeat with i in theItems
		set end of ps to POSIX path of i
	end repeat
	my handOff(ps)
end open

on handOff(ps)
	try
		do shell script "test -e " & quoted form of setupCmd
	on error
		display alert "Studio Background" message ("فولدر البرنامج مش موجود. لو هو على هارد خارجي، وصّل الهارد وجرّب تاني." & return & "The app folder is missing. If it is on an external drive, connect the drive and try again." & return & return & rootFolder) as warning
		return
	end try
	try
		do shell script "test -x " & quoted form of rootPy
	on error
		do shell script "open " & quoted form of setupCmd
		return
	end try
	set cmd to quoted form of rootPy & " " & quoted form of handoffPy & "{{FLAG}}"
	repeat with p in ps
		set cmd to cmd & " " & quoted form of (p as text)
	end repeat
	do shell script cmd & " > /dev/null 2>&1 &"
end handOff
'''


def app_path(root: Path) -> Path:
    return APPS_DIR / APP_NAME


def edit_app_path(root: Path) -> Path:
    return APPS_DIR / EDIT_APP_NAME


def windows_exe(edit_in: bool = False) -> Path:
    """On Windows the helper programs are .exe files made by the installer in the
    Python environment (see pyproject.toml)."""
    scripts = Path(sys.executable).resolve().parent
    return scripts / ("studio-background-edit-in.exe" if edit_in else "studio-background.exe")


def ensure_app(root: Path) -> Path:
    """Build both apps (in ~/Applications/Studio Background) if missing or built for another
    folder, and put shortcuts to them in the app folder. Returns the main one."""
    if IS_WIN:
        return windows_exe()
    APPS_DIR.mkdir(parents=True, exist_ok=True)
    _build(root, edit_app_path(root), " --inplace", "edit-in")
    main = _build(root, app_path(root), "", "app")
    for app in (main, edit_app_path(root)):
        link = root / app.name
        try:
            if link.is_symlink() and link.resolve() == app.resolve():
                continue
            if link.is_symlink() or link.is_file():
                link.unlink()
            elif link.is_dir():
                continue  # an old full copy of the app: leave it alone
            link.symlink_to(app)
        except OSError:
            pass
    return main


def _build(root: Path, app: Path, flag: str, name: str) -> Path:
    stamp = app / STAMP
    want = f"{root}|{flag}|v3"
    if app.exists() and stamp.exists() and stamp.read_text() == want:
        return app
    if app.exists():
        subprocess.run(["rm", "-rf", str(app)], check=True)
    src = root / "data" / f"{name}.applescript"
    src.parent.mkdir(exist_ok=True)
    src.write_text(_script(root).replace("{FLAG}", flag), "utf-8")
    subprocess.run(["osacompile", "-o", str(app), str(src)], check=True, capture_output=True)
    # The stamp sits outside the signed script, written before Gatekeeper ever sees the app.
    stamp.write_text(want)
    subprocess.run(["codesign", "--force", "--deep", "-s", "-", str(app)], capture_output=True)
    return app


def link_path() -> Path:
    return EXPORT_ACTIONS / ("Studio Background.lnk" if IS_WIN else APP_NAME)


def _windows_shortcut(link: Path, target: Path):
    def ps(x: str) -> str:
        return x.replace("'", "''")
    cmd = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{ps(str(link))}');"
           f"$s.TargetPath='{ps(str(target))}';$s.WorkingDirectory='{ps(str(target.parent))}';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                   capture_output=True, creationflags=0x08000000)


def status() -> dict:
    lp = link_path()
    return {"installed": lp.is_symlink() or lp.exists(),
            "lightroom_found": EXPORT_ACTIONS.parent.exists()}


def install(root: Path) -> dict:
    app = ensure_app(root)
    if not EXPORT_ACTIONS.parent.exists():
        return {"ok": False, "message": "ما لقيناش Lightroom Classic على الجهاز ده. لو عندك Lightroom، افتحه مرة الأول وبعدين جرّب تاني.",
                **status()}
    EXPORT_ACTIONS.mkdir(parents=True, exist_ok=True)
    lp = link_path()
    if IS_WIN:
        if not app.exists():
            return {"ok": False, "message": "البرنامج مش متسطب كامل. شغّل Setup.bat تاني.", **status()}
        _windows_shortcut(lp, app)
        return {"ok": lp.exists(), "message": "اتربط. في شاشة Export بتاعة Lightroom، انزل لـ Post-Processing ← After Export واختار Studio Background. لو مش ظاهر، اقفل Lightroom وافتحه تاني.",
                **status()}
    if lp.is_symlink() or lp.exists():
        if lp.is_symlink() or lp.is_file():
            lp.unlink()
        else:
            return {"ok": False, "message": f"فيه حاجة اسمها {APP_NAME} في فولدر Export Actions بتاع Lightroom، شيلها الأول.", **status()}
    lp.symlink_to(app)
    return {"ok": True, "message": "اتربط. في شاشة Export بتاعة Lightroom، انزل لـ Post-Processing ← After Export واختار Studio Background. لو مش ظاهر، اقفل Lightroom وافتحه تاني.",
            **status()}
