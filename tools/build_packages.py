"""Pack the Linux program folder that tools/build_binary.py made as a .deb
(Debian, Ubuntu) and a .rpm (Fedora): dist/blurbox-<version>-linux-x64.deb
and .rpm. They put the folder in /opt/blurbox, the `blurbox` command on PATH,
blurbox in the applications menu, and open .blurbox projects with it.

The program brings its own libraries, so the packages ask the system only for
those it may leave out: the C library, of Ubuntu 22.04 or later, where the
release workflow builds it; libXcursor, for drag and drop, with its libX11 and
libxcb (PyInstaller never copies libxcb, and the others only if the system it
runs on has them); and fontconfig, with a font for Tk to draw.

Both are made by nFPM (https://nfpm.goreleaser.com), downloaded and checked
against its SHA-256. tools/check_package.sh then installs and tries each of
them on a clean system. On Linux, after build_binary.py:

    uv run python tools/build_packages.py
"""

import json
import subprocess
import sys
import tarfile
import tomllib

from build_binary import DOWNLOADS, ROOT, fetch

NFPM = "2.49.2"
NFPM_SHA256 = "494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15"


def nfpm() -> str:
    """The nFPM program, downloaded once."""
    archive = DOWNLOADS / f"nfpm_{NFPM}_Linux_x86_64.tar.gz"
    fetch(f"https://github.com/goreleaser/nfpm/releases/download/v{NFPM}/{archive.name}",
          archive, NFPM_SHA256)
    with tarfile.open(archive) as t:
        t.extract("nfpm", DOWNLOADS, filter="data")
    return str(DOWNLOADS / "nfpm")


def config(project: dict, folder: str) -> dict:
    """nFPM's settings, to pack the program in `folder`."""
    share, linux = "/usr/share", str(ROOT / "tools" / "linux")
    files = {
        f"{linux}/blurbox.desktop": f"{share}/applications/blurbox.desktop",
        f"{linux}/blurbox.xml": f"{share}/mime/packages/blurbox.xml",
        str(ROOT / "docs" / "logo.svg"): f"{share}/icons/hicolor/scalable/apps/blurbox.svg",
        str(ROOT / "docs" / "logo.png"): f"{share}/icons/hicolor/256x256/apps/blurbox.png",
        str(ROOT / "LICENSE"): f"{share}/doc/blurbox/copyright",
    }
    return {
        "name": project["name"], "version": project["version"], "release": "1",
        "arch": "amd64", "platform": "linux", "section": "video",
        "maintainer": "Raffaele Mancuso <54762742+raffaelemancuso@users.noreply.github.com>",
        "description": project["description"], "homepage": project["urls"]["Homepage"],
        "license": "MIT AND GPL-3.0-or-later",  # blurbox's, and that of the ffmpeg inside
        "contents": [
            {"src": folder, "dst": "/opt/blurbox", "type": "tree"},
            {"src": "/opt/blurbox/blurbox", "dst": "/usr/bin/blurbox", "type": "symlink"},
            *({"src": src, "dst": dst, "file_info": {"mode": 0o644}} for src, dst in files.items()),
        ],
        "overrides": {
            "deb": {"depends": ["libc6 (>= 2.35)", "libxcursor1", "fontconfig"]},
            "rpm": {"depends": ["glibc >= 2.35", "libXcursor", "fontconfig"]},
        },
        "deb": {"compression": "zstd"}, "rpm": {"compression": "zstd"},
    }


def main():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    name = f"blurbox-{project['version']}-linux-x64"
    folder = ROOT / "dist" / name
    if sys.platform != "linux" or not (folder / "blurbox").exists():
        sys.exit(f"on Linux, run tools/build_binary.py first: no program in dist/{name}")
    settings = ROOT / "build" / "nfpm.yaml"  # JSON is YAML too
    settings.write_text(json.dumps(config(project, str(folder)), indent=1), encoding="utf-8", newline="\n")
    for kind in ("deb", "rpm"):
        out = folder.with_name(f"{name}.{kind}")
        print(f"packing {out.name}", flush=True)
        subprocess.run([nfpm(), "package", "--config", str(settings), "--packager", kind,
                        "--target", str(out)], check=True)
        print(f"{out}  {out.stat().st_size / 1e6:.0f} MB", flush=True)


if __name__ == "__main__":
    main()
