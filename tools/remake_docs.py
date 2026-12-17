"""Retake the README's pictures after a change to the interface:
docs/screenshot.png (tools/make_screenshot.py), the demo GIF of areas
drawn by hand (tools/make_drawing_gif.py) and the four of the detections
(tools/make_detection_gif.py), one after the other. Each tool draws on a
hidden desktop, so no window shows. About 9 minutes on a laptop; Windows
only, as the three tools are. At the end it says which files changed, to
look at before committing them, and which tools failed.

Usage:
    uv run python tools/remake_docs.py [--only screenshot drawing faces text objects plates]
"""

import argparse
import hashlib
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIF = "tools/make_detection_gif.py"
# Each step: the tool and its arguments, the file it writes, its time limit in seconds
STEPS = {
    "screenshot": (["tools/make_screenshot.py"], "docs/screenshot.png", 300),
    "drawing": (["tools/make_drawing_gif.py"], "docs/drawing_areas.gif", 300),
    "faces": ([GIF, "--detect", "faces"], "docs/face_detection.gif", 600),
    "text": ([GIF, "--detect", "text"], "docs/text_detection.gif", 600),
    "objects": ([GIF, "--detect", "objects:people,vehicles"], "docs/object_detection.gif", 600),
    "plates": ([GIF, "--detect", "plates"], "docs/plate_detection.gif", 600),
}


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", nargs="+", choices=list(STEPS), default=list(STEPS),
                        metavar="STEP", help=f"only these, of {', '.join(STEPS)} (default: all)")
    names = parser.parse_args(argv).only
    changed, failed = [], []
    for n, name in enumerate(names, 1):
        args, out, limit = STEPS[name]
        before = digest(ROOT / out)
        print(f"[{n}/{len(names)}] {name}: {' '.join(args)}, at most {limit // 60} min",
              flush=True)
        start = time.monotonic()
        try:
            result = subprocess.run([sys.executable, *args], cwd=ROOT, timeout=limit,
                                    check=False).returncode
        except subprocess.TimeoutExpired:
            result = "timed out"
        spent = f"{time.monotonic() - start:.0f} s"
        print(f"[{n}/{len(names)}] {name}: "
              f"{'done' if result == 0 else f'failed ({result})'} in {spent}", flush=True)
        if result != 0:
            failed.append(name)
        elif digest(ROOT / out) != before:
            changed.append(out)
    print(f"Changed: {', '.join(changed) or 'nothing'}")
    if failed:
        print(f"Failed: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
