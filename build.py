"""Build a standalone LeCat executable with PyInstaller.

Usage:
    pip install pyinstaller
    python build.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller نصب نیست. ابتدا اجرا کنید: pip install pyinstaller")
        return 1

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name", "LeCat",
        "--icon", str(ROOT / "assets" / "icon.ico"),
        "--add-data", f"{ROOT / 'web'}{';' if sys.platform == 'win32' else ':'}web",
        "--collect-all", "webview",
        "--collect-all", "clr_loader",
        "--collect-all", "pythonnet",
        "--hidden-import", "backend.extractor",
        "--hidden-import", "backend.exporter",
        "--hidden-import", "backend.tinyava",
        "--collect-all", "edge_tts",
        "--collect-all", "vosk",
        str(ROOT / "run.py"),
    ]
    print("Running:", " ".join(args))
    result = subprocess.run(args, cwd=str(ROOT))
    if result.returncode == 0:
        dist = ROOT / "dist" / "LeCat"
        print(f"ساخته شد: {dist}")
        # Keep a copy of the icon beside the executable for convenience.
        try:
            shutil.copy2(ROOT / "assets" / "icon.ico", dist / "LeCat.ico")
        except OSError:
            pass
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
