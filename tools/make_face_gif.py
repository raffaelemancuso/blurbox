"""Make docs/face_detection.gif: blurbox finding the faces of a clip of Tears
of Steel with AI > Face detection, then playing it with the faces blurred.

Needs docs/tos_clip.mp4 (git-ignored): 20 s of the film from 0:26, the two
actors on the bridge. ffmpeg downloads only that part of the film with
    ffmpeg -ss 26 -i https://download.blender.org/demo/movies/ToS/tears_of_steel_720p.mov
           -t 20 -map 0:v:0 -c:v libx264 -crf 20 -pix_fmt yuv420p
           -movflags +faststart docs/tos_clip.mp4
Tears of Steel: (CC) Blender Foundation | mango.blender.org, CC BY 3.0.

The windows are drawn on a hidden desktop and captured with PrintWindow, as
tools/make_screenshot.py does, so nothing shows on screen. It runs on
Windows, with the defaults (an empty settings folder), and downloads YuNet
the first time, as blurbox does.

Usage:
    uv run python tools/make_face_gif.py
"""

import ctypes
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_screenshot import ROOT, bb, capture, pump, use_hidden_desktop  # noqa: E402

CLIP = ROOT / "docs" / "tos_clip.mp4"
OUT = ROOT / "docs" / "face_detection.gif"
START = 4.0  # s into the clip: both faces in view
WIDTH = 860  # px of the GIF


def with_dialog(app_img: Image.Image, dialog: Image.Image, title: str) -> Image.Image:
    """The app's image with the dialog drawn over its middle, as it opens there."""
    bar = 26
    framed = Image.new("RGB", (dialog.width + 2, dialog.height + bar + 2), "#7a7a7a")
    ImageDraw.Draw(framed).rectangle((1, 1, dialog.width, bar), fill="#f0f0f0")
    ImageDraw.Draw(framed).text((10, 7), title, fill="black")
    framed.paste(dialog, (1, bar + 1))
    out = app_img.copy()
    out.paste(framed, ((out.width - framed.width) // 2, (out.height - framed.height) // 3))
    return out


def main():
    if not CLIP.is_file():
        sys.exit(f"{CLIP} is missing: see the top of {Path(__file__).name} to make it.")
    config = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["APPDATA"] = config.name  # the defaults, not the user's settings
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # as blurbox.main does
    use_hidden_desktop()
    root = tk.Tk()
    app = bb.App(root, str(CLIP))
    app.dark.set(False)
    app.seek(START)
    app.status.set("")
    pump(root, 2)
    frames = []  # (image, seconds shown)
    frames.append((capture(root), 1.2))
    win = bb.FaceWindow(app)
    pump(root, 1)
    frames.append((with_dialog(capture(root), capture(win), "Face detection"), 2.0))

    win._find()  # YuNet, blur, box size 1.2
    print("finding faces…", flush=True)
    end = time.time() + 300
    shots = []
    while app.scan_cancel is not None and time.time() < end:
        pump(root, 0.5)
        shots.append(capture(root))
    if app.scan_cancel is not None:
        sys.exit("Face detection did not end in 5 minutes.")
    step = max(1, len(shots) // 8)  # the scan shown in about 8 images
    frames += [(img, 0.25) for img in shots[::step]]
    pump(root, 1)
    frames.append((capture(root), 1.5))

    print("playing…", flush=True)
    # Only the effect, as the render will look: no selection, numbers or outlines
    app.select_area(None)
    app.numbers.set(False)
    app.outlines.set(False)
    app.seek(START)
    pump(root, 1)
    app.toggle_play()
    t0 = time.time()
    while time.time() - t0 < 6:
        shot_at = time.time()
        frames.append((capture(root), 0.1))
        pump(root, max(0.0, 0.1 - (time.time() - shot_at)))
    app.pause()
    app.saved = app._snapshot()  # nothing to save on close
    app.close()

    with tempfile.TemporaryDirectory() as tmp:
        lines = []
        for i, (img, seconds) in enumerate(frames):
            img.save(Path(tmp, f"f{i:04d}.png"))
            lines += [f"file 'f{i:04d}.png'", f"duration {seconds}"]
        lines.append(f"file 'f{len(frames) - 1:04d}.png'")  # the concat demuxer's last frame
        Path(tmp, "list.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([bb.FFMPEG, "-v", "error", "-y", "-f", "concat", "-i", "list.txt",
                        "-vf", f"fps=10,scale={WIDTH}:-1:flags=lanczos,split[a][b];"
                               "[a]palettegen=stats_mode=diff[p];"
                               "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                        "-loop", "0", str(OUT)], cwd=tmp, check=True)
    print(f"{OUT}: {len(frames)} images, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
