"""Build the Windows installer with Inno Setup (ISCC.exe).

Usage:
    python build_installer.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from backend.config import APP_VERSION

ROOT = Path(__file__).resolve().parent
CANDIDATES = [
    Path(r"C:\Program Files\Inno Setup 7\ISCC.exe"),
    Path(r"C:\Program Files (x86)\Inno Setup 7\ISCC.exe"),
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
]


def find_iscc() -> str | None:
    for path in CANDIDATES:
        if path.exists():
            return str(path)
    return shutil.which("ISCC.exe") or shutil.which("iscc")


def main() -> int:
    exe = ROOT / "dist" / "LeCat" / "LeCat.exe"
    if not exe.exists():
        print("ابتدا برنامه را بسازید: python build.py")
        return 1
    iscc = find_iscc()
    if not iscc:
        print("Inno Setup نصب نیست. از inno setup.com نصب کنید.")
        return 1
    result = subprocess.run([iscc, str(ROOT / "installer.iss")], cwd=str(ROOT))
    if result.returncode == 0:
        out = ROOT / "dist" / f"LeCat-Setup-{APP_VERSION}.exe"
        print(f"ساخته شد: {out}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
