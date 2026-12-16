"""Build the Windows distribution with PyInstaller.

Usage (from the project root)::

    .venv\\Scripts\\python -m pip install -r requirements-build.txt
    .venv\\Scripts\\python tools\\build_windows.py

Output: ``dist/DroidWerk/DroidWerk.exe`` (one-folder build),
``dist/DroidWerk-<version>-win64.zip`` and ``dist/DroidWerk-<version>-win64.zip.sha256``
(the in-app updater refuses packages without a matching checksum file).
The packaged app stores its data in ``%LOCALAPPDATA%\\DroidWerk``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402


def main() -> int:
    """Run PyInstaller and zip the result."""
    sep = ";" if sys.platform == "win32" else ":"
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "DroidWerk",
        "--icon",
        str(ROOT / "assets" / "branding" / "droidwerk.ico"),
        "--add-data",
        f"{ROOT / 'assets'}{sep}assets",
        "--add-data",
        f"{ROOT / 'plugins'}{sep}plugins",
        "--collect-submodules",
        "plugins",
        "--collect-submodules",
        "app",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "mypy",
        "--exclude-module",
        "tkinter",
        str(ROOT / "main.py"),
    ]
    print("Running:", " ".join(args[2:5]), "…")
    result = subprocess.run(args, cwd=ROOT, check=False)
    if result.returncode != 0:
        return result.returncode
    dist = ROOT / "dist" / "DroidWerk"
    if not (dist / "DroidWerk.exe").is_file() and sys.platform == "win32":
        print("Build finished but DroidWerk.exe is missing", file=sys.stderr)
        return 1
    archive = shutil.make_archive(
        str(ROOT / "dist" / f"DroidWerk-{__version__}-win64"),
        "zip",
        root_dir=ROOT / "dist",
        base_dir="DroidWerk",
    )
    zip_path = Path(archive)
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    checksum = zip_path.with_name(zip_path.name + ".sha256")
    checksum.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    print(f"Built {dist / 'DroidWerk.exe'}")
    print(f"Archive {archive}")
    print(f"SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
