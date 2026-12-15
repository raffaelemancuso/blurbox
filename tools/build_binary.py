"""Build blurbox as a single executable file for this system with PyInstaller:
dist/blurbox-<version>-<windows|linux>-<machine>[.exe]. The release workflow
runs it on Windows and on Linux; locally:

    uv run --with pyinstaller python tools/build_binary.py [--console]

--console builds dist/blurbox-cli-..., with a console for the command line
(blurbox-cli find ..., blurbox-cli render ...): on Windows the default
executable has none, so it prints nothing. On Linux one executable does both.

The executable still needs ffmpeg and ffprobe on PATH, like the Python package.
"""

import platform
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
system = "windows" if sys.platform == "win32" else sys.platform
machine = {"amd64": "x64", "x86_64": "x64"}.get(platform.machine().lower(), platform.machine().lower())
console = sys.argv[1:] == ["--console"]
name = f"blurbox{'-cli' * console}-{version}-{system}-{machine}"
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                "--console" if console else "--windowed",
                "--name", name, "--icon", str(ROOT / "docs" / "logo.ico"),
                # Pillow imports it only at run time, to hand its images to Tk
                "--hidden-import", "PIL._tkinter_finder",
                "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"),
                "--specpath", str(ROOT / "build"), str(ROOT / "blurbox.py")], check=True)
out = ROOT / "dist" / (name + (".exe" if sys.platform == "win32" else ""))
print(f"{out}  {out.stat().st_size / 1e6:.0f} MB")
