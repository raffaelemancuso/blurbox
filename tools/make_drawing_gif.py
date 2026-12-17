"""Make docs/drawing_areas.gif, the README's demo of areas drawn by hand:
the pointer drags three areas on a departure board (a black box on a phone
number, the face on a poster pixelated, the train numbers blurred), picking
each one's effect first, then the clip plays with them.

Needs docs/board_clip.mp4 (git-ignored), the clip of Text detection's GIF:
see the top of make_detection_gif.py to make it. The camera does not move,
so areas that stay in place cover the same things throughout.

The windows are drawn on a hidden desktop and captured with PrintWindow, as
tools/make_screenshot.py does, so nothing shows on screen; PrintWindow
leaves out the mouse pointer, so it is drawn on the images. It runs on
Windows, with the defaults (an empty settings folder).

Usage:
    uv run python tools/make_drawing_gif.py
"""

import ctypes
import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_detection_gif import play, write_gif  # noqa: E402
from make_screenshot import ROOT, bb, capture, pump, use_hidden_desktop  # noqa: E402

CLIP = ROOT / "docs" / "board_clip.mp4"
OUT = ROOT / "docs" / "drawing_areas.gif"
# Each area: its effect, and the corners of the drag in video pixels (1280x720)
AREAS = [("black", (980, 168), (1258, 356)),  # the phone number on the sticker
         ("pixelate", (1092, 0), (1222, 96)),  # the face on the poster
         ("blur", (416, 318), (498, 446))]  # the train numbers
# The mouse pointer, drawn on the images: an arrow with its tip at (0, 0)
ARROW = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]


def widget(parent: tk.Misc, kind: str, text: str) -> tk.Misc:
    """The first widget of class `kind` labelled `text` inside `parent`."""
    for w in parent.winfo_children():
        if w.winfo_class() == kind and str(w.cget("text")) == text:
            return w
        if found := widget(w, kind, text):
            return found
    return None


def at(root: tk.Tk, w: tk.Misc, x: float, y: float) -> tuple[int, int]:
    """The point (x, y) of widget `w` in the window's image."""
    return round(w.winfo_rootx() - root.winfo_rootx() + x), round(w.winfo_rooty() - root.winfo_rooty() + y)


def middle(root: tk.Tk, w: tk.Misc) -> tuple[int, int]:
    return at(root, w, w.winfo_width() / 2, w.winfo_height() / 2)


def shot(root: tk.Tk, pointer: tuple[int, int]) -> Image.Image:
    """The window, with the mouse pointer at `pointer`."""
    img = capture(root)
    x, y = pointer
    ImageDraw.Draw(img).polygon([(x + dx, y + dy) for dx, dy in ARROW], fill="white",
                                outline="black")
    return img


def main():
    if not CLIP.is_file():
        sys.exit(f"{CLIP} is missing: see the top of make_detection_gif.py to make it.")
    config = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["APPDATA"] = config.name  # the defaults, not the user's settings
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # as blurbox.main does
    use_hidden_desktop()
    root = tk.Tk()
    app = bb.App(root, str(CLIP))
    app.dark.set(False)
    app.seek(0)
    app.status.set("")
    pump(root, 2)
    canvas = app.canvas
    pointer = middle(root, canvas)
    frames = [(shot(root, pointer), 1.2)]  # (image, seconds shown)

    def move(to: tuple[int, int], steps: int = 6, each=None):
        """Glide the pointer to `to`, an image point, calling `each` with it at every step."""
        nonlocal pointer
        (x0, y0), (x1, y1) = pointer, to
        for k in range(1, steps + 1):
            pointer = round(x0 + (x1 - x0) * k / steps), round(y0 + (y1 - y0) * k / steps)
            if each:
                each(pointer)
            pump(root, 0.1)
            frames.append((shot(root, pointer), 0.1))

    def click(w: tk.Misc):
        move(middle(root, w))
        w.invoke()
        pump(root, 0.3)
        frames.append((shot(root, pointer), 0.6))

    def on_canvas(p: tuple[int, int]) -> tuple[int, int]:
        """An image point as canvas coordinates."""
        return p[0] - (canvas.winfo_rootx() - root.winfo_rootx()), p[1] - (canvas.winfo_rooty() - root.winfo_rooty())

    for n, (mode, start, end) in enumerate(AREAS):
        print(f"drawing area {n + 1} ({mode})…", flush=True)
        if n:
            click(widget(root, "TButton", "New area"))
        click(widget(root, "TRadiobutton", bb.MODES[mode]))
        corner = [at(root, canvas, app.offx + x * app.scale, app.offy + y * app.scale)
                  for x, y in (start, end)]
        move(corner[0])
        canvas.event_generate("<ButtonPress-1>", x=on_canvas(pointer)[0], y=on_canvas(pointer)[1])
        move(corner[1], steps=8, each=lambda p: canvas.event_generate(
            "<B1-Motion>", x=on_canvas(p)[0], y=on_canvas(p)[1]))
        canvas.event_generate("<ButtonRelease-1>", x=on_canvas(pointer)[0], y=on_canvas(pointer)[1])
        pump(root, 0.3)
        frames.append((shot(root, pointer), 1.0))
        a = app.areas[app.cur]
        assert a.mode == mode and a.w > 0 and a.h > 0, f"area {n + 1}: {a.mode} {a.w}x{a.h}"
    assert len(app.areas) == len(AREAS), f"{len(app.areas)} areas, not {len(AREAS)}"
    frames.append((shot(root, pointer), 1.0))
    app.status.set("")  # not "Drag on the frame…" while it plays
    play(root, app, 0.0, frames)
    write_gif(frames, OUT)


if __name__ == "__main__":
    main()
