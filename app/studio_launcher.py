"""Entry points that become real programs when the app is installed:
on Windows, pip/uv turns them into studio-background.exe and studio-background-edit-in.exe
(inside the Python environment's Scripts folder). Lightroom on Windows needs an .exe to
open after export and for «Edit In», so these are what it opens."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    import handoff
    handoff.main()


def main_inplace():
    import handoff
    sys.argv = [sys.argv[0], "--inplace", *sys.argv[1:]]
    handoff.main()


if __name__ == "__main__":
    main()
