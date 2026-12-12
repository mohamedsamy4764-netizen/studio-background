"""Called by Studio Background.app: start the dashboard if needed, then hand it the photos."""
import json
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def port() -> int:
    try:
        return int((DATA / "port.txt").read_text())
    except Exception:
        return 8765


def ping(p: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/ping", timeout=1) as r:
            return b"studio-background" in r.read()
    except Exception:
        return False


def main():
    inplace = "--inplace" in sys.argv[1:]
    files = [a for a in sys.argv[1:] if a and a != "--inplace"]
    try:
        DATA.mkdir(exist_ok=True)
        with open(DATA / "server.log", "a", encoding="utf-8") as f:
            f.write(f"[handoff] {time.strftime('%Y-%m-%d %H:%M:%S')} got {len(files)} files{' (edit in)' if inplace else ''}\n")
    except Exception:
        pass
    p = port()
    if not ping(p):
        DATA.mkdir(exist_ok=True)
        log = open(DATA / "server.log", "ab")
        py = Path(sys.executable)
        kw = {}
        if sys.platform.startswith("win"):
            if (py.parent / "pythonw.exe").exists():
                py = py.parent / "pythonw.exe"   # no console window
            kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # detached, own group, no window
        else:
            kw["start_new_session"] = True
        subprocess.Popen([str(py), str(ROOT / "app" / "server.py"), "--no-browser"],
                         stdout=log, stderr=log, cwd=str(ROOT), **kw)
        for _ in range(80):
            time.sleep(0.25)
            p = port()
            if ping(p):
                break
        else:
            return
    if files:
        req = urllib.request.Request(f"http://127.0.0.1:{p}/api/inbox",
                                     data=json.dumps({"files": files, "inplace": inplace}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=30).read()
        except Exception:
            webbrowser.open(f"http://127.0.0.1:{p}/")
    else:
        webbrowser.open(f"http://127.0.0.1:{p}/")


if __name__ == "__main__":
    main()
