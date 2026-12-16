"""Take docs/screenshot.png: blurbox on a frame of Big Buck Bunny with three
areas, one per effect, the blurred one selected.

Needs docs/bbb_clip.mp4 (git-ignored): 30 s of the film from 1:45, so the
frame at 0:15 shows the three rodents. To make it, download and unzip
https://download.blender.org/peach/bigbuckbunny_movies/big_buck_bunny_720p_h264.mov.zip
and run
    ffmpeg -ss 105 -t 30 -i big_buck_bunny_720p_h264.mov -map 0:v:0 -map 0:a:0
           -c:v libx264 -crf 20 -preset slow -pix_fmt yuv420p -c:a aac -b:a 128k
           -movflags +faststart docs/bbb_clip.mp4

The windows are drawn on a hidden desktop and captured with PrintWindow, so
nothing shows on screen while it runs. It runs on Windows, at 100 % display
scaling for a 1280x860 image, in the light theme. The settings come from an
empty folder, not yours: the images show the defaults, never your API key.

Usage:
    uv run python tools/make_screenshot.py [--dialogs DIR]

--dialogs DIR also saves AI > LLM settings, AI > LLM search, Area > Merge
nearby areas and File > Export, opened over the same three areas, as
llm_settings.png, llm_search.png, merge_nearby.png and export.png in DIR.
"""

import argparse
import ctypes
import os
import sys
import tempfile
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import blurbox as bb  # noqa: E402

CLIP = ROOT / "docs" / "bbb_clip.mp4"
# (mode, strength, rectangle x, y, w, h, ranges in seconds); none = always
AREAS = [
    ("pixelate", 22, (220, 270, 290, 200), [(10, 20)]),  # the squirrel's face
    ("blur", 25, (470, 55, 245, 205), [(3, 8), (12, 22)]),  # Frank's head
    ("black", 20, (745, 328, 170, 52), []),  # the chinchilla's eyes
]
SELECTED = 1  # the blurred one: its ranges show in red on the timeline
DIALOGS = [("llm_settings.png", lambda app: bb.AiSettingsWindow(app)),
           ("llm_search.png", lambda app: bb.AiWindow(app)),
           ("merge_nearby.png", lambda app: bb.MergeWindow(app)),
           ("export.png", lambda app: app.render())]

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32


def use_hidden_desktop():
    """Make this thread's windows on a desktop of their own, never shown."""
    user32.CreateDesktopW.restype = wintypes.HANDLE
    desk = user32.CreateDesktopW("blurbox_screenshot", None, None, 0, 0x10000000, None)
    if not desk or not user32.SetThreadDesktop(wintypes.HANDLE(desk)):
        sys.exit(f"No hidden desktop (Windows error {ctypes.GetLastError()}).")


def capture(win: tk.Misc) -> Image.Image:
    """The inside of `win` (no title bar, no menu), as PrintWindow draws it."""
    hwnd = int(win.wm_frame(), 16)
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    w, h = r.right, r.bottom
    hdc = user32.GetDC(hwnd)
    mem, bmp = gdi32.CreateCompatibleDC(hdc), gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, 3)  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
    buf = ctypes.create_string_buffer(w * h * 4)
    bmi = (ctypes.c_uint32 * 10)(40, w, -h, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, bmi, 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)


def pump(root: tk.Tk, seconds: float):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def save(image: Image.Image, path: Path):
    image.save(path, optimize=True)
    print(f"{path}: {image.width}x{image.height}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dialogs", type=Path, metavar="DIR",
                        help="also save the LLM settings, LLM search, Merge nearby areas "
                             "and Export windows as images in DIR")
    args = parser.parse_args()
    if not CLIP.is_file():
        sys.exit(f"{CLIP} is missing: see the top of {Path(__file__).name} to make it.")
    config = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["APPDATA"] = config.name  # the defaults, not the user's settings
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # as blurbox.main does
    use_hidden_desktop()
    root = tk.Tk()
    app = bb.App(root, str(CLIP))
    app.dark.set(False)
    for mode, strength, rect, ranges in AREAS:
        app.new_area()
        app.set_rect(*rect)
        app.mode.set(mode)
        app.strength.set(str(strength))
        for s, e in ranges:
            app.start_text.set(str(s))
            app.end_text.set(str(e))
            app.add_range()
    app.select_area(SELECTED)
    app.seek(15)
    app.status.set("")
    pump(root, 2)
    save(capture(root), ROOT / "docs" / "screenshot.png")
    if args.dialogs:
        args.dialogs.mkdir(parents=True, exist_ok=True)
        for name, make in DIALOGS:
            win = make(app)
            pump(root, 1)
            save(capture(win), args.dialogs / name)
            win.destroy()
    app.saved = app._snapshot()  # nothing to save on close
    app.close()


if __name__ == "__main__":
    main()
