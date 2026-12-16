"""Build blurbox for this system with PyInstaller, as a program folder,
zipped: dist/blurbox-<version>-<windows|linux>-<machine>.zip, with
everything it needs inside, ffmpeg and ffprobe included, so nothing else has
to be installed: the latest release of BtbN's GPL builds
(https://github.com/BtbN/FFmpeg-Builds), in their "shared" form, whose
libraries both programs use, checked against the release's checksums, with
their licence (_internal/ffmpeg/LICENSE.txt). The face models of
AI > Face detection are not inside: blurbox downloads them when first used.
On Windows the folder also holds onnxruntime-directml (about 25 MB, from the
dev group of pyproject.toml), so Face detection can run on any graphics
card; on Linux, CUDA's libraries would add about 860 MB, so the graphics
card is left to blurbox[gpu], installed with uv or pipx.

A folder rather than a single file, which would unpack all of it (about
300 MB) at every start. On Windows the folder holds blurbox.exe, without a
console, for the window, and blurbox-cli.exe, with one, for the command line
(blurbox-cli find ..., blurbox-cli render ...); on Linux, blurbox does both.

The release workflow runs it on Windows only (Linux users install the
package with uv or pipx); locally, on Windows or Linux:

    uv run --with pyinstaller python tools/build_binary.py

Downloads are kept in build/downloads (git-ignored) and used again; a newer
ffmpeg release replaces the one kept. GH_TOKEN, if set, is sent to the
GitHub API, which otherwise allows 60 requests an hour.
"""

import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS = ROOT / "build" / "downloads"


def fetch(url: str, dest: Path, sha256: str):
    """`url` saved as `dest`, checked against its SHA-256: downloaded, with
    the progress printed, unless the file kept there is already that one."""
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha256:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=120) as r, open(part, "wb") as f:
        total, done, shown = int(r.headers.get("Content-Length") or 0), 0, -1
        print(f"downloading {url}", flush=True)
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total and done * 10 // total > shown:
                shown = done * 10 // total
                print(f"  {done / 1e6:.0f} of {total / 1e6:.0f} MB", flush=True)
    if hashlib.sha256(part.read_bytes()).hexdigest() != sha256:
        part.unlink()
        sys.exit(f"{dest.name}: not the file expected (SHA-256 differs); run again")
    part.replace(dest)


def latest_ffmpeg() -> Path:
    """The folder of the latest ffmpeg release build for this system, from
    BtbN's "latest" release: downloaded, checked and unpacked once. BtbN
    builds it again every day under the same name, so the folder is named
    after the archive's SHA-256, and those of older builds are removed."""
    target = {"win32": "win64", "linux": "linux64"}.get(sys.platform)
    if target is None or platform.machine().lower() not in ("amd64", "x86_64"):
        sys.exit("ffmpeg builds are fetched for 64-bit Windows and Linux on x64 only")
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    api = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/tags/latest"
    with urllib.request.urlopen(urllib.request.Request(api, headers=headers), timeout=60) as r:
        assets = {a["name"]: a["browser_download_url"] for a in json.load(r)["assets"]}
    # e.g. ffmpeg-n9.1-latest-win64-gpl-shared-9.1.zip: the highest release
    pattern = re.compile(rf"ffmpeg-n(\d+)\.(\d+)-latest-{target}-gpl-shared-[\d.]+\.(zip|tar\.xz)")
    found = [(tuple(map(int, m.groups()[:2])), n) for n in assets if (m := pattern.fullmatch(n))]
    if not found:
        sys.exit(f"no {target} GPL shared release build among BtbN's latest assets")
    name = max(found)[1]
    with urllib.request.urlopen(assets["checksums.sha256"], timeout=60) as r:
        sums = dict(reversed(line.split()) for line in r.read().decode().splitlines() if line)
    archive, folder = DOWNLOADS / name, DOWNLOADS / f"ffmpeg_{target}_{sums[name][:12]}"
    for old in [*DOWNLOADS.glob(f"ffmpeg-n*-{target}-*"), *DOWNLOADS.glob(f"ffmpeg_{target}_*")]:
        if old not in (archive, folder):
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    fetch(assets[name], archive, sums[name])
    if not folder.exists():
        print(f"unpacking {name}", flush=True)
        unpacked = DOWNLOADS / "unpacking"
        shutil.rmtree(unpacked, ignore_errors=True)
        if name.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(unpacked)
        else:
            with tarfile.open(archive) as t:
                t.extractall(unpacked, filter="tar")
        next(unpacked.iterdir()).rename(folder)  # the archive's one top folder
        unpacked.rmdir()
    return folder


def ffmpeg_files(folder: Path) -> list[tuple[Path, str]]:
    """(file, folder inside the program) of what ffmpeg and ffprobe need:
    bin/ (but ffplay, which blurbox does not use), on Linux the libraries
    of lib/ under the names the programs ask for, and the licence."""
    files = [(f, "ffmpeg/bin") for f in (folder / "bin").iterdir()
             if f.is_file() and not f.name.startswith("ffplay")]
    if sys.platform != "win32":
        files += [(f, "ffmpeg/lib") for f in (folder / "lib").iterdir()
                  if re.fullmatch(r".+\.so\.\d+", f.name)]
    return files + [(folder / "LICENSE.txt", "ffmpeg")]


# The PyInstaller spec: one analysis of blurbox.py, its programs, one folder
SPEC = """\
from pathlib import PurePath

a = Analysis([{script!r}], datas={datas!r},
             # Pillow imports it only at run time, to hand its images to Tk
             hiddenimports=["PIL._tkinter_finder"])


def own_folder(dest):
    # ffmpeg's, or a package's .libs, which the package adds to the DLL path
    top = PurePath(dest).parts[:-1]
    return bool(top) and (top[0] == "ffmpeg" or top[0].endswith(".libs"))


# PyInstaller also copies each library of such a folder to the top, as a
# dependency of the others there: about 280 MB more, never used
inner = set(PurePath(d).name.lower() for d, *_ in a.binaries + a.datas if own_folder(d))
a.binaries = [b for b in a.binaries
              if len(PurePath(b[0]).parts) > 1 or PurePath(b[0]).name.lower() not in inner]
pyz = PYZ(a.pure)
programs = [EXE(pyz, a.scripts, exclude_binaries=True, name=n, console=c, icon={icon!r})
            for n, c in {programs!r}]
COLLECT(*programs, a.binaries, a.datas, name={name!r})
"""


def main():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    system = "windows" if sys.platform == "win32" else sys.platform
    machine = {"amd64": "x64", "x86_64": "x64"}.get(platform.machine().lower(),
                                                    platform.machine().lower())
    name = f"blurbox-{version}-{system}-{machine}"
    # A Windows program either has a console or has none
    programs = ([("blurbox", False), ("blurbox-cli", True)] if sys.platform == "win32"
                else [("blurbox", True)])
    # As data, not binaries: PyInstaller would otherwise also copy every
    # library ffmpeg uses to the top folder, a second time
    datas = [(str(src), dest) for src, dest in ffmpeg_files(latest_ffmpeg())]
    if sys.platform == "win32" and importlib.util.find_spec("onnxruntime") is None:
        sys.exit("onnxruntime-directml is missing (uv sync): without it, the Windows "
                 "program would find faces on the CPU only")
    spec = ROOT / "build" / "blurbox.spec"
    spec.parent.mkdir(exist_ok=True)
    spec.write_text(SPEC.format(script=str(ROOT / "blurbox.py"), datas=datas, programs=programs,
                                icon=str(ROOT / "docs" / "logo.ico"), name=name), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"),
                    str(spec)], check=True)
    print(f"zipping dist/{name}", flush=True)
    out = Path(shutil.make_archive(str(ROOT / "dist" / name), "zip", ROOT / "dist", name))
    print(f"{out}  {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
