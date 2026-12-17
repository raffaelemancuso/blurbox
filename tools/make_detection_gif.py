"""Make the README's demo GIFs: blurbox finding what a clip shows with one
of the AI menu's detections, then playing the clip with it covered.

--detect takes bench_detection.py's WHAT[:VALUE] (faces, faces:MODEL, text,
objects, objects:KINDS, plates): the window starts from it, the rest at the
defaults. Each detection has its own clip in docs/ (git-ignored), which
ffmpeg cuts from the film or from Wikimedia Commons with the command shown:

faces (the default) -> docs/face_detection.gif, from docs/tos_clip.mp4:
    ffmpeg -ss 26 -i https://download.blender.org/demo/movies/ToS/tears_of_steel_720p.mov
           -t 20 -map 0:v:0 -c:v libx264 -crf 20 -pix_fmt yuv420p
           -movflags +faststart docs/tos_clip.mp4
    Tears of Steel: (CC) Blender Foundation | mango.blender.org, CC BY 3.0.
text -> docs/text_detection.gif, from docs/board_clip.mp4:
    ffmpeg -ss 2 -i https://upload.wikimedia.org/wikipedia/commons/2/2f/Trenton_Transit_Center_Solari_board_video_July_2026.webm
           -t 8 -map 0:v:0 -vf scale=1280:-2 -c:v libx264 -crf 20 -pix_fmt yuv420p
           -movflags +faststart docs/board_clip.mp4
    "Trenton Transit Center Solari board video July 2026", 4300streetcar, CC BY 4.0.
objects:people,vehicles -> docs/object_detection.gif, from docs/crossing_clip.mp4:
    ffmpeg -ss 10 -i https://upload.wikimedia.org/wikipedia/commons/d/d2/DiagonalCrosswalkYongeDundas.webm
           -t 8 -map 0:v:0 -vf scale=1280:-2 -c:v libx264 -crf 20 -pix_fmt yuv420p
           -movflags +faststart docs/crossing_clip.mp4
    "DiagonalCrosswalkYongeDundas", Raysonho @ Open Grid Scheduler / Grid Engine, CC0.
plates -> docs/plate_detection.gif, from docs/bus_clip.mp4:
    ffmpeg -ss 8 -i https://upload.wikimedia.org/wikipedia/commons/7/75/92A_Kaiserm%C3%BChlen-VIC.webm
           -t 6 -map 0:v:0 -vf crop=854:480:330:470,scale=1280:-2 -c:v libx264 -crf 20
           -pix_fmt yuv420p -movflags +faststart docs/bus_clip.mp4
    "92A Kaisermühlen-VIC", Tokfo, CC0; cropped around the bus, so the plate shows.

The windows are drawn on a hidden desktop and captured with PrintWindow, as
tools/make_screenshot.py does, so nothing shows on screen. It runs on
Windows, with the defaults (an empty settings folder), and downloads the
model the first time, as blurbox does.

Usage:
    uv run python tools/make_detection_gif.py [--detect faces|text|objects:people,vehicles|plates]
"""

import argparse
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

# Each detection's clip in docs/, the second of it shown first, and its GIF
DEMOS = {"faces": ("tos_clip.mp4", 4.0, "face_detection.gif"),  # both faces in view
         "text": ("board_clip.mp4", 0.0, "text_detection.gif"),
         "objects": ("crossing_clip.mp4", 0.0, "object_detection.gif"),
         "plates": ("bus_clip.mp4", 0.0, "plate_detection.gif")}
WIDTH = 860  # px of the GIF


def detection(text: str) -> tuple[str, dict]:
    """--detect's WHAT[:VALUE]: what to look for, and the settings that make
    its window start from VALUE."""
    what, _, value = text.partition(":")
    if what == "faces" and value in ("", *bb.FACES):
        return what, {"face_model": bb.FACES[value]} if value else {}
    if what == "objects":
        return what, {"object_kinds": list(bb._object_kinds(value))} if value else {}
    if what in ("text", "plates") and not value:
        return what, {}
    raise argparse.ArgumentTypeError(
        f"give faces, faces:MODEL ({', '.join(bb.FACES)}), text, objects, objects:KINDS or "
        "plates")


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


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--detect", type=detection, default="faces",
                   help="WHAT[:VALUE] as bench_detection.py takes it (default: faces)")
    what, choices = p.parse_args(argv).detect
    clip, start, gif = DEMOS[what]
    clip, out = ROOT / "docs" / clip, ROOT / "docs" / gif
    if not clip.is_file():
        sys.exit(f"{clip} is missing: see the top of {Path(__file__).name} to make it.")
    config = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["APPDATA"] = config.name  # the defaults, not the user's settings
    bb.save_settings({**bb.load_settings(), **choices})
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # as blurbox.main does
    use_hidden_desktop()
    root = tk.Tk()
    app = bb.App(root, str(clip))
    app.dark.set(False)
    app.seek(start)
    app.status.set("")
    pump(root, 2)
    frames = []  # (image, seconds shown)
    frames.append((capture(root), 1.2))
    win = bb.FaceWindow(app, what)
    pump(root, 1)
    frames.append((with_dialog(capture(root), capture(win), bb.DETECTION_TITLES[what]), 2.0))

    win._find()  # as the window starts: blur, box size 1.2
    print(f"looking for {what}…", flush=True)
    end = time.time() + 300
    shots = []
    while app.scan_cancel is not None and time.time() < end:
        pump(root, 0.5)
        shots.append(capture(root))
    if app.scan_cancel is not None:
        sys.exit(f"{bb.DETECTION_TITLES[what]} did not end in 5 minutes.")
    step = max(1, len(shots) // 8)  # the scan shown in about 8 images
    frames += [(img, 0.25) for img in shots[::step]]
    pump(root, 1)
    frames.append((capture(root), 1.5))
    play(root, app, start, frames)
    write_gif(frames, out)


def play(root: tk.Tk, app, start: float, frames: list, seconds: float = 6):
    """Add to `frames` the clip played from `start` for `seconds`, then close blurbox."""
    print("playing…", flush=True)
    # Only the effect, as the render will look: no selection, numbers or outlines
    app.select_area(None)
    app.numbers.set(False)
    app.outlines.set(False)
    app.seek(start)
    pump(root, 1)
    app.toggle_play()
    t0 = time.time()
    while time.time() - t0 < seconds:
        shot_at = time.time()
        frames.append((capture(root), 0.1))
        pump(root, max(0.0, 0.1 - (time.time() - shot_at)))
    app.pause()
    app.saved = app._snapshot()  # nothing to save on close
    app.close()


def write_gif(frames: list[tuple[Image.Image, float]], out: Path):
    """Write `frames`, (image, seconds shown), as a looping GIF WIDTH px wide."""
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
                        "-loop", "0", str(out)], cwd=tmp, check=True)
    print(f"{out}: {len(frames)} images, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
