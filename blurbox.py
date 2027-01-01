#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["av>=19", "darkdetect>=0.8", "numpy>=2", "opencv-python-headless>=5.1",
#                 "pillow>=10", "tkinterdnd2>=0.7", "ttkbootstrap>=2.2.3"]
# ///
"""Cover fixed areas of a video with a black box, a blur or pixelation, each
all the time or only during chosen time ranges. GUI wrapper around
ffmpeg; works on Windows, Linux and Macs (needs ffmpeg and ffprobe on PATH, and
Tk: on Arch `pacman -S tk`, on Debian/Ubuntu `apt install python3-tk`).

Usage:
    uv run --script blurbox.py [video | project.blurbox]

Areas: drag on the frame to draw the selected area, drag inside any area to
select and move it, drag an edge or corner of the selected area to resize
it; "New area" adds another. Each area has its own effect and time ranges
(none = always).

Zoom: the mouse wheel zooms in and out around the pointer, + and - around
the centre; 0 fits the frame to the window, 1 shows it at actual size.
Drag with the right or middle button to move around the zoomed frame.

Seeking: the timeline (click or drag), the step buttons (hold to repeat) or
the keyboard: Left/Right 1 s, Shift+Left/Right one frame.

Ranges: I and O put the current time in Start and End, Enter adds the range;
double-click a range (in the list or on the timeline) to edit it. The
timeline shows the selected area's ranges in red and the other areas' in
grey; while a range is edited, drag its edges on the timeline to change
them (the video follows the edge) or its middle to move it. Update range
(Enter) applies the edit, Cancel (Esc) discards it.

"Show effect" (E) draws every area's effect on the frame as it will be
rendered, so only the areas active at that time are covered.

"LLM search" (AI -> LLM search) asks a vision model what to cover: faces,
number plates, personal data, or anything described in a prompt, in the
current frame or in one frame every N s. Each object found becomes an
ordinary area, active while the object is seen. Any OpenAI-compatible API
works: Ollama or LM Studio on this PC, or a cloud provider.

"Face detection" (AI -> Face detection) finds every face with a face
detector on this PC (YuNet-n, YuNet or YOLOv9t-face), at every frame, and adds an
area that moves with each face.

The render keeps the source's codec family (H.264, HEVC, VP9, AV1), bit
depth and colour metadata (HDR included), all audio tracks, subtitles and
chapters, converting whatever the chosen container cannot hold.

A project (.blurbox, JSON inside) saves the video path, areas, quality and position;
Ctrl+S saves, Ctrl+O opens. The video is looked up relative to the project
file first, then by its absolute path.
"""

import argparse
import base64
import bisect
import contextlib
import copy
import functools
import hashlib
import io
import json
import math
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import av
import darkdetect
import numpy as np
import ttkbootstrap as tb
from PIL import Image, ImageTk


def bundled(name: str) -> str | None:
    """Program `name` of the ffmpeg shipped inside the ready-made program
    (tools/build_binary.py), in its folder of files, sys._MEIPASS."""
    base = getattr(sys, "_MEIPASS", None)
    path = base and Path(base, "ffmpeg", "bin", name + (".exe" if sys.platform == "win32" else ""))
    if not (path and path.exists()):
        return None
    if sys.platform != "win32" and not os.access(path, os.X_OK):
        path.chmod(0o755)  # PyInstaller unpacks data files without their x bit
    return str(path)


# The ready-made program's own ffmpeg first: it is the one tested with it
FFMPEG = bundled("ffmpeg") or shutil.which("ffmpeg")
FFPROBE = bundled("ffprobe") or shutil.which("ffprobe")
# Keep ffmpeg from flashing a console window on Windows
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
POLL_MS = 15  # how often the GUI picks up results from worker threads
LOADING_MS = 80  # show "Loading…" if a frame takes longer than this
REPEAT_DELAY_MS = 400  # hold a step button this long before it repeats
REPEAT_MS = 50  # then step at most this often (and never before the frame shows)
GRAB_PX = 7  # how close (screen pixels) to an edge of the selected area resizes it
MIN_AREA_PX = 2  # smallest width/height (video pixels) a resize can leave
ZOOM_STEP = 1.25  # zoom factor per wheel notch or +/- press
MAX_ZOOM_PX = 32  # zoom in up to this many screen pixels per video pixel
SHARP_ZOOM = 2  # zoomed in this far, show the video's pixels as sharp squares
THEMES = {False: "bootstrap-light", True: "bootstrap-dark"}  # by "dark theme" on/off
VIDEO_BG = "#18191c"  # around the frame, dark in either theme like a video player's
SIDEBAR_WRAP = 300  # wrap width (px) of the notes in the sidebar
SHORTCUTS = [
    ("Space", "Play / pause (no sound)"),
    ("Home", "Back to the start"),
    ("← / →", "Back / forward 1 s"),
    ("Shift+← / Shift+→", "Back / forward 1 frame"),
    ("I / O", "Current time into Start / End"),
    ("Enter", "Add the range (Update range while editing)"),
    ("Esc", "Cancel the range edit"),
    ("E", "Show effect on/off"),
    ("Shift+click / Ctrl+click", "Add an area to the selection, or take it out"),
    ("Ctrl+Z", "Undo the last merge or deletion of areas"),
    ("N", "Numbers on/off: off shows only the areas covering this frame"),
    ("L", "Outlines on/off: off shows the effect without the yellow outlines"),
    ("+ / -", "Zoom in / out (also the mouse wheel)"),
    ("0 / 1", "Fit the frame to the window / actual size"),
    ("Ctrl+O", "Open project"),
    ("Ctrl+S / Ctrl+Shift+S", "Save project / Save project as"),
]
# Mouse cursor per resize handle: l/r = left/right edge, t/b = top/bottom
RESIZE_CURSORS = {
    "l": "sb_h_double_arrow", "r": "sb_h_double_arrow",
    "t": "sb_v_double_arrow", "b": "sb_v_double_arrow",
    "lt": "top_left_corner", "rb": "bottom_right_corner",
    "rt": "top_right_corner", "lb": "bottom_left_corner",
}
# Window icon: docs/logo.svg as 16/32/64 px PNGs, written by tools/make_logo.py
ICON_PNGS = (
    # 16 px
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABxElEQVR42qWTO2hTURzGf+fc"
    "e8mjaUzSSlBLHdQY0lJcWlzERSiCFhzcfAxOHZ3F0cXBSal0tYuLoOIgOEhFEBGRDqZDglWw"
    "tPhITe69uc9zXHy03KRo+01nON/vfPz/5xMAh2rHLwDXgCr/pmXgRvP9qwXxy3yPnemiUdo7"
    "ch8Y3iGgZvaLPTuzwezZjZ6uuccF5h4VAKrmdvgHz4e58zDPF1ttAW9WAnDsYI4rJ8tMjn1i"
    "veVxeTLP248uiysBkUo+sgVwarzIzUsVLMtEGWuMCM2Z8UHGShqpIp6tJAny92EwbXD93Cip"
    "TAork0YaEqRESMn+vMH5qslQepsEJ44MkDUh8gNUFKMMBUqhlUJrTTmrOVrQ/QHlAUnY9dBK"
    "IaTEyIVYxQalYuPP5bun/24hAVht+fiOQxwEIASqtY/IHyJ0PXzHxbcdbr+DxTWzd4KXHzy+"
    "f3PIZ00QAh3HRGFE5HmEXY+2E/Dma6b/EO1Ac+tFG+eHjdfu4HVs/I6Nb7t4Tpf5uoUbiQRA"
    "TExN1zf/xsqemJnRLpWcj4pj6i2DJ6s5Gk6qZ6nExNT07sq0/rm5VD5wuAnU/qNUy8DVpddP"
    "F34Cxl6wxoPFpdYAAAAASUVORK5CYII=",
    # 32 px
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAADV0lEQVR42sWXTWxUVRTHf/e9"
    "edMpM9CpiQy1FUpaoDSxtCikLkzQmJDQDXtY6AIT4qIhunBpIq6NW1ho4gZcu6kbG4mR1MU0"
    "s2j9SE35qLYh0A4U2pl3z7ks3psPtTXtlJme5OUm9913z//8z/+ed4+hzvoGR3uBceAMMMyL"
    "tWlgEvhybub2fGXS1Dl/D/gCyNJcWwGuzM3c/hrAr3P+FZCi+ZYCzr/0cs+d5Qf3p01Me74F"
    "kW/ExIgX57zVzol9jnux4HbLziQaUXvh+nxD3oYu9f57athjly2xk483iGjbjO2IgQunOjie"
    "CzieC5rPwOu9acZOdDLyagqYb10Kjna18/FYD28c3otzDhWtvvvwnRyl1acA/PR7EYCrP6wC"
    "sG5fAIBjXe1c/2CAjkwSY0wEwEprRHj0QDvXLh0ju7cNPwgwnsGpQ0xYXeMnA7xEtMWpniQA"
    "n7wZ6eHTW+HOAHx0rpt9ewKM7+MFCfyEj1hBVXHNZuDkoTQnD6Ub2nBkf/SDPRIX9z9WGgAw"
    "9to+nFOcKk4EDS1OBKcOJy3QwHBPKnJsBYnFVy9CP14n5RC1kdwrp0M1Ggc7NWbA2z6A/WmD"
    "hAKEOOfwRGoARKsAMv3fk9lk48/OxWMjDEhYOcQOp4p6XhWAU21+Cv5aLvFKp4ui9wTjeWAM"
    "xABWZt9GrUVDQcIQCUNsOUTKlbHM348t4z+3NwYgf3eNXNrgRFHfwxgvuj06InGKoiLRsQwt"
    "EtpIL1YiYFaYeWQaZ2Dit2e82xfg+VH0/wGgioqisUMJLRKGVeciwo+LbY0DKCxa8vfWONGV"
    "xHgGY0wtBc7h1KEiOKlFLTETYi0zD2G2uLX/3KZn5Nov6xRXS9hSecOnlu/4ibXwZF345s+t"
    "X65N3+DoppX1cNZw9a0EmaSpS0HMgiiqUa3QuFg9KSmfF/Zw96m/dQBDp8/m/+9eeDAjXDyy"
    "zkDW/hOA1sSoIvxaDPh2Icv9teS2uiU/190/AIxutqJY9ri1mGR22UdFSBlLm4sE9+AZ5B8l"
    "uXmvg+8WO3hs/e2WgRtm6PTZXW1M/KWFuZVcd/8ScL7FAC4XpiYmfYClhbnpXHf/nbhJSbUg"
    "8suFqYlac1oH4mZdA3mgCe35DeD9wtTEZGXyOQhi4NMF+88LAAAAAElFTkSuQmCC",
    # 64 px
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAG70lEQVR42uVbS2yUVRT+7p1O"
    "n1Mo5VFKC1JpgWBSWwlNiajFaGqACLgCdUGjrtzJwlciEI3uXBtYwMaVC3BnbUJRwiONQqlS"
    "npWCIiKUFksp05n/HBf3/o/7z9DHMJ3nSf7MvfNP/8757jnf+e69cwWmYSvWtLYB2AqgSV8V"
    "yEwbAdCrr+8H+k8fm+oPxBSO7wKwB8ByZKcNAtg30H/60IwAWLGmtQnAQT3auWC9ADoG+k/3"
    "+m8E4ji/DcDhLB71eLYYwI7KhbWXhu/8dfGxEeBxPpdt+0D/6SMxAOiw785ggksmUW6000F6"
    "bhzMA+ehfTxod6SH7ZuQP9akfXYiYA/yz/YAgNAipxv5aRulVnj5altlnuV+DBcUpAqAq+dP"
    "Gf36Z9ZnwvObCtJZ+voODCblOY3vJSxaKyTy3ArS+c+fYOSSZmLFmlbO5wiQqc75ZOV9sp6f"
    "lhR4a91cp33mxkPj3oXbkdyNgLwiweqKIF5aWY7mZaUIFUk01xZDrVDlOABbmuZhZ+sCNFQV"
    "A2AwMZgZTJTbEbC2LoS9byzDkopCAAADADNYahCEu/j0/stVTjv8YMx4zonL943+F90PjP6j"
    "aIYBUF4cwO7NtXj9ufmAEBDaUWZWADCDBYFFDnJAeXEA+99didU1ZRBSKAD0KhtDA0AMEmKq"
    "FfjsA8BwPiAhpITwRQAzA4IgAWQmAyQIQHlxAPvfaXCclzKgQIgDAEOAfPU2UBh063CB+RXW"
    "1RYa/Y/WB43+3uOR9AOwe1MNVi0phZBCjXxAQupXAwCLQACEToeciIC1y0PY0lwJCOGQnhDC"
    "BUGqsWbSzjNDCGFUgawG4LNttRCAchoeAIQdDe5mk+288JBjVgOw+dkKLKkIpvQLNi8ygWvw"
    "Ld9cGUkhADtaKsGsRI4iOHbJzqf2mMi8B87IGJg2ANVzg2hYVKQ0HruX46Dl5ryXBJ1ymO0k"
    "+GJDSI+ylre6DUFOqbNz3iiDFqlooCwHoGlpsSfUlbwlIRyRI8DxdQCRig4iZy/emnBrOUVN"
    "cU+WKZnIN4laM498HCBTA0CoUABk63qhtb1H5LCa8MSTws0f/6Kfsly/XgYAnPxwJdK9xjj9"
    "CKgpAhFBCqFG31F3DGKGIPHYyRCQsfsC0wfAyXfhjrrKe0/uC7faO9PhScgvVP8jQjN09PNN"
    "vv4Tri5PGwA1+vA5z+oioWaDELAFn/KbM5b8EogAinFesgTbao9mHgFD5zaALEuTpAWyCGxZ"
    "IMsCRUnf032LQFG7beHN7tLUAnD2z3E0Ly1RICglpHKflc4X9pzfRMABIF5OuiWSwBa7bWIw"
    "k1l1iJz3+odjmT9RTpk2AKOPFPLScVw64e+Qn3/Cox04/kGd6QipskhkOSXSLZfsgmC/71Ob"
    "YxGZ+hQ4dzOM558qArEn99l1fNII8I+kDwg7BWwQ3EjwAaEXWC+MyNTvC5wYDOs81floWTon"
    "vW396m3H5K/+vJPzsZFAHhAoDhC/DBWkPgJuPyBcvRNB/fwCPaICQkgIYjXwdvibZUBHgK0M"
    "SYkpIpBHJXojwXQ8NmKuj0rcfSTTszN0+PdxZwTZw8hTR4Dl+xvF9mxZigssDxBWbCp4o+CH"
    "m8H0bY11DUzg1n8RM6xjHI6qyw+IN10sHxDkAcmTAv5UuDMOHP+3ML17g1+fHPc5Mf0IMD9P"
    "Hk7wVAbDecsAYf+VkvQvif1220LX1Qm88nRQsz+0Aoy/3KF0ACtKsCsBk7Fl5md8v/NkEX7+"
    "J4gL9wsyY1n8wJkI6uYI1M2TCgB7FujHgD2zQoaxgAK7vmvHiczy54y8Rbg+KvDtYPJHP+Ht"
    "8bEI45NjYfxxL2rmftSf8y4XcDwy9PAC25LYMtNgcFTgy/MhPIyKWQNgJDEQgE9/imBgaJJ8"
    "j0eEfj1gmX0vUNdn2XkAIwVlobm9ANoSfcJXZxlvNzzCC9URxMsBe1boagE2ucAnke32yXul"
    "+O7vSohiibLZmwz2Bqpq6psAtCb6hAgJ/Ho3iAvDAayeE0FJgBzRYxCdl/A864Sm9GUMhSW+"
    "ubYQR+/OQXT2t5SPiMaW9jYk8cfSG6rCeLV6HMvKosa6gB0BxkqyhwxvjAVx9E4Ip4ZDSKFt"
    "FADQ2NJ+LdlnhBYUWWiuDGNV+QRKAoRV5WGjElwaLcTDqMDl0SL03i/B0ETKf6812NfTWWf/"
    "133wnKJIht0NB9B1qxRdt0qRobbPODPU2NJ+No9+Od7b19PZ7NcBHYmWRGTfoamOGCHU19PZ"
    "672Rw9ahfQXgOzh5++bAxaqa+nMAXgNQnIMjv7Ovp/MIJjs5qkHo1NpgcQ4dnd3e19N5DDM5"
    "PN3Y0r4LOXB4uq+n8xASOT3uAaINWXh8Pt6I++1/MrJ1mwLYVQkAAAAASUVORK5CYII=",
)
VIDEO_TYPES = [
    ("Video", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.ts"),
    ("All files", "*.*"),
]
# .json: the projects of blurbox 0.4.1 and older, still opened
PROJECT_SUFFIXES = (".blurbox", ".json")
PROJECT_TYPES = [("Blurbox project", "*.blurbox *.json"), ("All files", "*.*")]
OUTPUT_TYPES = [("MP4", "*.mp4"), ("Matroska", "*.mkv"), ("QuickTime", "*.mov"), ("WebM", "*.webm")]
MODES = {"none": "None", "black": "Black box", "blur": "Blur", "pixelate": "Pixelate"}

# What each output container can hold without conversion (None = anything)
AUDIO_OK = {
    ".mp4": {"aac", "mp3", "ac3", "eac3", "opus", "flac", "alac", "mp2"},
    ".mov": {"aac", "mp3", "ac3", "eac3", "alac", "mp2"},  # plus any pcm_*
    ".mkv": None,
    ".webm": {"opus", "vorbis"},
}
LOSSLESS_AUDIO = {"flac", "alac", "truehd", "mlp", "wavpack", "tta", "ape"}
TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}


@dataclass
class VideoInfo:
    width: int
    height: int
    duration: float
    # Video stream start minus file start: ffmpeg's filter time `t` counts
    # from the file start, the slider from the first video frame
    offset: float
    fps: float
    rotation: int  # clockwise degrees applied for display
    codec: str = ""
    pix_fmt: str = ""
    color: dict = field(default_factory=dict)  # ffmpeg option -> value
    audio: list = field(default_factory=list)  # codec name per audio stream
    subtitles: list = field(default_factory=list)  # codec name per subtitle stream
    attachments: int = 0
    data_streams: int = 0

    @property
    def full_range(self) -> bool:
        return self.color.get("-color_range") == "pc" or self.pix_fmt.startswith("yuvj")


@dataclass
class Area:
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    mode: str = "black"
    strength: int = 20
    ranges: list = field(default_factory=list)  # (start, end) s; empty = always
    # Cover the entire frame; x/y/w/h are kept, so turning it off restores them
    full: bool = False
    # A moving area: its box (t, x, y, w, h) at times t, and in straight lines
    # between them; x/y/w/h then hold the rectangle around its whole way
    keys: list = field(default_factory=list)
    # A still area's box (x, y, w, h) in each of its ranges, in their order;
    # x/y/w/h then hold the rectangle around them all
    places: list = field(default_factory=list)

    def __post_init__(self):
        if self.keys:
            self.keys = sorted(tuple(k) for k in self.keys)
            self._fit([k[1:] for k in self.keys])
        if len(self.places) != len(self.ranges):  # an older project: one place for all
            self.places = [(self.x, self.y, self.w, self.h)] * len(self.ranges)
        self._sort_ranges()

    def _fit(self, boxes: list):
        boxes = [b for b in boxes if b[2] > 0 and b[3] > 0]
        if boxes:
            self.x, self.y = min(b[0] for b in boxes), min(b[1] for b in boxes)
            self.w = max(b[0] + b[2] for b in boxes) - self.x
            self.h = max(b[1] + b[3] for b in boxes) - self.y

    def _sort_ranges(self):
        pairs = sorted(zip((tuple(r) for r in self.ranges), (tuple(p) for p in self.places)))
        self.ranges, self.places = [r for r, _ in pairs], [p for _, p in pairs]
        if self.places and not self.keys:
            self._fit(self.places)

    def add_range(self, s: float, e: float, place: tuple[int, int, int, int]):
        self.ranges.append((s, e))
        self.places.append(tuple(place))
        self._sort_ranges()

    def retime_range(self, i: int, s: float, e: float):
        """New times for range `i`; it keeps its place."""
        self.ranges[i] = (s, e)
        self._sort_ranges()

    def remove_range(self, i: int):
        del self.ranges[i], self.places[i]
        self._sort_ranges()

    def range_at(self, t: float) -> int:
        """The range shown at time `t`: the latest to start of those it is in,
        or else the nearest. There must be ranges."""
        inside = [i for i, (s, e) in enumerate(self.ranges) if s <= t <= e]
        if inside:
            return max(inside, key=lambda i: self.ranges[i][0])
        return min(range(len(self.ranges)),
                   key=lambda i: max(self.ranges[i][0] - t, t - self.ranges[i][1]))

    def place(self, i: int) -> tuple[int, int, int, int]:
        """Range `i`'s box; x/y/w/h for ranges set without places."""
        return self.places[i] if i < len(self.places) else (self.x, self.y, self.w, self.h)

    def move(self, dx: int, dy: int):
        """Shift the area, every place and key with it."""
        self.x, self.y = self.x + dx, self.y + dy
        self.places = [(x + dx, y + dy, w, h) for x, y, w, h in self.places]
        self.keys = [(t, x + dx, y + dy, w, h) for t, x, y, w, h in self.keys]

    def active(self, t: float, pad: float) -> bool:
        return not self.ranges or any(s - pad <= t <= e + pad for s, e in self.ranges)

    def rect_at(self, t: float) -> tuple[int, int, int, int]:
        """The box at time `t`: a moving area's keys, in straight lines between
        them and still before the first and after the last; a still area's
        place in the range shown then."""
        k = self.keys
        if not k:
            return self.place(self.range_at(t)) if self.ranges else (self.x, self.y, self.w, self.h)
        if t <= k[0][0]:
            return k[0][1:]
        i = bisect.bisect_left(k, t, key=lambda key: key[0])  # the first key at or after t
        if i == len(k):
            return k[-1][1:]
        (t0, *a), (t1, *b) = k[i - 1], k[i]
        f = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
        return tuple(round(p + (q - p) * f) for p, q in zip(a, b))

    def set_at(self, t: float, x: int, y: int, w: int, h: int, near: float):
        """Put the box at time `t`: a moving area gets a key there, or moves
        its key within `near` s of it; a still area moves in the range shown
        then (and in any range with no place yet), or everywhere if it has none."""
        if not self.keys:
            if not self.places:
                self.x, self.y, self.w, self.h = x, y, w, h
                return
            i = self.range_at(t)
            self.places = [(x, y, w, h) if j == i or p[2] <= 0 or p[3] <= 0 else p
                           for j, p in enumerate(self.places)]
            self._fit(self.places)
            return
        old = next((k for k in self.keys if abs(k[0] - t) <= near), None)
        self.keys = sorted([k for k in self.keys if k is not old]
                           + [(old[0] if old else t, x, y, w, h)])
        self._fit([k[1:] for k in self.keys])

    def pieces(self) -> list["Area"]:
        """The area as the render takes it: one area per range when its
        ranges have different places, since a drawbox stays in one place."""
        if self.keys or self.full or len(set(self.places)) <= 1:
            return [self]
        return [Area(*p, self.mode, self.strength, [r]) for r, p in zip(self.ranges, self.places)]

    def clipped(self, width: int, height: int,
                t: float | None = None) -> tuple[int, int, int, int] | None:
        """The rectangle clipped to the frame, or None if nothing is left; with
        `t`, the box at that time."""
        if self.full:
            return 0, 0, width, height
        x, y, w, h = self.rect_at(t) if t is not None else (self.x, self.y, self.w, self.h)
        x, y = min(max(x, 0), width - 1), min(max(y, 0), height - 1)
        w, h = min(w, width - x), min(h, height - y)
        return (x, y, w, h) if w >= 2 and h >= 2 else None

    def to_json(self) -> dict:
        d = {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "full": self.full,
             "effect": self.mode, "strength": self.strength,
             "ranges": [[round(s, 4), round(e, 4)] for s, e in self.ranges]}
        if self.keys:
            d["keys"] = [[round(t, 4), x, y, w, h] for t, x, y, w, h in self.keys]
        elif len(set(self.places)) > 1:  # an older blurbox covers x/y/w/h, around them all
            d["places"] = [list(p) for p in self.places]
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Area":
        mode = d.get("effect", "black")
        return cls(int(d.get("x", 0)), int(d.get("y", 0)), int(d.get("w", 0)), int(d.get("h", 0)),
                   mode if mode in MODES else "black", max(1, int(d.get("strength", 20))),
                   [(float(s), float(e)) for s, e in d.get("ranges", [])],
                   bool(d.get("full", False)),
                   [(float(t), int(x), int(y), int(w), int(h))
                    for t, x, y, w, h in d.get("keys", [])],
                   [tuple(int(v) for v in p) for p in d.get("places", [])])

    def label(self, i: int) -> str:
        eff = MODES[self.mode] + ("" if self.mode == "black" else f" {self.strength}")
        when = f"{len(self.ranges)} range{'s' * (len(self.ranges) != 1)}" if self.ranges else "always"
        if self.full:
            size = "whole frame"
        else:
            size = f"{self.w}×{self.h} at {self.x},{self.y}" if self.w and self.h else "not drawn yet"
            if self.keys:
                size = f"moving ({len(self.keys)} keys) within {size}"
            elif len(set(self.places)) > 1:
                size = f"{len(set(self.places))} places within {size}"
        return f"{i + 1}.  {eff},  {size},  {when}"


def join_ranges(*lists: list) -> list:
    """All the time ranges of `lists` in one list, ranges that touch made one;
    empty (always on) if one of the lists is."""
    ranges = []
    if all(lists):
        for s, e in sorted(r for rs in lists for r in rs):
            if ranges and s <= ranges[-1][1]:
                ranges[-1] = (ranges[-1][0], max(ranges[-1][1], e))
            else:
                ranges.append((s, e))
    return ranges


def merge_areas(areas: list[Area]) -> Area:
    """One area for all of `areas`: the rectangle around them, on during
    all their time ranges (ranges that touch become one; always on if one
    of them is), with the first one's effect."""
    drawn = [a for a in areas if a.w > 0 and a.h > 0] or areas  # not (0, 0, 0, 0)
    x0, y0 = min(a.x for a in drawn), min(a.y for a in drawn)
    x1, y1 = max(a.x + a.w for a in drawn), max(a.y + a.h for a in drawn)
    first = areas[0]
    return Area(x0, y0, x1 - x0, y1 - y0, first.mode, first.strength,
                join_ranges(*(a.ranges for a in areas)), any(a.full for a in areas))


MERGE_GROWTH = 4  # a merged rectangle: at most this many times what its pieces cover
CELL = 4  # px: the grid on which nearby_groups measures what areas cover


def _cells(a: Area, cols: int) -> int:
    """The cells of a CELL px grid `cols` wide that `a` touches, as the bits
    of an int: OR joins two such sets, bit_count measures one."""
    c0, c1 = max(a.x, 0) // CELL, -(-(a.x + a.w) // CELL)
    row = ((1 << (c1 - c0)) - 1) << c0
    return sum(row << (r * cols) for r in range(max(a.y, 0) // CELL, -(-(a.y + a.h) // CELL)))


def _growth(members: list[int], areas: list[Area], cells: dict, rect: int) -> float:
    """How many times `rect` is larger than what the areas `members` on at
    one moment cover, at the moment where it is largest."""
    always = [i for i in members if not areas[i].ranges]
    cuts = sorted({v for i in members for r in areas[i].ranges for v in r})
    moments = [(s + e) / 2 for s, e in zip(cuts, cuts[1:])]
    sets = [always] if always else []  # outside every range: only those always on
    sets += [always + [i for i in members if any(s <= t < e for s, e in areas[i].ranges)]
             for t in moments]
    worst = 0.0
    for on in sets:
        if on:
            covered = 0
            for i in on:
                covered |= cells[i]
            worst = max(worst, rect / (covered.bit_count() * CELL * CELL))
    return worst


def nearby_groups(areas: list[Area], dist: int, same_time: bool = False,
                  max_growth: float | None = MERGE_GROWTH) -> list[list[int]]:
    """The indices of the areas to merge, in groups of two or more: areas
    whose rectangles overlap or come within `dist` px of each other, and
    those near the rectangle around a group. Whole-frame and undrawn areas
    are left out. With `same_time`, only areas on at the same time merge:
    their time ranges overlap or touch (one always on is on with any other);
    without it, areas far apart in time merge too. Two groups merge only if,
    at every moment the merged area would be on, its rectangle is at most
    `max_growth` times what their pieces on then cover (None: any size), so
    small areas spread over the frame and over time do not become one large
    rectangle."""
    groups = [[i] for i, a in enumerate(areas) if not a.full and a.w > 0 and a.h > 0]
    boxes = [(areas[g[0]].x, areas[g[0]].y, areas[g[0]].x + areas[g[0]].w,
              areas[g[0]].y + areas[g[0]].h) for g in groups]
    ranges = [areas[g[0]].ranges for g in groups]
    cols = max((a.x + a.w for a in areas), default=0) // CELL + 1
    cells = {g[0]: _cells(areas[g[0]], cols) for g in groups} if max_growth is not None else {}

    def near(i, j):
        a, b = boxes[i], boxes[j]
        if (max(a[0], b[0]) - min(a[2], b[2]) > dist
                or max(a[1], b[1]) - min(a[3], b[3]) > dist):
            return False
        ra, rb = ranges[i], ranges[j]
        if not (not same_time or not ra or not rb
                or any(s1 <= e2 and s2 <= e1 for s1, e1 in ra for s2, e2 in rb)):
            return False
        rect = (max(a[2], b[2]) - min(a[0], b[0])) * (max(a[3], b[3]) - min(a[1], b[1]))
        return max_growth is None or _growth(groups[i] + groups[j], areas, cells,
                                             rect) <= max_growth

    grown = True
    while grown:  # a merged rectangle may reach groups already passed
        grown = False
        i = 0
        while i < len(groups):
            j = i + 1
            while j < len(groups):
                if near(i, j):
                    ranges[i] = join_ranges(ranges[i], ranges.pop(j))
                    b = boxes.pop(j)
                    boxes[i] = (min(boxes[i][0], b[0]), min(boxes[i][1], b[1]),
                                max(boxes[i][2], b[2]), max(boxes[i][3], b[3]))
                    groups[i] += groups.pop(j)
                    grown, j = True, i + 1
                else:
                    j += 1
            i += 1
    return sorted(sorted(g) for g in groups if len(g) > 1)


def fmt_time(t: float) -> str:
    # Round first, so 59.9999 becomes 0:01:00.000 rather than 0:00:60.000
    h, rem = divmod(round(t, 3), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:06.3f}"


def fmt_left(seconds: float) -> str:
    """A time left as people say it: "45 s", "3 min 20 s", "1 h 05 min"."""
    s = max(round(seconds), 1)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {round(s % 3600 / 60):02d} min"


def parse_time(text: str) -> float:
    """Accept seconds (`75.5`), `m:ss` or `h:mm:ss.ff`."""
    parts = text.strip().split(":")
    if not text.strip() or len(parts) > 3:
        raise ValueError(f"Not a valid time: {text!r}")
    secs = 0.0
    for p in parts:
        secs = secs * 60 + float(p)
    if secs < 0:
        raise ValueError(f"Negative time: {text!r}")
    return secs


def probe(path: Path) -> VideoInfo:
    res = subprocess.run(
        [FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "ffprobe failed")
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    # Skip cover art, which is stored as a one-picture "video" stream
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise RuntimeError("No video stream found")
    fmt = data.get("format", {})

    width, height = int(video["width"]), int(video["height"])
    # Phone videos store a rotation that ffmpeg applies on decode, so the
    # frames (and the filter coordinates) may have width and height swapped.
    # The old `rotate` tag is clockwise, the display matrix counter-clockwise
    rotation = int(float(video.get("tags", {}).get("rotate", 0)))
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = -int(float(side["rotation"]))
    rotation %= 360
    if rotation in (90, 270):
        width, height = height, width

    duration = float(fmt.get("duration") or video.get("duration") or 0)
    if duration <= 0:
        raise RuntimeError("Could not read the video duration")
    num, _, den = video.get("avg_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    offset = float(video.get("start_time") or 0) - float(fmt.get("start_time") or 0)
    color = {opt: video[key] for key, opt in [
        ("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"),
        ("color_space", "-colorspace"), ("color_range", "-color_range")]
        if video.get(key) not in (None, "unknown", "unspecified", "reserved")}
    others = [s for s in streams if s is not video]
    kinds = [s.get("codec_type") for s in others]
    return VideoInfo(
        width, height, duration, offset, fps or 25, rotation,
        codec=video.get("codec_name", ""), pix_fmt=video.get("pix_fmt", ""), color=color,
        audio=[s.get("codec_name", "") for s in others if s.get("codec_type") == "audio"],
        subtitles=[s.get("codec_name", "") for s in others if s.get("codec_type") == "subtitle"],
        attachments=kinds.count("attachment"),
        data_streams=kinds.count("data") + kinds.count("video"))


@functools.cache
def available_encoders() -> frozenset[str]:
    res = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True,
                         creationflags=NO_WINDOW)
    # The encoder list follows a legend (" V..... = Video") and a "------" line
    _, _, listing = res.stdout.partition("------")
    names = set()
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] in "VAS":
            names.add(parts[1])
    return frozenset(names)


# The GPU encoders tried, in this order, for a family: NVIDIA, then Intel.
# shortcut: no AMD (amf), Linux VAAPI or macOS VideoToolbox, untested here;
# add them with a machine to test their quality options on
GPU_ENCODERS = {"h264": ("h264_nvenc", "h264_qsv"), "hevc": ("hevc_nvenc", "hevc_qsv"),
                "av1": ("av1_nvenc", "av1_qsv")}


@functools.cache
def encoder_works(encoder: str, pix_fmt: str) -> bool:
    """Whether `encoder` encodes a frame here, keeping the bit depth and the
    chroma of `pix_fmt`. GPU encoders are listed whether or not their GPU is
    there, and ffmpeg feeds an encoder that lacks a pixel format a lesser
    one without a word: 10-bit video, HDR included, would come out in 8 bits."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "frame.mkv"
        try:
            want = av.VideoFormat(pix_fmt or "yuv420p")
            subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=s=256x256",
                            "-frames:v", "1", "-vf", f"format={want.name}", "-c:v", encoder,
                            str(out)], capture_output=True, timeout=20, check=True,
                           creationflags=NO_WINDOW)
            with av.open(str(out)) as c:
                got = c.streams.video[0].codec_context.format
        except (OSError, subprocess.SubprocessError, av.FFmpegError, ValueError, IndexError):
            return False
    return (got.components[0].bits >= want.components[0].bits
            and (got.chroma_width(256), got.chroma_height(256))
            == (want.chroma_width(256), want.chroma_height(256)))


def gpu_encoder(family: str, pix_fmt: str) -> str | None:
    """The first GPU encoder of `family` that works here, or None."""
    enc = available_encoders()
    return next((e for e in GPU_ENCODERS.get(family, ())
                 if e in enc and encoder_works(e, pix_fmt)), None)


@functools.cache
def ffmpeg_version() -> str:
    """ffmpeg's version line, e.g. "ffmpeg version 9.0.2-full_build-..."."""
    res = subprocess.run([FFMPEG, "-hide_banner", "-version"], capture_output=True, text=True,
                         creationflags=NO_WINDOW)
    # The line goes on with " Copyright (c) 2000-... the FFmpeg developers"
    return (res.stdout.splitlines() or ["unknown"])[0].split(" Copyright")[0].strip()


FFMPEG_MAJOR = 9  # blurbox follows the latest ffmpeg only: older ones are not tested


def ffmpeg_unsupported() -> str | None:
    """Why the ffmpeg on PATH cannot render, or None if it can. Git builds
    ("N-121000-g...", "2026-11-01-git-...") name no release: they pass."""
    m = re.search(r"version n?(\d+)\.", ffmpeg_version())
    if m and int(m[1]) < FFMPEG_MAJOR:
        return (f"blurbox needs ffmpeg {FFMPEG_MAJOR} or later to render; the ffmpeg "
                f"on PATH is {ffmpeg_version().removeprefix('ffmpeg version ')} "
                f"({FFMPEG}). Install the latest release and try again.")
    return None


# Characters that need no quoting in either shell
_PLAIN_ARG = re.compile(r"[A-Za-z0-9_\-.:/\\=+,@%]+")


def shell_command(cmd: list[str], windows: bool = sys.platform == "win32") -> str:
    """`cmd` as text to paste into a terminal: PowerShell syntax on Windows
    (filtergraphs hold ; and ' that PowerShell would otherwise act on),
    POSIX shell syntax elsewhere."""
    if not windows:
        return shlex.join(cmd)

    def quote(arg: str) -> str:
        # Single quotes are literal in PowerShell; a ' inside is doubled
        return arg if _PLAIN_ARG.fullmatch(arg) else "'" + arg.replace("'", "''") + "'"

    # The call operator & runs a program named by a (quoted) path
    return "& " + " ".join(quote(a) for a in cmd)


def effect_chain(mode: str, w: int, h: int, strength: int, full_range: bool) -> list[tuple[str, str]]:
    """ffmpeg filters (name, args) turning a w×h picture into its covered version.
    All of them work at any bit depth, so 10-bit video stays 10-bit."""
    if mode == "black":
        # lutyuv's minval is limited-range black at any bit depth
        y = "0" if full_range else "minval"
        return [("lutyuv", f"y={y}:u=(minval+maxval)/2:v=(minval+maxval)/2")]
    if mode == "blur":
        return [("gblur", f"sigma={strength}")]
    # Pixelate: average each block. Not scale down and up: ffmpeg's scaler changed
    # in 9.1, so the render (system ffmpeg) stopped matching the preview (PyAV's)
    block = min(max(strength, 1), 1024)  # pixelize's limits
    return [("pixelize", f"w={block}:h={block}")]


Item = tuple["Area", tuple[int, int, int, int]]  # an area and its rectangle in the frame
# Black last, so it wins where areas overlap
EFFECT_ORDER = {"blur": 0, "pixelate": 1, "black": 2}


def effect_groups(items: list[Item]) -> list[tuple[tuple[str, int], list[Item]]]:
    """The items grouped by effect, (mode, strength), in a fixed order: by
    mode, then strength. Not in the areas' order, which would let the preview
    (only the areas on at a time) stack overlapping effects differently from
    the render (every area). Areas with no effect ("none") are in no group."""
    groups: dict[tuple[str, int], list[Item]] = {}
    for area, rect in items:
        if area.mode == "none":
            continue
        key = (area.mode, 0 if area.mode == "black" else area.strength)
        groups.setdefault(key, []).append((area, rect))
    return sorted(groups.items(), key=lambda g: (EFFECT_ORDER[g[0][0]], g[0][1]))


def apply_effects(img: Image.Image, items: list[Item]) -> Image.Image:
    """Apply areas' effects to one frame for the on-screen preview, as the
    render does: each effect covers the whole frame, and shows through its
    areas. Blur and pixelate run the render's own ffmpeg filters in-process."""
    out = img.convert("RGB")
    for (mode, strength), members in effect_groups(items):
        if mode == "black":
            for _, (x, y, w, h) in members:
                out.paste((0, 0, 0), (x, y, x + w, y + h))
            continue
        frame = av.VideoFrame.from_image(out).reformat(format="yuv420p")
        frame.pts = 0
        graph = av.filter.Graph()
        node = graph.add_buffer(width=frame.width, height=frame.height, format="yuv420p",
                                time_base=Fraction(1, 25))
        chain = effect_chain(mode, frame.width, frame.height, strength, False)
        for name, args in [*chain, ("buffersink", None)]:
            nxt = graph.add(name, args)
            node.link_to(nxt)
            node = nxt
        graph.configure()
        graph.push(frame)
        covered = graph.pull().to_image()
        for _, (x, y, w, h) in members:
            out.paste(covered.crop((x, y, x + w, y + h)), (x, y))
    return out


def _moves(area: Area, info: VideoInfo, name: str) -> tuple[tuple[int, int, int, int],
                                                              list[tuple[float, str]]]:
    """A moving area's box at its first frame on, and the commands that move
    the drawbox `name` to its box at each later frame where it changes: sent
    half a frame early, in the filter's time, which counts from the file start."""
    pad = 0.5 / info.fps
    first = last = None
    cmds = []
    for s, e in area.ranges or [(0.0, info.duration)]:
        for k in range(math.ceil((s - pad) * info.fps), math.floor((e + pad) * info.fps) + 1):
            t = k / info.fps
            r = area.clipped(info.width, info.height, t)
            if r is None:  # off the frame: it stays where it was
                continue
            if last is None:
                first = r
            else:
                changes = [f"{name} {c} {v}" for c, v, old in zip("xywh", r, last) if v != old]
                if changes:
                    cmds.append((t + info.offset - pad, ", ".join(changes)))
            last = r
    return first or area.clipped(info.width, info.height), cmds


def build_filter(items: list[Item], info: VideoInfo) -> str:
    """Filtergraph whose output pad is [v]. Each effect runs once on the
    whole picture, and shows through a mask: black, with a white box for each
    of its areas, drawn only during the area's time ranges. One pass per
    effect, not per area: a chain per area copied the whole frame for each
    area, and 227 areas took 3.4 s a frame at 1080p. A moving area's box is moved at each
    frame by sendcmd commands: drawbox works out its position only once, and
    an overlay per area took 39 ms a frame for 150 areas at 1080p."""
    pad = 0.5 / info.fps  # frames exactly at a rounded start/end count as inside
    rgb = False
    try:
        fmt = av.VideoFormat(info.pix_fmt)
        rgb, top = fmt.is_rgb, (1 << fmt.components[0].bits) - 1
    except (ValueError, TypeError):
        top = 255
    # lutyuv needs YUV: ffmpeg would convert an RGB mask itself and it would
    # stop being pure black and white. 16-bit YUV holds RGB's every level
    work = "yuv444p16le" if rgb else info.pix_fmt
    if rgb:
        top = 65535
    # The mask is drawn in 8 bits (drawbox has no 10-bit), then set to exactly
    # 0 or the maximum in the video's own format: maskedmerge then passes the
    # pixels outside the areas through untouched, and inside shows the effect
    to_video = f"format={work}," if work else ""
    binary = ":".join(f"{c}='gt(val,0)*{top}'" for c in "yuv")
    parts, cur = [], "0:v"
    if rgb:
        parts, cur = [f"[0:v]format={work}[w]"], "w"
    for i, ((mode, strength), members) in enumerate(effect_groups(items)):
        chain = ",".join(f"{n}={a}" for n, a in effect_chain(mode, info.width, info.height,
                                                             strength, info.full_range))
        boxes, moves = [], {}
        for j, (area, (x, y, w, h)) in enumerate(members):
            enable = ""
            if area.ranges:
                expr = "+".join(f"between(t,{s + info.offset - pad:.4f},"
                                f"{e + info.offset + pad:.4f})" for s, e in area.ranges)
                enable = f":enable='{expr}'"
            name = "drawbox"
            if area.keys:
                name = f"drawbox@k{i}_{j}"
                (x, y, w, h), cmds = _moves(area, info, name)
                for t, cmd in cmds:
                    moves.setdefault(round(t, 4), []).append(cmd)
            boxes.append(f"{name}=x={x}:y={y}:w={w}:h={h}:c=white:t=fill{enable}")
        send = "".join(f"{t:.4f} {', '.join(c)};" for t, c in sorted(moves.items()))
        send = f"sendcmd=c='{send}'," if send else ""
        parts.append(f"[{cur}]split=3[b{i}][e{i}][m{i}];[e{i}]{chain}[f{i}];"
                     f"[m{i}]format=yuv420p,lutyuv=y=0:u=0:v=0,{send}{','.join(boxes)},"
                     f"{to_video}lutyuv={binary}[k{i}];[b{i}][f{i}][k{i}]maskedmerge[o{i}]")
        cur = f"o{i}"
    # The source pixel format, whatever format the filters negotiated
    tail = f"format={info.pix_fmt}" if info.pix_fmt else "null"
    parts.append(f"[{cur}]{tail}[v]")
    return ";".join(parts)


def plan_streams(info: VideoInfo, out: Path, crf: int,
                 gpu: bool = False) -> tuple[list[str], list[str]]:
    """Output options that keep as much of the source as `out`'s container
    allows, and notes on anything converted or left out. With `gpu`, a GPU
    encoder of the same family encodes the video, if one works here."""
    ext = out.suffix.lower()
    ext = ".mp4" if ext == ".m4v" else ext
    enc = available_encoders()
    notes = []

    # Video: stay in the source's codec family when there is an encoder for it
    if ext == ".webm":
        vcodec = "libsvtav1" if info.codec == "av1" and "libsvtav1" in enc else "libvpx-vp9"
    elif info.codec == "hevc" and "libx265" in enc:
        vcodec = "libx265"
    elif info.codec == "av1" and "libsvtav1" in enc:
        vcodec = "libsvtav1"
    elif info.codec == "vp9" and ext != ".mov" and "libvpx-vp9" in enc:
        vcodec = "libvpx-vp9"
    else:
        vcodec = "libx264"
    family = {"libx264": "h264", "libx265": "hevc", "libsvtav1": "av1", "libvpx-vp9": "vp9"}[vcodec]
    if family != info.codec:
        notes.append(f"Video re-encoded as {family.upper()} (source: {info.codec}).")
    hw = gpu_encoder(family, info.pix_fmt) if gpu else None
    if gpu and not hw:
        notes.append(f"No GPU encoder for {family.upper()} works on this computer: "
                     "the CPU encodes the video.")
    # GPU encoders take 1 to 51 (0 is "automatic" for NVENC), on a scale
    # close to the CRF's
    q = str(min(max(crf, 1), 51))
    if hw and hw.endswith("_nvenc"):
        args = ["-c:v", hw, "-preset", "p5", "-rc", "vbr", "-cq", q, "-b:v", "0"]
    elif hw:
        args = ["-c:v", hw, "-global_quality", q]
    else:
        args = ["-c:v", vcodec, "-crf", str(crf)]
        if vcodec == "libx264":
            args += ["-preset", "medium"]
        elif vcodec == "libx265":
            args += ["-preset", "medium", "-x265-params", "log-level=error"]
        elif vcodec == "libsvtav1":
            args += ["-preset", "6"]
        else:
            args += ["-b:v", "0", "-row-mt", "1"]
    if family == "hevc" and ext in (".mp4", ".mov"):
        args += ["-tag:v", "hvc1"]  # the tag Apple players require for HEVC
    for opt, value in info.color.items():
        args += [opt, value]

    # Audio: copy every track the container accepts, convert the rest
    ok = AUDIO_OK.get(ext)
    for i, codec in enumerate(info.audio):
        args += ["-map", f"0:a:{i}"]
        if ok is None or codec in ok or (ext == ".mov" and codec.startswith("pcm_")):
            args += [f"-c:a:{i}", "copy"]
        elif ext == ".webm":
            args += [f"-c:a:{i}", "libopus", f"-b:a:{i}", "192k"]
            notes.append(f"Audio track {i + 1} ({codec}) converted to Opus 192 kb/s.")
        elif codec.startswith("pcm_") or codec in LOSSLESS_AUDIO:
            args += [f"-c:a:{i}", "alac"]
            notes.append(f"Audio track {i + 1} ({codec}) converted to ALAC (lossless).")
        else:
            args += [f"-c:a:{i}", "aac", f"-b:a:{i}", "256k"]
            notes.append(f"Audio track {i + 1} ({codec}) converted to AAC 256 kb/s.")

    # Subtitles: text subtitles fit every container in some form, picture
    # subtitles (DVD, Blu-ray) only Matroska
    k = 0
    for i, codec in enumerate(info.subtitles):
        if ext == ".mkv":
            # Matroska has no mov_text (MP4's subtitles); srt is its text form
            target = "srt" if codec == "mov_text" else "copy"
        elif codec in TEXT_SUBS:
            target = "webvtt" if ext == ".webm" else "mov_text"
        else:
            notes.append(f"Subtitle track {i + 1} ({codec}, picture-based) left out: "
                         f"only MKV can hold it.")
            continue
        args += ["-map", f"0:s:{i}", f"-c:s:{k}", target]
        k += 1

    if info.attachments:
        if ext == ".mkv":
            args += ["-map", "0:t", "-c:t", "copy"]
        else:
            notes.append(f"{info.attachments} attachment(s) (e.g. subtitle fonts) left out: "
                         f"only MKV can hold them.")
    if info.data_streams:
        notes.append(f"{info.data_streams} extra stream(s) (e.g. GPS, timecode, cover art) left out.")
    if ext in (".mp4", ".mov"):
        args += ["-movflags", "+faststart"]
    return args, notes


def build_render_cmd(src: Path, out: Path, filtergraph: str, stream_args: list[str]) -> list[str]:
    # Metadata and chapters are copied by default; -map_metadata is explicit.
    # -fps_mode passthrough keeps every frame at its source time: without it
    # ffmpeg 6.1 (not 9.0) repeats the first frame when the audio starts before
    # the video (common in MPEG-TS), so the whole video lands a frame late
    return [FFMPEG, "-y", "-v", "error", "-i", str(src),
            "-filter_complex", filtergraph, "-map", "[v]", "-fps_mode", "passthrough",
            *stream_args,
            "-map_metadata", "0", "-progress", "pipe:1", "-nostats", str(out)]


def check_areas(areas: list[Area], info: VideoInfo):
    """Raise ValueError, with a message for the user, if `areas` cannot be rendered."""
    empty = [str(i + 1) for i, a in enumerate(areas) if not a.clipped(info.width, info.height)]
    if empty:
        raise ValueError(f"Area {', '.join(empty)} has not been drawn: draw or delete it.")
    if not areas:
        raise ValueError("Draw an area to cover first.")
    if all(a.mode == "none" for a in areas):
        raise ValueError("Every area has the effect None: choose another for what to cover.")


def render_command(video: Path, info: VideoInfo, areas: list[Area], out: Path,
                   crf: int, gpu: bool = False) -> tuple[list[str], list[str]]:
    """The ffmpeg command that writes `out`, and the notes on what gets
    converted or left out. Raises ValueError like check_areas."""
    check_areas(areas, info)
    items = [(p, r) for a in areas for p in a.pieces() if (r := p.clipped(info.width, info.height))]
    stream_args, notes = plan_streams(info, out, crf, gpu)
    return build_render_cmd(video, out, build_filter(items, info), stream_args), notes


def run_ffmpeg(cmd: list[str], duration: float, progress,
               started=lambda proc: None) -> tuple[int, str]:
    """Run a render command, passing the percentage done to `progress` and
    the process to `started`; return ffmpeg's exit code and error output."""
    with tempfile.TemporaryFile() as err, tempfile.TemporaryDirectory() as tmp:
        if "-filter_complex" in cmd:
            # From a file: a few hundred areas make a graph longer than Windows
            # takes on a command line (32767 characters), Linux in one argument
            i = cmd.index("-filter_complex")
            graph = Path(tmp) / "filtergraph.txt"
            graph.write_text(cmd[i + 1], encoding="utf-8")
            cmd = [*cmd[:i], "-/filter_complex", str(graph), *cmd[i + 2:]]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True,
                                creationflags=NO_WINDOW)
        started(proc)
        try:
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.isdigit():
                    progress(min(100.0, int(value) / 1e6 / duration * 100))
            rc = proc.wait()
            if rc == 0:  # the last report can stop short of the duration
                progress(100.0)
        except BaseException:  # Ctrl+C on the command line: ffmpeg has no console to get it
            proc.kill()
            proc.wait()
            raise
        err.seek(0)
        return rc, err.read().decode(errors="replace").strip()


OUTPUT_SUFFIXES = (".mp4", ".mkv", ".mov", ".webm", ".m4v")  # containers a render can write


def default_output(video: Path, suffix: str | None = None) -> Path:
    """Where a render goes by default: next to the video, as <name>_covered,
    in the same container when blurbox can write it."""
    if suffix is None:
        suffix = video.suffix.lower()
        suffix = suffix if suffix in OUTPUT_SUFFIXES else ".mp4"
    return video.parent / f"{video.stem}_covered{suffix}"


def project_data(video: Path, path: Path, areas: list[Area], crf: int,
                 position: float = 0) -> dict:
    """What a project file saved at `path` holds."""
    # The video is found relative to the project first, so a folder
    # holding both can be moved or copied to another PC
    try:
        rel = Path(os.path.relpath(video.resolve(), path.resolve().parent)).as_posix()
    except ValueError:  # different drive on Windows
        rel = None
    return {"app": "blurbox", "version": 1, "video": rel, "video_absolute": str(video.resolve()),
            "areas": [a.to_json() for a in areas], "crf": crf, "position": round(position, 4)}


def read_project(path: Path) -> tuple[dict, list[Area], list[Path]]:
    """A project file's data, its areas, and where its video may be, the
    path relative to the project first. Raises OSError or ValueError."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("app") != "blurbox" or "areas" not in data:
        raise ValueError("Not a blurbox project file.")
    try:
        areas = [Area.from_json(d) for d in data["areas"]]
    except (TypeError, KeyError, AttributeError) as e:
        raise ValueError(f"Damaged blurbox project file: {e}") from None
    candidates = []
    if data.get("video"):
        candidates.append(path.parent / data["video"])
    if data.get("video_absolute"):
        candidates.append(Path(data["video_absolute"]))
    return data, areas, candidates


# AI prefill -----------------------------------------------------------------

Rect = tuple[int, int, int, int]  # x, y, w, h in video pixels
LINK_IOU = 0.3  # a box this close to a track's last box continues the track
# Following moving objects instead: a box whose center is within LINK_DIST
# box sizes of a track's last box, per step since it, and whose width and
# height are within LINK_SIZE times that box's, continues the track
LINK_DIST = 2
LINK_SIZE = 2
MAX_GROWTH = 4  # split a track whose union passes this many times its mean box area
MARGIN = 0.1  # grow each area by this share of its size on every side
TRACK_PX = 16  # follow an object on crops averaged down so its box is about this wide
TRACK_TOL = 1  # px: a moving area keeps only the keys a straight line misses by more
AI_IMAGE_PX = 1024  # longest side of the frame sent to the model
AI_WORKERS = 4  # requests at a time: Ollama took 1.1 s a frame so, 3 s one at a time
AI_RETRIES = 3  # tries again after a rate limit (429), a server error (5xx) or a dropped connection
# Providers with an OpenAI-compatible chat API: name -> (API URL, key variable)
AI_PROVIDERS = {
    "Ollama (local)": ("http://localhost:11434/v1", ""),
    "LM Studio (local)": ("http://localhost:1234/v1", ""),
    "Google Gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "OpenAI": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "Anthropic Claude": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "OpenRouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "Mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "Groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    # Any other server with the same API (vLLM, llama.cpp, DeepSeek...): type its URL
    "Other (OpenAI-compatible)": ("", ""),
}
AI_PRESETS = {
    "Faces": "Every human face, also in profile, partly hidden or small in the background.",
    "Personal data (text)": (
        "Every piece of readable text that is personal data: names, postal addresses, phone "
        "numbers, e-mail addresses, ID, card or account numbers, dates of birth, signatures."),
    "Number plates": "Every vehicle number plate, on cars, motorbikes, lorries and buses.",
    "Screens and documents": (
        "Every screen showing something (monitor, laptop, phone, tablet) and every paper "
        "document, letter or ID card."),
}
AI_INSTRUCTION = (
    "Find these in the image: {prompt}\n"
    "Answer with only a JSON list, one item per object found: "
    '[{{"label": "<what it is>", {box}}}], with the coordinates scaled from 0 to 1000 '
    "relative to the image size. If there is none, answer [].")
# The key names the order: Gemini is trained on y-first box_2d, Qwen-VL on
# x-first bbox_2d, and asked for the other order a model may still use its own
AI_BOX_Y_FIRST = '"box_2d": [ymin, xmin, ymax, xmax]'
AI_BOX_X_FIRST = '"bbox_2d": [x1, y1, x2, y2]'
AI_MAX_WORKERS = 16
AI_DEFAULTS = {"provider": "Ollama (local)", "url": "http://localhost:11434/v1",
               "model": "qwen3-vl:4b-instruct", "key": "",
               # Where LLM search starts; prompt "" stands for look_for's preset
               "look_for": "Faces", "prompt": "", "frames": "video", "step": "0.5",
               "effect": "blur", "workers": str(AI_WORKERS), "follow": "on", "moving": "off",
               "track": "on"}


def ai_prompt(s: dict) -> str:
    """The prompt of the settings `s`: their own, or their preset's."""
    return s["prompt"] or AI_PRESETS[s["look_for"]]


def ai_value_ok(k: str, v: str) -> bool:
    """Whether `v` can be the AI setting `k`."""
    try:
        return {"look_for": lambda: v in AI_PRESETS, "frames": lambda: v in ("video", "frame"),
                "effect": lambda: v in MODES, "step": lambda: 0 < float(v) < math.inf,
                "workers": lambda: 1 <= int(v) <= AI_MAX_WORKERS,
                "follow": lambda: v in ("on", "off"),
                "moving": lambda: v in ("on", "off"),
                "track": lambda: v in ("on", "off")}.get(k, lambda: True)()
    except ValueError:
        return False


def ai_is_local(url: str) -> bool:
    """Whether the API runs on this PC, so the frames never leave it."""
    host = urllib.parse.urlsplit(url.strip()).hostname or ""
    return host in ("localhost", "::1") or host.startswith("127.")


def config_dir() -> Path:
    """Where the settings are kept: per user, never in a project, which
    people share along with the video."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home())
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "blurbox"


def ai_settings_path() -> Path:
    """The LLM settings: provider, URL, model, key."""
    return config_dir() / "ai.json"


SETTINGS_DEFAULTS = {"gpu": False, "numbers": True, "outlines": True, "merge_same_time": True,
                     "merge_limit": True,
                     # AI > Face detection's choices; "face_scores": model -> least score
                     "face_model": "YuNet-n", "face_effect": "blur", "face_box_size": 1.2,
                     "face_scores": {}, "face_gpu": False,
                     # A folder of photos of the people whose faces are left uncovered
                     "face_ref_dir": "",
                     # AI > Text detection's
                     "text_effect": "blur", "text_box_size": 1.2, "text_score": 0.6,
                     "text_gpu": False,
                     # AI > Object detection's; "object_kinds": those of OBJECT_CLASSES chosen
                     "object_kinds": ["person"], "object_effect": "blur",
                     "object_box_size": 1.2, "object_score": 0.35, "object_gpu": False,
                     # AI > Plate detection's, on the CPU only
                     "plate_effect": "blur", "plate_box_size": 1.2, "plate_score": 0.4}


def settings_path() -> Path:
    """The window's remembered choices, such as encoding on the GPU."""
    return config_dir() / "settings.json"


def load_settings() -> dict:
    try:
        saved = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return {k: saved[k] if isinstance(saved.get(k), type(v)) else v
            for k, v in SETTINGS_DEFAULTS.items()}


def save_settings(s: dict):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8", newline="\n")


def load_ai_settings() -> dict:
    """The saved settings: "key" is the saved provider's key, "keys" every
    provider's, so a key is never sent to another provider; "servers" the
    URL and model last used with each provider."""
    try:
        saved = json.loads(ai_settings_path().read_text(encoding="utf-8"))
        keys = {str(p): str(k) for p, k in dict(saved.get("keys", {})).items()}
        servers = {str(p): {"url": str(v.get("url", "")), "model": str(v.get("model", ""))}
                   for p, v in dict(saved.get("servers", {})).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        saved, keys, servers = {}, {}, {}
    s = {k: str(saved.get(k, v)) for k, v in AI_DEFAULTS.items() if k != "key"}
    s = {k: v if ai_value_ok(k, v) else AI_DEFAULTS[k] for k, v in s.items()}
    servers[s["provider"]] = {"url": s["url"], "model": s["model"]}
    return {**s, "key": keys.get(s["provider"], ""), "keys": keys, "servers": servers}


def ai_server(servers: dict, name: str) -> dict:
    """The URL and model last used with provider `name`, or its own defaults:
    never those of another provider."""
    return servers.get(name) or {
        "url": AI_PROVIDERS[name][0],
        "model": AI_DEFAULTS["model"] if name == AI_DEFAULTS["provider"] else ""}


def save_ai_settings(s: dict):
    path = ai_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Created readable by the user only, since it can hold an API key
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    keys = {**s.get("keys", {}), s["provider"]: s.get("key", "")}
    data = {k: s.get(k, v) for k, v in AI_DEFAULTS.items() if k != "key"}
    data["keys"] = {p: k for p, k in keys.items() if k}
    data["servers"] = {**s.get("servers", {}),
                       s["provider"]: {"url": s.get("url", ""), "model": s.get("model", "")}}
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o600)


def ai_headers(s: dict) -> dict:
    """The headers of a request to the server in the settings `s`: its key,
    or the provider's usual key variable, sent only to the provider's own URL."""
    base, env = AI_PROVIDERS.get(s.get("provider"), ("", ""))
    own = env and s["url"].rstrip("/") == base
    key = s.get("key") or (os.environ.get(env, "") if own else "")
    headers = {"Content-Type": "application/json", "User-Agent": "blurbox"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def list_models(s: dict, timeout: float = 10) -> list[str]:
    """The models the server in the settings `s` offers, sorted, from its
    OpenAI-style GET /models. Raises OSError when it cannot be reached or
    refuses, ValueError when its answer is not a list of models."""
    req = urllib.request.Request(s["url"].rstrip("/") + "/models", headers=ai_headers(s))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    try:
        return sorted({str(m["id"]) for m in data["data"]})
    except (KeyError, TypeError) as e:
        raise ValueError("its answer is not a list of models") from e


def detect(img: Image.Image, prompt: str, s: dict) -> list["Rect"]:
    """Ask the model in the settings `s` for the boxes of what `prompt`
    describes in `img`, through an OpenAI-compatible chat API."""
    # A local server may answer the requests sent at once one after the
    # other: the last waits for all the others before its own answer
    timeout = 120 * int(s.get("workers") or AI_WORKERS) if ai_is_local(s["url"]) else 120
    small = img.convert("RGB")
    small.thumbnail((AI_IMAGE_PX, AI_IMAGE_PX))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=90)
    image_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    body = {"model": s["model"], "temperature": 0, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": image_url}},
        {"type": "text", "text": AI_INSTRUCTION.format(
            prompt=prompt.strip(),
            box=AI_BOX_Y_FIRST if "gemini" in s["model"].lower() else AI_BOX_X_FIRST)}]}]}
    headers = ai_headers(s)
    url = s["url"].rstrip("/") + "/chat/completions"
    retries = 0
    while True:
        req = urllib.request.Request(url, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                reply = json.loads(r.read())
            text = reply["choices"][0]["message"]["content"] or ""
            break
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                err = json.loads(raw)
                err = err[0] if isinstance(err, list) else err  # Gemini wraps it in a list
                msg = err["error"]["message"] if isinstance(err["error"], dict) else err["error"]
            except (ValueError, KeyError, TypeError, IndexError):
                msg = raw[:500] or e.reason
            wait = e.headers.get("Retry-After", "")
            if (e.code == 429 or e.code >= 500) and retries < AI_RETRIES:
                time.sleep(min(float(wait), 30) if wait.isdigit() else 2 ** retries)
                retries += 1
            elif e.code == 400 and "temperature" in body and "temperature" in str(msg).lower():
                del body["temperature"]  # reasoning models take only their default
            else:
                raise RuntimeError(f"HTTP {e.code} from {url}: {msg}") from None
        except OSError as e:  # no connection, refused, timed out
            reason = getattr(e, "reason", e)
            # A dropped connection: try again, as for a 5xx; a refused one
            # means no server runs there, and waiting would only delay saying so
            if (isinstance(reason, (ConnectionError, TimeoutError)) and retries < AI_RETRIES
                    and not isinstance(reason, ConnectionRefusedError)):
                time.sleep(2 ** retries)
                retries += 1
            else:
                raise RuntimeError(f"Cannot reach {url}: {reason}") from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError(f"Unexpected reply from {url}") from None
    return parse_boxes(text, *img.size)


def parse_boxes(text: str, width: int, height: int) -> list[Rect]:
    """The boxes in a model's reply: JSON lists of objects with "box_2d"
    [ymin, xmin, ymax, xmax] or "bbox_2d" [x1, y1, x2, y2], scaled 0-1000,
    anywhere in prose or code fences. What a reasoning model writes inside
    <think> is left out, and so is a box given twice."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    # Objects as lists of (key, value) pairs, so a key repeated in one
    # object (a small model listing several boxes) keeps every box
    decoder = json.JSONDecoder(object_pairs_hook=list)
    found, i = [], text.find("[")
    while i >= 0:
        try:
            items, end = decoder.raw_decode(text, i)
        except (ValueError, RecursionError):  # prose in brackets, broken or absurdly nested JSON
            items, end = None, i + 1
        pairs = [pair for item in items if isinstance(item, list) for pair in item
                 if isinstance(pair, tuple) and pair[0] in ("box_2d", "bbox_2d")
                 ] if isinstance(items, list) else []
        found += pairs
        i = text.find("[", end if pairs else i + 1)  # no boxes: look inside it
    boxes = []
    for k, b in found:
        if not (isinstance(b, list) and len(b) == 4
                and all(isinstance(v, (int, float)) and -1e6 < v < 1e6 for v in b)):
            continue
        if k == "bbox_2d":
            b = [b[1], b[0], b[3], b[2]]
        y0, y1 = sorted(min(max(v, 0), 1000) for v in (b[0], b[2]))
        x0, x1 = sorted(min(max(v, 0), 1000) for v in (b[1], b[3]))
        x, y = round(x0 * width / 1000), round(y0 * height / 1000)
        w, h = round(x1 * width / 1000) - x, round(y1 * height / 1000) - y
        if w >= 2 and h >= 2 and (x, y, w, h) not in boxes:
            boxes.append((x, y, w, h))
    return boxes


def _union(boxes: list[Rect]) -> Rect:
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0


def _iou(a: Rect, b: Rect) -> float:
    iw = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    ih = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    inter = max(iw, 0) * max(ih, 0)
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


def _apart(last: Rect, b: Rect, gaps: int, follow: bool) -> float:
    """How far box `b` is from `last`, a track's last box `gaps` steps ago,
    as a score to minimise: inf when `b` cannot continue the track. With
    `follow`, the distance of the centers in box sizes; without, the overlap
    (negated)."""
    if not follow:
        iou = _iou(last, b)
        return -iou if iou >= LINK_IOU else math.inf
    lw, lh, bw, bh = (max(v, 1) for v in (last[2], last[3], b[2], b[3]))
    if max(bw / lw, lw / bw, bh / lh, lh / bh) > LINK_SIZE:
        return math.inf
    d = math.hypot(b[0] + bw / 2 - last[0] - lw / 2, b[1] + bh / 2 - last[1] - lh / 2)
    return d / max(lw, lh) if d <= LINK_DIST * gaps * max(lw, lh) else math.inf


def merge_detections(samples: list[tuple[float, list[Rect]]], step: float, duration: float,
                     width: int, height: int, follow: bool = True,
                     moving: bool = False, patience: int = 1, grow: float = MARGIN,
                     reach: int | None = None) -> list[tuple]:
    """Turn the boxes found at each sample time into fixed areas: a box joins
    the track whose last box it is nearest to, the nearest pairs first (with
    `follow`: within LINK_DIST box sizes a step since that box, up to
    `reach` steps, so a face that runs stays one track; without: overlapping
    it), a track survives `patience` samples
    without its object (models miss things now and then) and ends at the
    next one in a row, and
    one that moves too far for a single rectangle is split; with `follow`
    the next piece starts at the last box of the one before, so the object
    is covered on its way between them. Each area covers its track's boxes
    plus a margin of `grow` times their size on every side, from half a
    step before its first sample to half a step after its last (the end of
    the video, if it is in the last sample): (rect, (start, end)). With
    `moving`, a track is never split, and comes with its keys, (t, x, y, w,
    h) per box plus the margin, to move with its object: (rect, (start,
    end), keys), no keys for a track of one box."""
    def margin(b: Rect) -> Rect:
        x, y, w, h = b
        mx, my = round(w * grow), round(h * grow)
        x0, y0 = max(x - mx, 0), max(y - my, 0)
        return x0, y0, min(x + w + mx, width) - x0, min(y + h + my, height) - y0

    # tracks: {"boxes": [...], "times": [...], "first": t, "last": t, "missed": n}
    done, open_ = [], []
    for t, boxes in sorted(samples):
        # Every track and box that can go together, the nearest pairs first
        pairs = sorted((d, i, j) for i, tr in enumerate(open_) for j, b in enumerate(boxes)
                       if (d := _apart(tr["boxes"][-1], b,
                                       min(tr.get("missed", 0) + 1, reach or math.inf), follow))
                       < math.inf)
        match = {}  # track -> box
        for _, i, j in pairs:
            if i not in match and j not in match.values():
                match[i] = j
        still_open = []
        for i, tr in enumerate(open_):
            if i not in match:
                tr["missed"] = tr.get("missed", 0) + 1
                (done if tr["missed"] > patience else still_open).append(tr)
                continue
            best = boxes[match[i]]
            if not moving:  # only a still area has to stay small; the union is quadratic over a track
                grown = tr["boxes"] + [best]
                _, _, uw, uh = _union(grown)
            if not moving and uw * uh > MAX_GROWTH * sum(b[2] * b[3] for b in grown) / len(grown):
                done.append(tr)
                still_open.append({"boxes": [tr["boxes"][-1], best], "times": [tr["last"], t],
                                   "first": tr["last"], "last": t} if follow else
                                  {"boxes": [best], "times": [t], "first": t, "last": t})
            else:
                tr["boxes"].append(best)
                tr["last"], tr["missed"] = t, 0
                tr["times"].append(t)
                still_open.append(tr)
        open_ = still_open + [{"boxes": [b], "times": [t], "first": t, "last": t}
                              for j, b in enumerate(boxes) if j not in match.values()]
    areas = []
    last = max((t for t, _ in samples), default=0.0)
    for tr in done + open_:
        rect = margin(_union(tr["boxes"]))
        # No sample comes after the last one, though up to a step is left of the video
        end = (duration if tr["last"] == last and last + step >= duration - 1e-6
               else tr["last"] + step / 2)
        rng = (max(tr["first"] - step / 2, 0.0), min(end, duration))
        if moving:
            keys = [(t, *margin(b)) for t, b in zip(tr["times"], tr["boxes"])]
            areas.append((rect, rng, keys if len(keys) > 1 else []))
        else:
            areas.append((rect, rng))
    return areas


def _down(a: np.ndarray, f: int) -> np.ndarray:
    """`a` averaged over f×f blocks."""
    if f == 1:
        return a
    h, w = a.shape[0] // f * f, a.shape[1] // f * f
    return a[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _best(area: np.ndarray, tpl: np.ndarray) -> tuple[int, int] | None:
    """Where in `area` the spot most like `tpl` starts (least squared
    difference), or None if `area` is smaller than it."""
    th, tw = tpl.shape
    if area.shape[0] < th or area.shape[1] < tw:
        return None
    windows = np.lib.stride_tricks.sliding_window_view(area, (th, tw))
    dy, dx = np.unravel_index(np.argmin(((windows - tpl) ** 2).sum(axis=(2, 3))),
                              windows.shape[:2])
    return int(dx), int(dy)


class _Tracker:
    """Follow one object from frame to frame by how it looked in the frame
    before: first near where it was, on crops averaged down so its box is
    about TRACK_PX wide, then within a block of that, on crops averaged down
    4 times less (at full resolution for a box up to about 8 × TRACK_PX)."""

    def __init__(self, gray: np.ndarray, box):
        x, y, w, h = box
        self.cx, self.cy = x + w / 2, y + h / 2
        self.f = max(1, round(max(w, h) / TRACK_PX))  # averaging factor
        # And of the second look: at full resolution, the time it takes grows
        # with the fourth power of the size, 0.5 s a frame for a 360 px face
        self.g = max(1, self.f // 4)
        self.w, self.h = max(4, round(w / self.f)) * self.f, max(4, round(h / self.f)) * self.f
        # How far it may move from one frame to the next: a box, in scaled px
        self.reach = max(4, self.w // self.f, self.h // self.f)
        self._look(gray)

    def _crop(self, gray: np.ndarray, w: int, h: int):
        """The w×h crop around the center, moved inside the frame if it
        sticks out, and its top left corner."""
        w, h = min(w, gray.shape[1]), min(h, gray.shape[0])
        x0 = int(min(max(round(self.cx - w / 2), 0), gray.shape[1] - w))
        y0 = int(min(max(round(self.cy - h / 2), 0), gray.shape[0] - h))
        return gray[y0:y0 + h, x0:x0 + w].astype(np.float32), x0, y0

    def _look(self, gray: np.ndarray):
        """Remember how the object looks now."""
        crop = self._crop(gray, self.w, self.h)[0]
        self.th, self.tw = crop.shape
        self.fine, self.coarse = _down(crop, self.g), _down(crop, self.f)

    def step(self, gray: np.ndarray) -> tuple[float, float]:
        """The object's center in the next frame."""
        f, g, th, tw = self.f, self.g, self.th, self.tw
        area, x0, y0 = self._crop(gray, tw + 2 * self.reach * f, th + 2 * self.reach * f)
        if (at := _best(_down(area, f), self.coarse)) is not None:
            self.cx, self.cy = x0 + at[0] * f + tw / 2, y0 + at[1] * f + th / 2
        if f > g:
            area, x0, y0 = self._crop(gray, tw + 2 * f, th + 2 * f)
            if (at := _best(_down(area, g), self.fine)) is not None:
                self.cx, self.cy = x0 + at[0] * g + tw / 2, y0 + at[1] * g + th / 2
        self._look(gray)
        return self.cx, self.cy


def simplify_keys(keys: list[tuple], tol: float) -> list[tuple]:
    """The keys without those a straight line between their neighbours
    passes within `tol` px of (Ramer-Douglas-Peucker); the first and last stay."""
    k = np.asarray(keys, float)
    keep, todo = {0, len(keys) - 1}, [(0, len(keys) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        ta, tb = k[a, 0], k[b, 0]
        f = (k[a + 1:b, 0] - ta) / (tb - ta) if tb > ta else np.zeros(b - a - 1)
        d = np.abs(k[a + 1:b, 1:] - (k[a, 1:] + (k[b, 1:] - k[a, 1:]) * f[:, None])).max(axis=1)
        at = a + 1 + int(d.argmax())  # the first of the worst, as the plain loop took
        if d[at - a - 1] > tol:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [keys[i] for i in sorted(keep)]


def track_keys(frames, tracks: list[list[tuple]], fps: float, reach: float) -> list[list[tuple]]:
    """Follow each track's object at every frame of `frames`, (t, gray
    array) in time order. A track's keys (t, x, y, w, h) are where the model
    saw it; between two keys the object is followed from the first, and the
    gap left at the second is closed little by little along the way, so the
    path meets every key. It is followed `reach` s before the first key and
    after the last too. Returns each track's keys at every frame, sizes in a
    straight line between the model's, less those a straight line can do
    without."""
    pad = 0.5 / fps
    recent: deque | None = None  # for following backwards; made at the first frame
    paths = [[] for _ in tracks]  # (t, cx, cy)
    state = [None] * len(tracks)  # None: not started; "done"; or the follow under way

    def center(k):
        return k[1] + k[3] / 2, k[2] + k[4] / 2

    for t, gray in frames:
        if recent is None:
            # shortcut: at most ~200 MB of frames, as FrameReader keeps, so a long step at high
            # resolution follows back only part of the reach; upgrade by keeping scaled-down frames
            recent = deque(maxlen=max(2, min(int(reach * fps) + 2, int(200e6 // gray.nbytes))))
        recent.append((t, gray))
        for i, keys in enumerate(tracks):
            st = state[i]
            if st == "done":
                continue
            if st is None:
                if t < keys[0][0] - pad:
                    continue
                back = _Tracker(gray, keys[0][1:])
                before = [(bt, *back.step(bg)) for bt, bg in reversed(list(recent)[:-1])
                          if bt >= keys[0][0] - reach - pad]
                paths[i] = before[::-1] + [(keys[0][0], *center(keys[0]))]
                state[i] = {"tr": _Tracker(gray, keys[0][1:]), "seg": 0, "run": []}
                continue
            cx, cy = st["tr"].step(gray)
            j = st["seg"]
            if j + 1 < len(keys):
                t0, t1 = keys[j][0], keys[j + 1][0]
                if t < t1 - pad:
                    st["run"].append((t, cx, cy))
                    continue
                # The next key: close the gap along the way since the last one;
                # one missed by more than its size means something else was
                # followed (the background, as the camera turned): a straight line
                kx, ky = center(keys[j + 1])
                ex, ey = kx - cx, ky - cy
                if math.hypot(ex, ey) > max(keys[j + 1][3], keys[j + 1][4]):
                    st["run"] = []
                for rt, rx, ry in st["run"]:
                    f = (rt - t0) / (t1 - t0) if t1 > t0 else 1.0
                    paths[i].append((rt, rx + ex * f, ry + ey * f))
                paths[i].append((t1, kx, ky))
                st.update(tr=_Tracker(gray, keys[j + 1][1:]), seg=j + 1, run=[])
            elif t <= keys[-1][0] + reach + pad:
                paths[i].append((t, cx, cy))
            else:
                state[i] = "done"
    out = []
    for i, keys in enumerate(tracks):
        st = state[i]
        if isinstance(st, dict):  # the frames ended before its next key
            paths[i] += st["run"]
        sizes = Area(keys=[(k[0], 0, 0, k[3], k[4]) for k in keys])
        boxes = []
        for t, cx, cy in paths[i] or [(k[0], *center(k)) for k in keys]:
            _, _, w, h = sizes.rect_at(t)
            boxes.append((t, round(cx - w / 2), round(cy - h / 2), w, h))
        out.append(simplify_keys(boxes, TRACK_TOL))
    return out


def _gray_frames(video: Path, info: "VideoInfo", start: float, end: float,
                 cancel: threading.Event, progress):
    """Every frame from `start` to `end` s, as (t, gray array), upright."""
    reader = FrameReader(video, info)
    try:
        n = max(1, round((end - start) * info.fps))
        for k in range(n + 1):
            if cancel.is_set():
                return
            got = reader.gray(start + k / info.fps)
            if got is None:
                return
            yield got[1], got[0]
            progress(min(100.0, (k + 1) / (n + 1) * 100))
    finally:
        reader.close()


def scan_times(duration: float, step: float) -> list[float]:
    """The times of the frames a scan asks about: one every `step` s."""
    return [i * step for i in range(max(1, math.ceil(duration / step)))]


def scan_video(video: Path, info: "VideoInfo", prompt: str, s: dict, times: list[float],
               step: float | None, cancel: threading.Event, progress,
               found=None) -> list[tuple[Rect, tuple[float, float] | None, list]]:
    """Ask the model in the settings `s` about the frames at `times` and turn
    its boxes into areas, each with its time range (None when `step` is None:
    one frame, so always on). Stops early once `cancel` is set; `progress`
    gets the percentage done, and `found`, if given, the time and boxes of
    each frame as its answer comes. With moving areas and tracking on, each
    moving area is then followed frame by frame between the frames asked about."""
    workers = int(s.get("workers") or AI_WORKERS)
    moving = step is not None and s.get("moving", AI_DEFAULTS["moving"]) == "on"
    track = moving and s.get("track", AI_DEFAULTS["track"]) == "on"
    share = 90.0 if track else 100.0  # of the progress, for the model's part
    samples = []
    reader = FrameReader(video, info)
    try:
        with ThreadPoolExecutor(workers) as pool:
            # A batch at a time, so only a few decoded frames are held
            for i in range(0, len(times), workers):
                if cancel.is_set():
                    break
                frames = [f for t in times[i:i + workers] if (f := reader.get(t))]
                jobs = {pool.submit(detect, img, prompt, s): t for img, t in frames}
                # Each answer moves the bar: a server that answers one request at
                # a time (Ollama by default) takes a whole batch's time otherwise
                for k, job in enumerate(as_completed(jobs), start=1):
                    if found:
                        found(jobs[job], job.result())
                    progress(min(share, (i + k) / len(times) * share))
                samples += [(t, job.result()) for job, t in jobs.items()]
                progress(min(share, (i + workers) / len(times) * share))
    finally:
        reader.close()
    areas = merge_detections(samples, step or 1.0, info.duration, info.width, info.height,
                             follow=s.get("follow", AI_DEFAULTS["follow"]) == "on",
                             moving=moving)
    todo = [i for i, a in enumerate(areas) if moving and a[2]] if track else []
    if todo and not cancel.is_set():
        start = min(areas[i][1][0] for i in todo)
        end = max(areas[i][1][1] for i in todo)
        frames = _gray_frames(video, info, start, end, cancel,
                              lambda pct: progress(share + pct * (100 - share) / 100))
        tracked = track_keys(frames, [areas[i][2] for i in todo], info.fps, step / 2)
        for i, keys in zip(todo, tracked):
            areas[i] = (areas[i][0], areas[i][1], keys)
    # (rect, time range, keys): no keys for a still area
    return [(a[0], None if step is None else a[1], a[2] if moving else []) for a in areas]


# Face detection: a model on this PC, at every frame ----------------------------

# Name -> (file, where it is downloaded from on first use, its SHA-256).
# YuNet-n (BSD-3-Clause) finds more small faces than YuNet: 0.811 against
# 0.750 on the hard part of WIDER FACE, about 5% more faces on a basketball
# video, with a few more boxes on what is not a face. YuNet is OpenCV's
# (its 2023mar file) with any input size, as onnxruntime needs: the same
# faces, to the pixel. YOLOv9t-face is MIT.
FACE_MODELS = {
    "YuNet-n": ("yunet_n_dynamic.onnx",
                ("https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/"
                 "02246e79b1e976c83d1e135a85e0628120c93769/onnx/yunet_n_dynamic.onnx"),
                "104ee26c71d5c270ce79a6b3dced91c91013260d29a6bf18f9296c5b8c4c2b12"),
    "YuNet": ("yunet_s_dynamic.onnx",
              ("https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/"
               "02246e79b1e976c83d1e135a85e0628120c93769/onnx/yunet_s_dynamic.onnx"),
              "daede24002cc8590f457998cc5e6c9e8b82f45f6bd969506a8913cd4ed10a2d3"),
    "YOLOv9t-face": ("yolov9t-face-lindevs.onnx",
                     ("https://github.com/lindevs/yolov9-face/releases/download/1.0.0/"
                      "yolov9t-face-lindevs.onnx"),
                     "7766f85cecd7045a1b64cf3a89d94819c62cc5ff24b782b86bb0dec4f9e31964"),
}
# SFace (Apache-2.0), from OpenCV's model zoo: turns a face into 128 numbers
# that are close for the same person, to leave someone uncovered by their photos
SFACE_MODEL = "face_recognition_sface"
SFACE_MODELS = {
    SFACE_MODEL: ("face_recognition_sface_2021dec.onnx",
                  ("https://github.com/opencv/opencv_zoo/raw/main/"
                   "models/face_recognition_sface/face_recognition_sface_2021dec.onnx"),
                  "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
# At least this cosine: the same person. Above OpenCV's own 0.363, since taking
# someone else for them leaves a face uncovered
SFACE_COSINE = 0.40
FACE_RATE = 30  # frames looked at a second, at most
FACE_PX = 1920  # longest side a frame is looked at with: a 4K frame at 1080p
# The least score of a face (0 to 1) of each model, unless changed in the
# Face detection window: YuNet-n at 0.6 put boxes on windows and shirts of a
# basketball video, at 0.75 fewer and still on every face, at 0.85 it missed
# faces; 0.65, between them, chosen on that video's frames with Find in this
# frame; YuNet and YOLO keep their authors' defaults
FACE_SCORES = {"YuNet-n": 0.65, "YuNet": 0.6, "YOLOv9t-face": 0.5}
YOLO_PX = 640  # the YOLO model's input: a square this wide, no other size
TILE_OVERLAP = 96  # px, so a face on the edge of a tile is whole in the next
FACE_PATIENCE = 1.0  # s a face may go unseen (in profile, behind an arm) and stay one area
FACE_SHARE = 90.0  # of the progress, for looking at the frames; then the faces missed
# A face found goes on in its area within LINK_DIST box sizes a step since
# its last box, up to the steps in FACE_REACH s: at 30 steps a second, a face
# missed for a while could otherwise take over another far away
FACE_REACH = 1 / 6
FACE_SCALE = 1.2  # each face's box is made this many times as large, around its center
# AI > Text detection, with the face detection's machinery: PaddleOCR's
# PP-OCRv3 detector (Apache-2.0), as OpenCV's model zoo publishes it. It
# boxes writing of any kind, a shop sign as much as a name: documents and
# screens well, numbers on shirts poorly
TEXT_MODEL = "PP-OCRv3"
TEXT_MODELS = {TEXT_MODEL: (
    "text_detection_en_ppocrv3_2023may.onnx",
    ("https://huggingface.co/opencv/text_detection_ppocr/resolve/"
     "c299e81aedeaf5d4f741fccccea491fb32db005f/text_detection_en_ppocrv3_2023may.onnx"),
    "03f550c6b406fda8bf54bd8327815f6c7e2edd98cea02348c93d879254366587")}
TEXT_SCORE = 0.6  # the least score of a piece of text, PaddleOCR's own
# PaddleOCR's normalization, on the frame as OpenCV gives it (BGR)
TEXT_MEAN, TEXT_STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
# AI > Object detection, with the same machinery: Megvii's YOLOX, trained on
# COCO's 80 kinds of object (Apache-2.0), as OpenCV's model zoo publishes it
OBJECT_MODEL = "YOLOX"
OBJECT_MODELS = {OBJECT_MODEL: (
    "object_detection_yolox_2022nov.onnx",
    ("https://huggingface.co/opencv/object_detection_yolox/resolve/"
     "78c368f74ce73ee28fc7a1be418a598c71b58b52/object_detection_yolox_2022nov.onnx"),
    "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063")}
OBJECT_SCORE = 0.35  # the least score of an object, the model zoo's own
# COCO's 80 kinds of object, in the order of YOLOX's classes
OBJECT_CLASSES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush")
# Groups of them, which --objects and the settings of blurbox 0.5 name:
# whole people; cars, motorbikes, buses, trucks; TVs (monitors too),
# laptops, phones
OBJECT_KINDS = {"people": ("person",), "vehicles": ("car", "motorcycle", "bus", "truck"),
                "screens": ("tv", "laptop", "cell phone")}


def object_classes(names) -> tuple[str, ...]:
    """The kinds of object `names` stand for (OBJECT_CLASSES' names or
    OBJECT_KINDS' groups), in OBJECT_CLASSES' order; others left out."""
    given = {c for n in names for c in OBJECT_KINDS.get(n, (n,))}
    return tuple(c for c in OBJECT_CLASSES if c in given)
# AI > Plate detection, with the same machinery: tinylens' number plate
# detector, a D-FINE nano (Apache-2.0) trained on the plates in Open Images'
# photos from all over the world (CC BY). On the CPU only: onnxruntime-
# directml 1.24 cannot load it, and OpenCV runs it about as fast as YOLOX
PLATE_MODEL = "tinylens"
PLATE_MODELS = {PLATE_MODEL: (
    "license_plate_detector_small.onnx",
    ("https://huggingface.co/tinylens/license-plate-detector-small/resolve/"
     "1b6f82f3be16c1fa1214576807721202275357e7/onnx/model.onnx"),
    "c30c931be34b0ac05ef02595030b6a5a2877a8adecb7c062a703457e2145a2f0")}
PLATE_SCORE = 0.4  # the least score of a plate, the model card's
PLATE_PX = 640  # the model's input: the frame squashed into a square this wide


def face_step(fps: float) -> float:
    """The time between the frames looked at: every frame, or every second,
    third... so as to look at no more than about FACE_RATE a second."""
    return max(1, round(fps / FACE_RATE)) / fps


def tile_starts(n: int, tile: int) -> list[int]:
    """Where tiles `tile` px long start, to cover `n` px overlapping by at
    least TILE_OVERLAP."""
    if n <= tile:
        return [0]
    k = math.ceil((n - tile) / (tile - TILE_OVERLAP)) + 1
    return [round(i * (n - tile) / (k - 1)) for i in range(k)]


def face_model(name: str) -> Path:
    """The file of face model `name`, or of the text, object or plate model:
    the copy kept in the settings folder, downloaded the first time and
    checked against its SHA-256."""
    file, url, sha = {**FACE_MODELS, **SFACE_MODELS, **TEXT_MODELS, **OBJECT_MODELS,
                      **PLATE_MODELS}[name]
    path = config_dir() / "models" / file
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        if hashlib.sha256(part.read_bytes()).hexdigest() != sha:
            raise ValueError(f"The {name} model downloaded from {url} is not the one expected "
                             "(its SHA-256 differs): try again later.")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


GPU_NAMES = {"DmlExecutionProvider": "DirectML", "CUDAExecutionProvider": "CUDA"}


@functools.cache
def gpu_runtime() -> str | None:
    """The onnxruntime provider that runs models on the graphics card, if
    blurbox[gpu] is installed and finds one: DirectML or CUDA."""
    try:
        import onnxruntime
    except ImportError:
        return None
    have = onnxruntime.get_available_providers()
    return next((p for p in GPU_NAMES if p in have), None)


def _gpu_run(path: str, say):
    """A function running the model at `path` on the graphics card: input
    array -> outputs by name. None if it cannot, after telling `say` why."""
    if (provider := gpu_runtime()) is None:
        say("On the CPU: blurbox does not use the graphics card of a Mac."
            if sys.platform == "darwin" else
            "On the CPU: blurbox[gpu], which runs face, text and object detection on the "
            "graphics card, is not installed.")
        return None
    import onnxruntime as ort
    try:
        if provider == "CUDAExecutionProvider" and hasattr(ort, "preload_dlls"):
            ort.preload_dlls()  # CUDA's libraries, installed by pip
        so = ort.SessionOptions()
        so.enable_mem_pattern = False  # DirectML wants these two
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # TF32, CUDA's default on recent cards, moved YOLO's boxes by up to 6 px
        opts = {"use_tf32": "0"} if provider == "CUDAExecutionProvider" else {}

        def session():
            return ort.InferenceSession(path, so, providers=[(provider, opts)] + [
                "CPUExecutionProvider"] * (provider != "CPUExecutionProvider"))
        first = session()
    except Exception as e:  # a driver or a card that will not: the CPU will
        say(f"On the CPU: the graphics card could not be used ({e}).")
        return None
    outputs = [o.name for o in first.get_outputs()]
    feed = first.get_inputs()[0].name
    # A session per input size: DirectML runs fast only the size a session
    # first saw (YuNet's look at a third of the frame was 5 times slower)
    sessions = {}

    def run(blob):
        if blob.shape not in sessions:
            sessions[blob.shape] = session() if sessions else first
        return dict(zip(outputs, sessions[blob.shape].run(None, {feed: blob})))
    return run


def face_finder(name: str, score: float | None = None, gpu: bool = False,
                say=lambda note: None, kinds: tuple[str, ...] = ("person",)):
    """A function giving the faces (x, y, w, h) in a frame, a BGR array, as
    face model `name` sees them, the pieces of text if `name` is TEXT_MODEL,
    the objects of `kinds` (as object_classes takes them) if OBJECT_MODEL, the number plates
    if PLATE_MODEL: those of at least `score` (by default the model's own,
    FACE_SCORES, TEXT_SCORE, OBJECT_SCORE or PLATE_SCORE). With `gpu`, on the
    graphics card if blurbox[gpu] finds one, else on the CPU, telling `say`
    why; plates always on the CPU."""
    least = ({**FACE_SCORES, TEXT_MODEL: TEXT_SCORE, OBJECT_MODEL: OBJECT_SCORE,
              PLATE_MODEL: PLATE_SCORE}[name] if score is None else score)
    import cv2  # not at the top: only detection needs OpenCV, which takes a while to load
    # OpenCV 5 warns at each start that YuNet's network takes no target
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    path = str(face_model(name))
    run = _gpu_run(path, say) if gpu and name != PLATE_MODEL else None

    def scaled(bgr, f):
        h, w = bgr.shape[:2]
        return bgr if f == 1 else cv2.resize(bgr, (max(1, round(w * f)), max(1, round(h * f))),
                                             interpolation=cv2.INTER_AREA)

    if name == TEXT_MODEL:
        if run:
            def text_map(blob):
                return next(iter(run(blob).values()))
        else:
            net = cv2.dnn.readNetFromONNX(path)

            def text_map(blob):
                net.setInput(blob)
                return net.forward()

        def find(bgr):
            """Each piece of text, decoded from the model's map of how likely
            each pixel is text, as PaddleOCR's DB post-processing does."""
            f = min(1.0, FACE_PX / max(bgr.shape[:2]))
            img = scaled(bgr, f)
            h, w = img.shape[:2]
            pad = np.zeros((-(-h // 32) * 32, -(-w // 32) * 32, 3), np.float32)
            pad[:h, :w] = (img.astype(np.float32) / 255 - TEXT_MEAN) / TEXT_STD
            prob = text_map(pad.transpose(2, 0, 1)[None]).reshape(pad.shape[:2])[:h, :w]
            boxes = []
            for c in cv2.findContours((prob > 0.3).astype(np.uint8), cv2.RETR_LIST,
                                      cv2.CHAIN_APPROX_SIMPLE)[0]:
                x, y, bw, bh = cv2.boundingRect(c)
                if min(bw, bh) < 3:
                    continue
                inside = np.zeros((bh, bw), np.uint8)
                cv2.fillPoly(inside, [c - (x, y)], 1)
                if cv2.mean(prob[y:y + bh, x:x + bw], mask=inside)[0] < least:
                    continue
                _, (rw, rh), _ = cv2.minAreaRect(c)
                d = rw * rh / (rw + rh)  # PaddleOCR's unclip at its ratio, 2: the map is tight
                boxes.append(tuple(round(v / f) for v in (x - d, y - d, bw + 2 * d, bh + 2 * d)))
            return boxes
    elif name == OBJECT_MODEL:
        if run:
            def forward(blob):
                return run(blob)["output"]
        else:
            net = cv2.dnn.readNetFromONNX(path)

            def forward(blob):
                net.setInput(blob)
                return net.forward()
        wanted = [OBJECT_CLASSES.index(c) for c in object_classes(kinds)]
        cells = []  # of each output row: its cell's column and row, and their size
        for s in (8, 16, 32):
            row, col = np.divmod(np.arange((YOLO_PX // s) ** 2), YOLO_PX // s)
            cells.append(np.stack([col, row, np.full(row.size, s)], axis=1))
        cells = np.concatenate(cells).astype(np.float32)

        def find(bgr):
            """Each object of the kinds wanted, decoded as the model zoo's
            YOLOX does: the frame fit into the model's square, padded gray."""
            f = min(YOLO_PX / bgr.shape[0], YOLO_PX / bgr.shape[1])
            h, w = int(bgr.shape[0] * f), int(bgr.shape[1] * f)
            square = np.full((YOLO_PX, YOLO_PX, 3), 114, np.float32)
            square[:h, :w] = cv2.resize(bgr, (w, h), interpolation=cv2.INTER_LINEAR)
            out = forward(square.transpose(2, 0, 1)[None])[0]
            xy = (out[:, :2] + cells[:, :2]) * cells[:, 2:]
            wh = np.exp(out[:, 2:4]) * cells[:, 2:]
            scores = out[:, 4:5] * out[:, 5:]  # the object's times each class's
            cls, best = scores.argmax(axis=1), scores.max(axis=1)
            keep = np.flatnonzero((best >= least) & np.isin(cls, wanted))
            boxes = (np.concatenate([xy - wh / 2, wh], axis=1)[keep] / f).tolist()
            # Each class on its own: a laptop on a person's knees stays
            k = cv2.dnn.NMSBoxesBatched(boxes, best[keep].tolist(), cls[keep].tolist(),
                                        least, 0.5)
            return [tuple(round(v) for v in boxes[i]) for i in np.array(k).flatten()]
    elif name == PLATE_MODEL:
        net = cv2.dnn.readNetFromONNX(path)
        outputs = net.getUnconnectedOutLayersNames()

        def find(bgr):
            """Each plate, decoded as the model's card does: the frame squashed
            into the model's square, RGB, each box's center and size a share
            of the frame's."""
            h, w = bgr.shape[:2]
            square = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), (PLATE_PX, PLATE_PX),
                                interpolation=cv2.INTER_LINEAR)
            net.setInput((square.astype(np.float32) / 255).transpose(2, 0, 1)[None],
                         "pixel_values")
            out = dict(zip(outputs, net.forward(outputs)))
            scores, keep = out["scores"][0, :, 0], out["scores"][0, :, 0] >= least
            boxes = [[(cx - bw / 2) * w, (cy - bh / 2) * h, bw * w, bh * h]
                     for cx, cy, bw, bh in out["boxes"][0][keep].tolist()]
            # The model rarely gives a plate two boxes; when it does, one stays
            k = cv2.dnn.NMSBoxes(boxes, scores[keep].tolist(), least, 0.5)
            return [tuple(round(v) for v in boxes[i]) for i in np.array(k).flatten()]
    elif name.startswith("YuNet") and run:
        def detect(img) -> list:
            """(x, y, w, h) of each face, decoded as OpenCV's FaceDetectorYN does."""
            h, w = img.shape[:2]
            pad = np.zeros((-(-h // 32) * 32, -(-w // 32) * 32, 3), np.float32)
            pad[:h, :w] = img
            out = run(pad.transpose(2, 0, 1)[None])
            boxes, scores = [], []
            for s in (8, 16, 32):  # each output's cells are s px apart
                sc = np.sqrt(np.clip(out[f"cls_{s}"][0, :, 0], 0, 1)
                             * np.clip(out[f"obj_{s}"][0, :, 0], 0, 1))
                i = np.flatnonzero(sc >= least)
                b = out[f"bbox_{s}"][0, i]
                row, col = np.divmod(i, pad.shape[1] // s)
                bw, bh = np.exp(b[:, 2]) * s, np.exp(b[:, 3]) * s
                boxes += np.stack([(col + b[:, 0]) * s - bw / 2, (row + b[:, 1]) * s - bh / 2,
                                   bw, bh], axis=1).tolist()
                scores += sc[i].tolist()
            keep = cv2.dnn.NMSBoxes(boxes, scores, least, 0.3, top_k=5000)
            return [boxes[k] for k in np.array(keep).flatten()]
    elif name.startswith("YuNet"):
        net = cv2.FaceDetectorYN.create(path, "", (320, 320), least, 0.3, 5000)

        def detect(img) -> list:
            net.setInputSize((img.shape[1], img.shape[0]))
            faces = net.detect(img)[1]
            return [] if faces is None else [row[:4] for row in faces]

    if name.startswith("YuNet"):
        def find(bgr):
            # YuNet knows faces of about 10 to 300 px: a second look at a
            # third of the size finds the larger ones
            f = min(1.0, FACE_PX / max(bgr.shape[:2]))
            boxes = []
            for g in (f, f / 3):
                for b in [tuple(round(v / g) for v in row) for row in detect(scaled(bgr, g))]:
                    if b[2] > 0 and b[3] > 0 and all(_iou(b, o) < 0.3 for o in boxes):
                        boxes.append(b)
            return boxes
    elif name == "YOLOv9t-face":
        if run:
            def forward(blob):
                return run(blob)["output0"]
        else:
            net = cv2.dnn.readNetFromONNX(path)

            def forward(blob):
                net.setInput(blob)
                return net.forward()

        def look(img) -> list[tuple]:
            """(x, y, w, h, score) of each face in `img`, letterboxed into the model's square."""
            h, w = img.shape[:2]
            side = max(h, w)
            square = np.zeros((side, side, 3), np.uint8)
            square[:h, :w] = img
            blob = cv2.dnn.blobFromImage(square, 1 / 255, (YOLO_PX, YOLO_PX), swapRB=True)
            out = forward(blob)[0].T  # a row a guess: center x, center y, w, h, score
            k = side / YOLO_PX
            return [((cx - bw / 2) * k, (cy - bh / 2) * k, bw * k, bh * k, sc)
                    for cx, cy, bw, bh, sc in out[out[:, 4] >= least]]

        def find(bgr):
            # The model sees a 640 px square, where a small face is lost: so
            # it looks at tiles of the frame at full size too
            f = min(1.0, FACE_PX / max(bgr.shape[:2]))
            img = scaled(bgr, f)
            h, w = img.shape[:2]
            found = look(img)
            if max(h, w) > YOLO_PX:
                for y0 in tile_starts(h, YOLO_PX):
                    for x0 in tile_starts(w, YOLO_PX):
                        found += [(x + x0, y + y0, bw, bh, s) for x, y, bw, bh, s
                                  in look(img[y0:y0 + YOLO_PX, x0:x0 + YOLO_PX])]
            boxes = [[float(v) for v in c[:4]] for c in found]
            keep = cv2.dnn.NMSBoxes(boxes, [float(c[4]) for c in found], least, 0.4)
            return [tuple(round(v / f) for v in boxes[i]) for i in np.array(keep).flatten()]

    def faces(bgr) -> list[Rect]:
        h, w = bgr.shape[:2]
        return [r for b in find(bgr) if (r := Area(*b).clipped(w, h))]
    return faces


def face_choices() -> tuple[str, str, float, dict[str, float]]:
    """Where AI > Face detection was left, each checked: the model, the
    effect, the box size and the least score of each model."""
    s = load_settings()
    scores = {n: v if isinstance(v := s["face_scores"].get(n), float) and 0 < v < 1 else d
              for n, d in FACE_SCORES.items()}
    return (s["face_model"] if s["face_model"] in FACE_MODELS else next(iter(FACE_MODELS)),
            s["face_effect"] if s["face_effect"] in MODES else "blur",
            s["face_box_size"] if 1 <= s["face_box_size"] <= 3 else FACE_SCALE, scores)


def text_choices() -> tuple[str, float, float]:
    """Where AI > Text detection was left, each checked: the effect, the box
    size and the least score."""
    s = load_settings()
    return (s["text_effect"] if s["text_effect"] in MODES else "blur",
            s["text_box_size"] if 1 <= s["text_box_size"] <= 3 else FACE_SCALE,
            s["text_score"] if 0 < s["text_score"] < 1 else TEXT_SCORE)


def object_choices() -> tuple[tuple[str, ...], str, float, float]:
    """Where AI > Object detection was left, each checked: the kinds of
    object (in OBJECT_CLASSES' order; blurbox 0.5's groups become theirs),
    the effect, the box size and the least score."""
    s = load_settings()
    return (object_classes(s["object_kinds"]) or ("person",),
            s["object_effect"] if s["object_effect"] in MODES else "blur",
            s["object_box_size"] if 1 <= s["object_box_size"] <= 3 else FACE_SCALE,
            s["object_score"] if 0 < s["object_score"] < 1 else OBJECT_SCORE)


def plate_choices() -> tuple[str, float, float]:
    """Where AI > Plate detection was left, each checked: the effect, the box
    size and the least score."""
    s = load_settings()
    return (s["plate_effect"] if s["plate_effect"] in MODES else "blur",
            s["plate_box_size"] if 1 <= s["plate_box_size"] <= 3 else FACE_SCALE,
            s["plate_score"] if 0 < s["plate_score"] < 1 else PLATE_SCORE)


def detected_boxes(detect, bgr: np.ndarray, scale: float, width: int, height: int) -> list[Rect]:
    """What `detect` (face_finder) finds in the frame `bgr`, each box made
    `scale` times as large around its center, and kept inside the frame."""
    return [r for x, y, w, h in detect(bgr)
            if (r := Area(round(x + w * (1 - scale) / 2), round(y + h * (1 - scale) / 2),
                          round(w * scale), round(h * scale)).clipped(width, height))]


def _in_areas(box: Rect, areas: tuple[Area, ...], t: float, pad: float = 0.0) -> bool:
    """Whether the center of `box` is in one of `areas` where that area is at
    time `t`: someone else who passes there at another time is not in it."""
    x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
    return any(a.active(t, pad) and (a.full or (r[0] <= x <= r[0] + r[2]
                                                and r[1] <= y <= r[1] + r[3]))
               for a in areas for r in [a.rect_at(t)])


def face_embedder():
    """A function giving SFace's embedding of the face in `box` of a frame, a
    BGR array; None if its eyes, nose and mouth are not found. SFace knows a
    face only once it is turned upright by them: on a clip of two actors,
    their plain boxes matched in 54% and 32% of the frames, upright in 98% and 99%."""
    import cv2
    recognizer = cv2.FaceRecognizerSF.create(str(face_model(SFACE_MODEL)), "")
    points = cv2.FaceDetectorYN.create(str(face_model("YuNet-n")), "", (320, 320), 0.3, 0.3, 50)

    def embed(bgr, box: Rect) -> np.ndarray | None:
        x, y, w, h = box
        m = max(w, h) // 2  # room around the face, as YuNet wants
        x0, y0 = max(0, x - m), max(0, y - m)
        img = bgr[y0:y + h + m, x0:x + w + m]
        f = 320 / max(img.shape[:2])  # the face about 160 px, a size YuNet knows
        img = cv2.resize(img, None, fx=f, fy=f)
        points.setInputSize((img.shape[1], img.shape[0]))
        found = points.detect(img)[1]
        here = ((x - x0) * f, (y - y0) * f, w * f, h * f)
        face = max(found if found is not None else [], default=None,
                   key=lambda row: _iou(tuple(row[:4]), here))
        if face is None or _iou(tuple(face[:4]), here) < 0.3:
            return None
        e = recognizer.feature(recognizer.alignCrop(img, face)).reshape(-1)
        return e / np.linalg.norm(e)
    return embed


def _ref_faces(ref_dir: str, embed, detect, say=lambda note: None) -> list[np.ndarray]:
    """The embedding of the largest face of each photo in `ref_dir`: the
    people not to cover. `say` gets the photos it could not use."""
    import cv2
    path = Path(ref_dir)
    if not path.is_dir():
        say(f"Reference folder not found, so every face is covered: {ref_dir}.")
        return []
    refs = []
    for f in sorted(path.iterdir()):
        if f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            continue
        # Not cv2.imread, which cannot open a path with accents on Windows
        data = np.fromfile(f, np.uint8)
        bgr = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        boxes = detect(bgr) if bgr is not None else []
        e = embed(bgr, max(boxes, key=lambda b: b[2] * b[3])) if boxes else None
        if e is None:
            say(f"No face found in the reference photo {f.name}.")
        else:
            refs.append(e)
    say(f"{len(refs)} reference photo{'s' * (len(refs) != 1)} used: "
        + ("the faces that match are not covered." if refs else "every face is covered."))
    return refs


def face_filter(detect, excluded: tuple[Area, ...] = (), ref_dir: str = "", pad: float = 0.0,
                say=lambda note: None):
    """A function (frame, its time, boxes found there) -> the boxes to cover:
    not those in the areas `excluded`, where each is at that time (its ranges
    `pad` s longer at each end), nor the faces of the people in the photos of
    `ref_dir` (a cosine of at least SFACE_COSINE). A face it cannot tell is covered."""
    embed = face_embedder() if ref_dir else None
    refs = _ref_faces(ref_dir, embed, detect, say) if ref_dir else []

    def known(bgr, box) -> bool:
        e = embed(bgr, box) if refs else None
        return e is not None and max(float(e @ r) for r in refs) >= SFACE_COSINE

    def to_cover(bgr, t: float, boxes: list[Rect]) -> list[Rect]:
        return [b for b in boxes if not _in_areas(b, excluded, t, pad) and not known(bgr, b)]
    return to_cover


def find_faces(video: Path, info: "VideoInfo", name: str, cancel: threading.Event, progress,
               found=None, scale: float = FACE_SCALE, score: float | None = None,
               gpu: bool = False, say=lambda note: None, kinds: tuple[str, ...] = ("person",),
               excluded: tuple[Area, ...] = (), ref_dir: str = "") -> list[tuple[Rect, tuple[float, float], list]]:
    """Look for faces of at least `score` (face_finder) with face model
    `name` at every frame, up to FACE_RATE a second, each made `scale` times
    as large around its center, and turn
    them into areas that move with them: (rect, time range, keys). A face
    unseen for up to FACE_PATIENCE s stays one area, followed across the gap
    by how it looked (track_keys). Returns nothing once `cancel` is set;
    `progress` gets the percentage done, and `found`, if given, the time and
    faces of each frame. `gpu`, `say` and `kinds` as in face_finder.
    `excluded` and `ref_dir`: the faces to leave uncovered, as in face_filter."""
    detect = face_finder(name, score, gpu=gpu, say=say, kinds=kinds)
    step = face_step(info.fps)
    to_cover = face_filter(detect, excluded, ref_dir, step, say)
    times = scan_times(info.duration, step)
    samples = []
    reader = FrameReader(video, info)
    try:
        for i, t in enumerate(times):
            if cancel.is_set():
                return []
            got = reader.bgr(t)
            if got is None or got[1] < t - reader.eps:  # past the end: the last frame again
                break
            if samples and got[1] <= samples[-1][0]:  # a dropped frame: the same one again
                continue
            boxes = to_cover(got[0], got[1],
                             detected_boxes(detect, got[0], scale, info.width, info.height))
            samples.append((got[1], boxes))
            if found:
                found(got[1], boxes)
            progress((i + 1) / len(times) * FACE_SHARE)
    finally:
        reader.close()
    areas = merge_detections(samples, step, info.duration, info.width, info.height,
                             moving=True, patience=round(FACE_PATIENCE / step), grow=0,
                             reach=max(1, round(FACE_REACH / step)))
    if cancel.is_set():  # the merge can take a while on a long video
        return []
    gaps = [(i, k) for i, (_, _, keys) in enumerate(areas)
            for k in range(len(keys) - 1) if keys[k + 1][0] - keys[k][0] > 1.5 * step]
    if gaps:
        spans = []  # the times of the gaps, those that overlap joined
        for a, b in sorted((areas[i][2][k][0], areas[i][2][k + 1][0]) for i, k in gaps):
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        total = sum(b - a for a, b in spans)

        def frames():
            done = 0.0
            for a, b in spans:
                yield from _gray_frames(video, info, a, b, cancel, lambda pct, d=done, n=b - a:
                                        progress(FACE_SHARE + (100 - FACE_SHARE)
                                                 * (d + n * pct / 100) / total))
                done += b - a
        tracked = track_keys(frames(), [areas[i][2][k:k + 2] for i, k in gaps], info.fps, 0.0)
        if cancel.is_set():
            return []
        for (i, k), path in sorted(zip(gaps, tracked), reverse=True):  # the last first: k holds
            rect, rng, keys = areas[i]
            areas[i] = (rect, rng, keys[:k] + path + keys[k + 2:])
    progress(100.0)
    return [(rect, rng, simplify_keys(keys, TRACK_TOL) if keys else [])
            for rect, rng, keys in areas]


class FrameReader:
    """Decode frames in-process, keeping the file open between requests.
    A step forward continues decoding from where the last request stopped,
    and recently decoded frames are kept so a step back rarely needs a seek."""

    def __init__(self, path: Path, info: VideoInfo):
        self.path = path
        self._open()
        self.tb = float(self.stream.time_base)
        self.t0 = (self.stream.start_time or 0) * self.tb
        self.eps = 0.25 / info.fps
        # PyAV returns frames unrotated; ffmpeg (and the filter) rotate them
        self.transpose = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                          270: Image.Transpose.ROTATE_90}.get(info.rotation)
        self.rotation = info.rotation
        # Keep at most ~200 MB of decoded YUV 4:2:0 frames
        per_frame = info.width * info.height * 1.5
        self.recent: deque = deque(maxlen=int(min(64, max(2, 200e6 // per_frame))))
        self.frames = None  # decode iterator, positioned after recent[-1]

    def _open(self):
        # Tags in another encoding (an Apple camera's in Mac Roman) open too:
        # PyAV 19 reads every tag as UTF-8 with surrogateescape
        self.container = av.open(str(self.path))
        self.stream = next(s for s in self.container.streams.video
                           if not s.disposition & av.stream.Disposition.attached_pic)
        self.stream.codec_context.thread_type = "AUTO"

    def close(self):
        self.container.close()

    def _seek(self, target: float):
        """Position the decoder so its next frames lead up to `target`. Some
        formats (MPEG-TS above all) seek imprecisely and can land after the
        target or on a frame that cannot be decoded, so step further back
        until decoding starts on a keyframe at or before the target."""
        self.recent.clear()
        back = 0.0
        while target - back > self.t0:
            self.container.seek(int((target - back) / self.tb), stream=self.stream)
            self.frames = self.container.decode(self.stream)
            first = next((f for f in self.frames if f.time is not None), None)
            if first is not None and first.key_frame and first.time <= target + self.eps:
                self.recent.append(first)
                return
            back = back * 2 if back else 1.0
        # Decoding from the very beginning always works: reopen the file
        self.container.close()
        self._open()
        self.frames = self.container.decode(self.stream)

    def get(self, t: float) -> tuple[Image.Image, float] | None:
        """The first frame at or after `t` s from the first frame, with its time."""
        frame = self._find(self.t0 + t)
        if frame is None:
            return None
        img = frame.to_image()
        if self.transpose is not None:
            img = img.transpose(self.transpose)
        return img, frame.time - self.t0

    def gray(self, t: float) -> tuple[np.ndarray, float] | None:
        """Like get, as a gray (luma) array."""
        return self._array(t, "gray")

    def bgr(self, t: float) -> tuple[np.ndarray, float] | None:
        """Like get, as an array of OpenCV's channel order (blue, green, red)."""
        return self._array(t, "bgr24")

    def _array(self, t: float, fmt: str) -> tuple[np.ndarray, float] | None:
        frame = self._find(self.t0 + t)
        if frame is None:
            return None
        a = frame.to_ndarray(format=fmt)
        a = {90: np.rot90(a, -1), 180: np.rot90(a, 2), 270: np.rot90(a, 1)}.get(self.rotation, a)
        return np.ascontiguousarray(a), frame.time - self.t0

    def _find(self, target: float):
        r = self.recent
        if r and r[0].time - self.eps <= target <= r[-1].time + self.eps:
            return next(f for f in r if f.time >= target - self.eps)
        # Decoding on is cheaper than seeking back to a keyframe, up to a point
        if self.frames is None or not r or target < r[-1].time or target > r[-1].time + 5:
            self._seek(target)
            if r and r[-1].time >= target - self.eps:
                return r[-1]
        for f in self.frames:
            if f.time is None:
                continue
            r.append(f)
            if f.time >= target - self.eps:
                return f
        self.frames = None  # past the end: show the last frame
        return r[-1] if r else None


class FrameWorker(threading.Thread):
    """Serve frame requests one at a time on a background thread. A new
    request replaces one still waiting, so scrubbing never builds a backlog."""

    def __init__(self, events: queue.Queue):
        super().__init__(daemon=True)
        self.events = events
        self.cond = threading.Condition()
        self.pending = None
        self.reader: FrameReader | None = None
        self.path: Path | None = None

    def submit(self, gen: int, path: Path, info: VideoInfo, t: float):
        with self.cond:
            self.pending = (gen, path, info, t)
            self.cond.notify()

    def run(self):
        while True:
            with self.cond:
                while self.pending is None:
                    self.cond.wait()
                gen, path, info, t = self.pending
                self.pending = None
            try:
                if path != self.path:
                    if self.reader:
                        self.reader.close()
                    self.reader, self.path = None, None
                    self.reader, self.path = FrameReader(path, info), path
                result = self.reader.get(t)
            except Exception as e:
                self.path = None  # reopen on the next request
                result = e
            self.events.put(("frame", gen, result))


class Timeline(tk.Canvas):
    """Seek bar that also shows the time ranges: the selected area's in red,
    the other areas' as a thin grey strip. Click or drag to seek. Double-
    click a red range to edit it; while it is being edited, drag its edges
    or middle to change the Start/End of the edit (Update range applies
    them, Cancel discards them)."""

    HEIGHT, MARGIN = 34, 8
    BAND_TOP, BAND_BOTTOM = 15, 26  # the selected area's ranges
    EDGE_PX = 5  # how close to a range edge (screen pixels) grabs the edge
    DRAG_PX = 3  # movement that turns a click on a range into a drag

    def __init__(self, master, app: "App"):
        super().__init__(master, height=self.HEIGHT, highlightthickness=0,
                         background=app.style.colors.bg)
        self.app = app
        # A press on a range: (index, "start"/"end"/"move", press x, range
        # at the press); it becomes a drag once the mouse moves DRAG_PX
        self.grab = None
        self.dragging = False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._double)
        self.bind("<Motion>", self._hover)

    def _span(self) -> tuple[int, int]:
        return self.MARGIN, max(self.MARGIN + 1, self.winfo_width() - self.MARGIN)

    def x_of(self, t: float) -> float:
        a, b = self._span()
        return a + (b - a) * t / self.app.info.duration

    def t_of(self, x: float) -> float:
        a, b = self._span()
        return (x - a) / (b - a) * self.app.info.duration

    def _range_at(self, x: float, y: float, any_range: bool = False) -> tuple[int, str] | None:
        """The selected area's range under a point, and which part: its
        "start" or "end" edge, or its middle ("move"). Only the range being
        edited counts, unless `any_range`. Edges win, so a short range can
        still be stretched."""
        app = self.app
        cur = app.current() if app.info else None
        if not cur or not cur.ranges or not self.BAND_TOP - 3 <= y <= self.BAND_BOTTOM + 3:
            return None
        if any_range:
            shown = list(enumerate(cur.ranges))
        elif app.editing is not None:
            shown = [(app.editing, app.pending_range())]
        else:
            return None
        edges = []
        for j, (s, e) in shown:
            xs, xe = self.x_of(s), max(self.x_of(e), self.x_of(s) + 2)
            edges += [(abs(x - xs), j, "start"), (abs(x - xe), j, "end")]
        dist, j, part = min(edges)
        if dist <= self.EDGE_PX:
            return j, part
        return next(((j, "move") for j, (s, e) in shown if self.x_of(s) < x < self.x_of(e)), None)

    def _hover(self, e):
        hit = self._range_at(e.x, e.y)
        cursor = "" if not hit else "fleur" if hit[1] == "move" else "sb_h_double_arrow"
        if self.cget("cursor") != cursor:
            self.config(cursor=cursor)

    def _press(self, e):
        if not self.app.info:
            return
        hit = self._range_at(e.x, e.y)
        if hit:
            j, part = hit
            self.grab = (j, part, e.x, self.app.pending_range())
            self.dragging = False
            return
        self.app.scrubbing = True
        self._seek_to(e.x)

    def _motion(self, e):
        if not self.grab:
            self._seek_to(e.x)
            return
        j, part, x0, (s0, e0) = self.grab
        if not self.dragging:
            if abs(e.x - x0) < self.DRAG_PX:
                return
            self.dragging = True
            self.app.scrubbing = True
        info = self.app.info
        frame = 1 / info.fps

        def snap(t):  # to whole frames, like the times the player shows
            return round(t / frame) * frame

        dt = self.t_of(e.x) - self.t_of(x0)
        if part == "start":
            s, en = min(max(snap(s0 + dt), 0.0), e0 - frame), e0
        elif part == "end":
            s, en = s0, max(min(snap(e0 + dt), info.duration), s0 + frame)
        else:  # keep the length, stay inside the video
            s = min(max(snap(s0 + dt), 0.0), info.duration - (e0 - s0))
            en = s + (e0 - s0)
        # The drag edits Start/End, like typing them: Update range applies
        self.app.set_pending_range(s, en)
        self.redraw()
        # Show the frame at the edge being dragged, to place it precisely
        self.app.seek(en if part == "end" else s)

    def _release(self, e):
        if not self.grab:
            self.app._scrub_end()
            return
        grab, dragging = self.grab, self.dragging
        self.grab, self.dragging = None, False
        if not dragging:  # a click on a range seeks, as anywhere else
            self.app.scrubbing = True
            self._seek_to(e.x)
            self.app._scrub_end()
            return
        s, en = self.app.pending_range()
        self.app.status.set(f"Range {grab[0] + 1} → {fmt_time(s)} – {fmt_time(en)}: "
                            f"Update range (Enter) applies it, Cancel (Esc) discards it.")
        self.app._scrub_end()

    def _double(self, e):
        """Double-click on a range: edit it, as a double-click in the list.
        (Tk sends this instead of the second press, so the first click has
        already seeked, as any click does.)"""
        hit = self._range_at(e.x, e.y, any_range=True)
        if hit:
            self.app.edit_range(hit[0])

    def _seek_to(self, x: float):
        if self.app.info:
            self.app.seek(self.t_of(x))

    def redraw(self):
        self.delete("all")
        app = self.app
        if not app.info:
            return
        c = app.style.colors  # the active theme's, so a theme switch just redraws
        a, b = self._span()
        self.create_rectangle(a, 9, b, 27, fill=c.inputbg, outline=c.border)
        for i, area in enumerate(app.areas):
            if i != app.cur:
                for s, e in area.ranges or [(0, app.info.duration)]:
                    self.create_rectangle(self.x_of(s), 10, self.x_of(e), 14,
                                          fill=c.secondary, width=0)
        cur = app.current()
        if cur:
            always = c.make_transparent(0.35, c.danger, c.inputbg)
            for j, (s, e) in enumerate(cur.ranges or [(0, app.info.duration)]):
                editing = cur.ranges and j == app.editing
                if editing:  # show the edit in progress, not the saved range
                    s, e = app.pending_range()
                self.create_rectangle(self.x_of(s), 15, max(self.x_of(e), self.x_of(s) + 2), 26,
                                      fill=always if not cur.ranges else c.danger,
                                      outline=c.primary if editing else "",
                                      width=2 if editing else 0)
            for t, *_ in cur.keys:  # a moving area's keys, where it was placed
                self.create_line(self.x_of(t), 12, self.x_of(t), 30, fill=c.primary, width=2)
        self.draw_playhead()

    def draw_playhead(self):
        self.delete("ph")
        if not self.app.info:
            return
        fg = self.app.style.colors.fg
        x = self.x_of(self.app.pos.get())
        self.create_line(x, 4, x, 31, fill=fg, width=2, tags="ph")
        self.create_polygon(x - 5, 2, x + 5, 2, x, 8, fill=fg, tags="ph")


class Dialog(tk.Toplevel):
    """A window of blurbox's own: hidden while it is built, then shown over
    the middle of the main window (and on screen), instead of where the
    system puts a new window, the top left corner of the screen on Windows."""

    def __init__(self, master: tk.Misc):
        super().__init__(master)
        self.withdraw()
        self.after_idle(lambda: self.winfo_exists() and self.tk.call(
            "tk::PlaceWindow", self, "widget", master.winfo_toplevel()))


class FfmpegWindow(Dialog):
    """What blurbox runs: the ffmpeg in use and its encoders, the decoder
    behind the preview, and the exact command Render would run for the
    current areas, ready to copy."""

    ENCODERS = [
        ("libx264", "H.264 video (also the fallback)"), ("libx265", "HEVC video"),
        ("libsvtav1", "AV1 video"), ("libvpx-vp9", "VP9 video"),
        ("aac", "AAC audio"), ("alac", "ALAC audio, lossless"), ("libopus", "Opus audio (WebM)"),
        ("mov_text", "MP4/MOV subtitles"), ("webvtt", "WebM subtitles"),
    ]
    CONTAINERS = [".mp4", ".mkv", ".mov", ".webm"]

    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        self.title("ffmpeg")
        self.geometry("960x680")
        self.transient(app.root)
        self.command = ""  # the render command as shell text, for Copy

        bar = tb.Frame(self, padding=(8, 8, 8, 4))
        bar.pack(fill="x")
        tb.Label(bar, text="Output container").pack(side="left")
        default = app.default_output().suffix if app.video else ".mp4"
        self.suffix = tk.StringVar(value=".mp4" if default == ".m4v" else default)
        box = tb.Combobox(bar, textvariable=self.suffix, values=self.CONTAINERS, width=7,
                          state="readonly")
        box.pack(side="left", padx=(4, 12))
        box.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        tb.Button(bar, text="Refresh", icon="arrow-clockwise",
                  command=self.refresh).pack(side="left")
        self.copy_btn = tb.Button(bar, text="Copy command", icon="copy", bootstyle="primary",
                                  command=self.copy)
        self.copy_btn.pack(side="left", padx=4)
        self.note = tb.Label(bar, text="", bootstyle="success")
        self.note.pack(side="left", padx=8)
        tb.Button(bar, text="Close", command=self.destroy).pack(side="right")

        body = tb.Frame(self)
        body.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.text = tb.Text(body, wrap="word", font="TkFixedFont", padx=10, pady=8,
                            relief="flat", highlightthickness=0)
        scroll = tb.Scrollbar(body, command=self.text.yview)
        self.text.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_config("head", font=("TkDefaultFont", 10, "bold"),
                             foreground=app.style.colors.primary)
        self.bind("<Escape>", lambda e: self.destroy())
        self.refresh()

    def refresh(self):
        app, info = self.app, self.app.info
        parts: list[tuple[str, str]] = []  # (text, tag)

        def head(title):
            parts.append((title + "\n", "head"))

        def line(s=""):
            parts.append((s + "\n", ""))

        head("ffmpeg (used to render)")
        line(f"  program   {FFMPEG}")
        line(f"  ffprobe   {FFPROBE}")
        line(f"  version   {ffmpeg_version()}")
        line()
        head("Encoders blurbox can use")
        enc = available_encoders()
        for name, what in self.ENCODERS:
            line(f"  {'yes' if name in enc else 'NO '}  {name:<11} {what}")
        line()
        head("Preview decoding")
        line(f"  PyAV {av.__version__} with its own built-in FFmpeg "
             f"{getattr(av, 'ffmpeg_version_info', '?')}: decodes the frames you see and runs")
        line("  the preview's blur/pixelate filters. Renders always use the ffmpeg above.")
        line()
        if info:
            head("Source")
            line(f"  file      {app.video}")
            line(f"  video     {info.codec}, {info.pix_fmt}, {info.width}×{info.height}, "
                 f"{info.fps:.3f} fps, {fmt_time(info.duration)}")
            if info.rotation:
                line(f"  rotation  {info.rotation}° (applied, so frames are {info.width}×{info.height})")
            if info.color:
                line("  colour    " + ", ".join(f"{k.lstrip('-')}={v}" for k, v in info.color.items()))
            line(f"  audio     {', '.join(info.audio) or 'none'}")
            line(f"  subtitles {', '.join(info.subtitles) or 'none'}")
            line()

        head("Render command")
        self.command = ""
        try:
            if not app.video:
                raise ValueError("Open a video first.")
            out = app.default_output(self.suffix.get())
            cmd, notes = app.render_command(out)
            self.command = shell_command(cmd)
            line(f"  Exactly what Export runs for the current areas, writing to the default file")
            line(f"  (the Export window says where; the command then uses the file you choose):")
            line(f"  {out}")
            line("  -progress pipe:1 -nostats feed the progress bar; without them ffmpeg prints")
            line("  its usual status line instead.")
            for n in notes:
                line(f"  • {n}")
            line()
            shell = "PowerShell" if sys.platform == "win32" else "shell"
            head(f"As {shell} text (Copy command copies this)")
            line(self.command)
        except ValueError as e:
            line(f"  Not ready: {e}")

        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        for s, tag in parts:
            self.text.insert("end", s, tag or ())
        self.text.config(state="disabled")
        self.copy_btn.config(state="normal" if self.command else "disabled")
        self.note.config(text="")

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.command)
        self.note.config(text="Copied.")


class MergeWindow(Dialog):
    """Area > Merge nearby areas: the distance, and what it would merge."""

    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        self.title("Merge nearby areas")
        self.transient(app.root)
        self.dist = tk.StringVar(value="20")
        s = load_settings()
        self.same_time = tk.BooleanVar(value=s["merge_same_time"])
        self.limit = tk.BooleanVar(value=s["merge_limit"])
        body = tb.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        line = tb.Frame(body)
        line.pack(anchor="w")
        tb.Label(line, text="Merge areas that overlap or are within").pack(side="left")
        tb.Spinbox(line, from_=0, to=500, width=5, textvariable=self.dist).pack(side="left",
                                                                             padx=6)
        tb.Label(line, text="px of each other").pack(side="left")
        tb.Checkbutton(body, text="Only areas on at the same time", variable=self.same_time,
                       bootstyle="round-toggle").pack(anchor="w", pady=(10, 0))
        tb.Checkbutton(body, text=f"Keep merged areas small (at most {MERGE_GROWTH}×)",
                       variable=self.limit, bootstyle="round-toggle").pack(anchor="w",
                                                                           pady=(6, 0))
        self.count = tb.Label(body, bootstyle="secondary", wraplength=380, justify="left")
        self.count.pack(anchor="w", pady=(10, 0))
        tb.Label(body, wraplength=380, justify="left", bootstyle="secondary",
                 text="A merged area covers the rectangle around its pieces, during all their "
                      "time ranges, with the first one's effect. Kept small, it is at most "
                      f"{MERGE_GROWTH} times what its pieces cover at any moment it is on, so "
                      "faces spread over the frame do not become one large rectangle. Ctrl+Z "
                      "undoes the merge."
                 ).pack(anchor="w", pady=(6, 0))
        buttons = tb.Frame(body)
        buttons.pack(anchor="e", pady=(12, 0))
        tb.Button(buttons, text="Cancel", bootstyle="secondary",
                  command=self.destroy).pack(side="right")
        self.ok = tb.Button(buttons, text="Merge", bootstyle="primary", command=self._merge)
        self.ok.pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.destroy())
        for var in (self.dist, self.same_time, self.limit):
            var.trace_add("write", lambda *_: self._count())
        for name, var in (("merge_same_time", self.same_time), ("merge_limit", self.limit)):
            var.trace_add("write", lambda *_, n=name, v=var: save_settings(
                {**load_settings(), n: v.get()}))
        self._count()

    def _groups(self) -> list[list[int]] | None:
        try:
            dist = int(self.dist.get())
        except ValueError:
            return None
        return (nearby_groups(self.app.areas, dist, self.same_time.get(),
                              MERGE_GROWTH if self.limit.get() else None)
                if dist >= 0 else None)

    def _count(self):
        groups = self._groups()
        n = len(self.app.areas)
        if groups is None:
            text = "The distance must be a whole number of pixels, 0 or more."
        elif not groups:
            text = "Nothing to merge at this distance."
        else:
            after = n - sum(len(g) - 1 for g in groups)
            text = f"{n} areas become {after}."
        self.count.config(text=text)
        self.ok.config(state="normal" if groups else "disabled")

    def _merge(self):
        groups = self._groups()
        if groups:
            self.destroy()
            self.app._merge(groups, "merge of nearby areas")


def grid_rows(body: tk.Widget):
    """A function that puts a label and a widget on the next row of `body`;
    a label of None leaves the label column empty."""
    r = [0]

    def row(label: str | None, widget: tk.Widget, **grid):
        if label is not None:
            tb.Label(body, text=label).grid(row=r[0], column=0, sticky="nw", padx=(0, 10),
                                            pady=4)
        widget.grid(**{"row": r[0], "column": 1, "sticky": "ew", "pady": 4, **grid})
        r[0] += 1
    return row


class ScanChoices(Dialog):
    """What to look for, which frames and the effect: chosen for one scan in
    LLM search, and as the defaults of every scan in LLM settings."""

    def _scan_rows(self, body: tk.Widget, row, s: dict):
        self.preset = tk.StringVar(value=s["look_for"])
        self.whole = tk.BooleanVar(value=s["frames"] == "video")
        self.step = tk.StringVar(value=s["step"])
        self.follow = tk.BooleanVar(value=s["follow"] == "on")
        self.moving = tk.BooleanVar(value=s["moving"] == "on")
        self.track = tk.BooleanVar(value=s["track"] == "on")
        self.mode = tk.StringVar(value=MODES[s["effect"]])
        box = tb.Combobox(body, textvariable=self.preset, values=list(AI_PRESETS),
                          state="readonly")
        box.bind("<<ComboboxSelected>>", lambda e: self._preset_chosen())
        row("Look for", box)
        self.prompt = tb.Text(body, height=4, width=56, wrap="word")
        self.prompt.insert("1.0", ai_prompt(s))
        row("Prompt", self.prompt)
        scope = tb.Frame(body)
        tb.Radiobutton(scope, text="Current frame", variable=self.whole,
                       value=False).pack(side="left")
        tb.Radiobutton(scope, text="Whole video, one frame every", variable=self.whole,
                       value=True).pack(side="left", padx=(14, 4))
        tb.Entry(scope, textvariable=self.step, width=5).pack(side="left")
        tb.Label(scope, text="s").pack(side="left", padx=(4, 0))
        row("Frames", scope)

        def switch(text, var, tip, padx=0):
            """A checkbox with a "?" beside it; both show `tip` on hover."""
            line = tb.Frame(body)
            box = tb.Checkbutton(line, text=text, variable=var)
            box.pack(side="left")
            mark = tb.Label(line, icon="question-circle", icon_only=True, padding=0,
                            bootstyle="secondary", cursor="question_arrow")
            mark.pack(side="left", padx=(4, 0))
            for w in (box, mark):
                tb.ToolTip(w, text=tip)
            row(None, line, sticky="w", padx=(padx, 0))
            return box

        self.follow_box = switch(
            "Follow moving objects", self.follow,
            "On: a box found within about two box sizes of where an object was one frame "
            "before continues its area, and an area that would grow too large hands over to "
            "the next on the way, so a face that runs stays covered between the frames asked "
            "about. Off: only boxes that overlap")
        self.moving_box = switch(
            "Moving areas", self.moving,
            "On: an object seen in several frames gets one area that moves with it, at every "
            "frame, in straight lines between the frames asked about, so it covers little more "
            "than the object. Off: an area stays still, around the object's way")
        self.track_box = switch(
            "Follow them at every frame", self.track,
            "On: between the frames asked about, each moving area follows its object at every "
            "frame, by how it looks, so it keeps covering an object that turns or speeds up. "
            "Off: a straight line from one frame asked about to the next", padx=22)
        self.moving.trace_add("write", lambda *_: self._moving_changed())
        self._moving_changed()
        row("Effect", tb.Combobox(body, textvariable=self.mode, values=list(MODES.values()),
                                  state="readonly", width=14), sticky="w")

    def _moving_changed(self):
        self.track_box.state(["!disabled" if self.moving.get() else "disabled"])

    def _preset_chosen(self):
        self.prompt.delete("1.0", "end")
        self.prompt.insert("1.0", AI_PRESETS[self.preset.get()])

    def _scan_values(self) -> dict:
        """The choices, as LLM settings. Raises ValueError saying what is wrong."""
        prompt = self.prompt.get("1.0", "end").strip()
        if not prompt:
            raise ValueError("Fill in the prompt.")
        step = self.step.get().strip()
        if not ai_value_ok("step", step):
            if self.whole.get():
                raise ValueError("The step must be a number of seconds above 0.")
            step = AI_DEFAULTS["step"]
        return {"look_for": self.preset.get(),
                "prompt": "" if prompt == AI_PRESETS[self.preset.get()] else prompt,
                "frames": "video" if self.whole.get() else "frame", "step": step,
                "effect": next(k for k, v in MODES.items() if v == self.mode.get()),
                "follow": "on" if self.follow.get() else "off",
                "moving": "on" if self.moving.get() else "off",
                "track": "on" if self.track.get() else "off"}


class AiSettingsWindow(ScanChoices):
    """AI > LLM settings: the model, and where LLM search starts. Kept per user
    in ai.json, and used by the command line too."""

    def __init__(self, app: "App", on_save=lambda: None):
        super().__init__(app.root)
        self.app, self.on_save = app, on_save
        self.title("LLM settings")
        self.transient(app.root)
        s = load_ai_settings()
        self.provider = tk.StringVar(value=s["provider"])
        self.url = tk.StringVar(value=s["url"])
        self.model = tk.StringVar(value=s["model"])
        self.key = tk.StringVar(value=s["key"])
        self.keys = dict(s["keys"])  # by provider: the field shows one at a time
        self.servers = dict(s["servers"])  # URL and model by provider, the same way
        self.key_of = s["provider"]  # whose URL, model and key the fields show
        self.workers = tk.StringVar(value=s["workers"])

        body = tb.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        row = grid_rows(body)
        box = tb.Combobox(body, textvariable=self.provider, values=list(AI_PROVIDERS),
                          state="readonly")
        box.bind("<<ComboboxSelected>>", lambda e: self._provider_chosen())
        row("Provider", box)
        row("API URL", tb.Entry(body, textvariable=self.url))
        self.model_box = tb.Combobox(body, textvariable=self.model)
        row("Model", self.model_box)
        self.models_note = tb.Label(body, bootstyle="secondary", wraplength=440,
                                    justify="left")
        row(None, self.models_note, sticky="w")
        row("API key", tb.Entry(body, textvariable=self.key, show="•"))
        self.where = tb.Label(body, bootstyle="secondary", wraplength=440, justify="left")
        row(None, self.where, sticky="w")
        self.url.trace_add("write", lambda *_: self._show_where())
        self._show_where()
        spin = tb.Spinbox(body, from_=1, to=AI_MAX_WORKERS, width=4, textvariable=self.workers)
        row("Requests at a time", spin, sticky="w")
        tb.ToolTip(spin, text="Frames sent to the model at once. Ollama answers several "
                              "together, faster than one by one; fewer if a model on this PC "
                              "runs out of memory, or a provider limits the requests")
        speed = tb.Frame(body)
        self.speed_button = tb.Button(speed, text="Test speed", bootstyle="secondary-outline",
                                      command=self._test_speed)
        self.speed_button.pack(side="left")
        self.speed_note = tb.Label(speed, bootstyle="secondary", wraplength=260, justify="left")
        self.speed_note.pack(side="left", padx=(10, 0))
        row(None, speed, sticky="w")
        tb.ToolTip(self.speed_button, text="Asks the model about a few frames of the open "
                                           "video, with the settings as filled in here, and says "
                                           "how long LLM search would take on the whole video")

        row(None, tb.Separator(body), column=0, columnspan=2, pady=8)
        row(None, tb.Label(body, text="LLM search starts from these:", bootstyle="secondary"),
            column=0, columnspan=2, sticky="w")
        self._scan_rows(body, row, s)

        buttons = tb.Frame(body)
        row(None, buttons, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tb.Button(buttons, text="Cancel", bootstyle="secondary",
                  command=self.destroy).pack(side="right")
        tb.Button(buttons, text="Save", bootstyle="primary",
                  command=self._save).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.destroy())
        self.models_gen, self.models_after = 0, None
        for var in (self.url, self.key):  # a new server, or a key it may need
            var.trace_add("write", lambda *_: self._list_models_soon())
        self._list_models()

    def _list_models_soon(self):
        """List the models once the URL or key has not changed for a moment."""
        if self.models_after:
            self.after_cancel(self.models_after)
        self.models_after = self.after(600, self._list_models)

    def _list_models(self):
        """Fill the Model list with the server's models, asked in the
        background so the window never waits; a name can still be typed."""
        self.models_after = None
        self.models_gen += 1
        gen, out = self.models_gen, {}
        s = {"provider": self.provider.get(), "url": self.url.get().strip(),
             "key": self.key.get().strip()}
        if not s["url"]:
            self.models_note.config(text="")
            return
        self.models_note.config(text="Asking the server for its models…")

        def ask():  # in a thread: no Tk calls here
            try:
                out["models"] = list_models(s)
            except (OSError, ValueError) as e:
                out["error"] = str(getattr(e, "reason", "") or e)

        def show():
            if gen != self.models_gen or not self.winfo_exists():
                return  # a newer request, or the window is closed
            if not out:
                self.after(100, show)
                return
            models = out.get("models")
            self.model_box.config(values=models or [])
            self.models_note.config(text=(
                f"{len(models)} models on this server: pick one, or type a name." if models
                else "The server lists no models: type the name." if models == []
                else f"Could not list the models ({out['error']}): type the name."))

        threading.Thread(target=ask, daemon=True).start()
        self.after(100, show)

    def _provider_chosen(self):
        """Keep the fields for the provider left, and bring back the new one's."""
        self.servers[self.key_of] = {"url": self.url.get().strip(),
                                     "model": self.model.get().strip()}
        self.keys[self.key_of] = self.key.get().strip()
        self.key_of = self.provider.get()
        server = ai_server(self.servers, self.key_of)
        self.url.set(server["url"])
        self.model.set(server["model"])
        self.key.set(self.keys.get(self.key_of, ""))

    def _show_where(self):
        self.where.config(text=(
            "The model runs on this PC: the frames stay here." if ai_is_local(self.url.get())
            else "The frames are sent to this provider's servers. For private videos, "
                 "use Ollama or LM Studio, which run on this PC."))

    def _settings(self) -> dict:
        """The settings as filled in. Raises ValueError saying what is wrong."""
        s = {"provider": self.provider.get(), "url": self.url.get().strip(),
             "model": self.model.get().strip(), "key": self.key.get().strip(),
             "keys": self.keys, "servers": self.servers, "workers": self.workers.get().strip()}
        s.update(self._scan_values())
        if not (s["url"] and s["model"]):
            raise ValueError("Fill in the API URL and the model.")
        if not ai_value_ok("workers", s["workers"]):
            raise ValueError(f"Requests at a time: a whole number from 1 to {AI_MAX_WORKERS}.")
        return s

    def _save(self):
        try:
            save_ai_settings(self._settings())
        except (ValueError, OSError) as e:
            messagebox.showerror("LLM settings", str(e))
            return
        self.destroy()
        self.on_save()

    def _test_speed(self):
        """Time a few frames of the open video with the settings as filled in,
        in the background, and say how long LLM search would take on it all."""
        video, info = self.app.video, self.app.info
        try:
            if not video:
                raise ValueError("Open a video first.")
            s = self._settings()
        except ValueError as e:
            self.speed_note.config(text=str(e))
            return
        n = max(4, int(s["workers"]))  # at least one batch of requests at a time
        times = [(k + 0.5) * info.duration / n for k in range(n)]
        self.speed_note.config(text=f"Asking {s['model']} about {n} frames…")
        self.speed_button.state(["disabled"])
        out = {}

        def ask():  # in a thread: no Tk calls here
            t0 = time.monotonic()
            try:
                scan_video(video, info, ai_prompt(s), s, times, None, threading.Event(),
                           lambda pct: None)
                out["per"] = (time.monotonic() - t0) / n
            except Exception as e:  # shown in the window
                out["error"] = str(getattr(e, "reason", "") or e)

        def show():
            if not self.winfo_exists():
                return
            if not out:
                self.after(100, show)
                return
            self.speed_button.state(["!disabled"])
            frames = len(scan_times(info.duration, float(s["step"])))
            self.speed_note.config(text=(
                f"The test failed: {out['error']}" if "error" in out else
                f"{out['per']:.2f} s a frame: about {fmt_left(out['per'] * frames)} for the "
                f"{frames} frames of this video, one every {s['step']} s."))

        threading.Thread(target=ask, daemon=True).start()
        self.after(100, show)


class AiWindow(ScanChoices):
    """LLM search with a vision model: what to look for, which frames and the
    effect, starting from LLM settings, which also hold the model."""

    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        self.title("LLM search")
        self.transient(app.root)
        body = tb.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        row = grid_rows(body)
        self._scan_rows(body, row, load_ai_settings())
        row(None, tb.Separator(body), column=0, columnspan=2, pady=8)
        model = tb.Frame(body)
        self.model_text = tb.Label(model, bootstyle="secondary", wraplength=360, justify="left")
        self.model_text.pack(side="left", fill="x", expand=True)
        tb.Button(model, text="LLM settings…", bootstyle="secondary-outline",
                  command=lambda: AiSettingsWindow(self.app, self._show_model)).pack(
            side="right", padx=(10, 0))
        row("Model", model)
        self._show_model()

        buttons = tb.Frame(body)
        row(None, buttons, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tb.Button(buttons, text="Close", bootstyle="secondary",
                  command=self.destroy).pack(side="right")
        tb.Button(buttons, text="Search", icon="stars", bootstyle="primary",
                  command=self._find).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.destroy())

    def _show_model(self):
        if not self.winfo_exists():
            return
        s = load_ai_settings()
        where = ("the frames stay on this PC" if ai_is_local(s["url"]) else
                 f"the frames are sent to {urllib.parse.urlsplit(s['url']).hostname}")
        self.model_text.config(text=f"{s['model']} on {s['provider']}: {where}.")

    def _find(self):
        s = load_ai_settings()
        try:
            choice = self._scan_values()
            if not (s["url"] and s["model"]):
                raise ValueError("Choose a model in LLM settings first.")
        except ValueError as e:
            messagebox.showerror("LLM search", str(e))
            return
        step = float(choice["step"]) if choice["frames"] == "video" else None
        self.destroy()
        self.app.start_scan(ai_prompt({**s, **choice}), {**s, **choice}, step,
                            choice["effect"])


# The titles of FaceWindow, by what it looks for
DETECTION_TITLES = {"faces": "Face detection", "text": "Text detection",
                    "objects": "Object detection", "plates": "Plate detection"}


class FaceWindow(Dialog):
    """AI > Face detection: every face, with a model on this PC that looks at
    every frame, becomes an area that moves with it; with `what` "text", AI >
    Text detection: every piece of writing, with TEXT_MODEL; with "objects",
    AI > Object detection: every object of the kinds chosen, with
    OBJECT_MODEL; with "plates", AI > Plate detection: every number plate,
    with PLATE_MODEL, on the CPU."""

    def __init__(self, app: "App", what: str = "faces"):
        super().__init__(app.root)
        self.app, self.what = app, what
        self.title(DETECTION_TITLES[what])
        self.transient(app.root)
        body = tb.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        row = grid_rows(body)
        kinds = ()
        if what == "text":
            effect, scale, score = text_choices()
            name, scores = TEXT_MODEL, {TEXT_MODEL: score}
        elif what == "objects":
            kinds, effect, scale, score = object_choices()
            name, scores = OBJECT_MODEL, {OBJECT_MODEL: score}
        elif what == "plates":
            effect, scale, score = plate_choices()
            name, scores = PLATE_MODEL, {PLATE_MODEL: score}
        else:
            name, effect, scale, scores = face_choices()
        self.detector = tk.StringVar(value=name)
        self.mode = tk.StringVar(value=MODES[effect])
        self.scale = tk.StringVar(value=str(scale))
        # The least score of each model; the box shows the model chosen's
        self.scores = {n: str(v) for n, v in scores.items()}
        self.score = tk.StringVar(value=self.scores[self.detector.get()])
        self.shown = self.detector.get()
        # The numbers of the areas whose faces are left uncovered
        self.exclude_ids = tk.StringVar(value="")
        self.detector.trace_add("write", lambda *_: self._model_chosen())
        self.choice_texts = {} if what != "faces" else {
            "YuNet-n": "YuNet-n (recommended): fast, finds faces from tiny to close-up",
            "YuNet": "YuNet, OpenCV's: a little faster, misses more small faces",
            "YOLOv9t-face": "YOLOv9t-face: about 8 times slower, takes fewer backs of heads "
                            "for faces"}
        if what == "faces":
            models = tb.Frame(body)
            for name, label in self.choice_texts.items():
                tb.Radiobutton(models, text=label, variable=self.detector,
                               value=name).pack(anchor="w", pady=2)
            row("Model", models)
        else:
            row("Model", tb.Label(body, text={
                "text": "PP-OCRv3, from PaddleOCR: any writing, a sign as much as a name; "
                        "documents and screens best",
                "objects": "YOLOX, from Megvii: it knows COCO's 80 kinds of object, and covers "
                           "those chosen below",
                "plates": "tinylens, a D-FINE nano: number plates of any country, close up or "
                          "a few cars away; it runs on the CPU"}[what],
                                  wraplength=460, justify="left"), sticky="w")
        # The kinds of object to cover, for objects: any of COCO's 80, each
        # clicked on or off in the list
        self.kinds = None
        if what == "objects":
            pick = tb.Frame(body)
            self.kinds = tb.Listbox(pick, selectmode="multiple", height=8, width=18,
                                    exportselection=False, activestyle="none")
            self.kinds.insert("end", *OBJECT_CLASSES)
            for k in kinds:
                self.kinds.selection_set(OBJECT_CLASSES.index(k))
            self.kinds.see(OBJECT_CLASSES.index(kinds[0]))
            bar = tb.Scrollbar(pick, command=self.kinds.yview)
            self.kinds.config(yscrollcommand=bar.set)
            self.kinds.pack(side="left", fill="y")
            bar.pack(side="left", fill="y")
            self.chosen = tb.Label(pick, wraplength=290, justify="left")
            self.chosen.pack(side="left", anchor="n", padx=(10, 0))
            self.kinds.bind("<<ListboxSelect>>", lambda e: self._show_kinds())
            self._show_kinds()
            row("Cover", pick, sticky="w")
        row("Effect", tb.Combobox(body, textvariable=self.mode, values=list(MODES.values()),
                                  state="readonly", width=14), sticky="w")
        one = {"faces": "face", "text": "piece of text", "objects": "object",
               "plates": "plate"}[what]
        size = tb.Frame(body)
        tb.Spinbox(size, textvariable=self.scale, from_=1.0, to=3.0, increment=0.1,
                   width=5).pack(side="left")
        tb.Label(size, text=f"× each {one} found: 1.2 is 20% larger, around its center").pack(
            side="left", padx=(6, 0))
        row("Box size", size, sticky="w")
        least = tb.Frame(body)
        tb.Spinbox(least, textvariable=self.score, from_=0.05, to=0.95, increment=0.05,
                   width=5).pack(side="left")
        tb.Label(least, text={
            "faces": "of a face, 0 to 1: higher, fewer boxes on what is not a face, and more "
                     "faces missed",
            "text": "of a piece of text, 0 to 1: higher, fewer boxes on what is not text, and "
                    "more text missed",
            "objects": "of an object, 0 to 1: higher, fewer boxes on the wrong things, and "
                       "more objects missed",
            "plates": "of a plate, 0 to 1: higher, fewer boxes on signs and stickers, and "
                      "more plates missed"}[what],
                 wraplength=330, justify="left").pack(side="left", padx=(6, 0))
        row("Least score", least, sticky="w")
        # On the graphics card only if blurbox[gpu] finds a way to it; plates never
        runtime = gpu_runtime() if what != "plates" else None
        self.gpu = tk.BooleanVar(value=bool(runtime) and load_settings()[
            {"faces": "face_gpu", "text": "text_gpu", "objects": "object_gpu"}[what]])
        self.gpu_box = None
        if what != "plates":
            self.gpu_box = tb.Checkbutton(
                body, variable=self.gpu, bootstyle="round-toggle",
                text=(f"On the graphics card ({GPU_NAMES.get(runtime, runtime)}): "
                      + {"faces": "YOLO about 3 times as fast", "text": "about 1.5 times as fast",
                         "objects": "about 2 to 4 times as fast"}[what])
                if runtime else "On the graphics card: not on a Mac"
                if sys.platform == "darwin" else
                "On the graphics card: install blurbox[gpu] to use it",
                state="normal" if runtime else "disabled")
            row("Graphics card", self.gpu_box, sticky="w")
        if what == "faces":
            excl = tb.Frame(body)
            tb.Entry(excl, textvariable=self.exclude_ids, width=12).pack(side="left")
            tb.Label(excl, text="numbers of areas in the list, e.g. 1, 4: the faces in them "
                                "are not covered", wraplength=330, justify="left").pack(
                side="left", padx=(6, 0))
            row("Leave out areas", excl, sticky="w")
            ref = tb.Frame(body)
            self.ref_dir = tk.StringVar(value=load_settings().get("face_ref_dir", ""))
            tb.Entry(ref, textvariable=self.ref_dir, width=26).pack(side="left")
            tb.Button(ref, text="Browse…", bootstyle="secondary-outline",
                      command=self._browse_ref_dir).pack(side="left", padx=(6, 0))
            tb.Label(ref, text="a folder of photos of them", justify="left").pack(
                side="left", padx=(6, 0))
            row("Leave out people", ref, sticky="w")
        row(None, tb.Label(body, text="It looks at every frame, up to 30 a second, on this PC: "
                                      "no frame is sent anywhere. The first time, the model is "
                                      "downloaded: " + {
                                          "faces": "0.3 MB for a YuNet, 7 MB for YOLO, 39 MB more "
                                                   "to leave out people.",
                                          "text": "2.4 MB.", "objects": "36 MB.",
                                          "plates": "18 MB."}[what],
                           bootstyle="secondary", wraplength=460, justify="left"),
            column=0, columnspan=2, sticky="w")
        # What Find in this frame found, once it has run
        self.tried = tb.Label(body, wraplength=460, justify="left", bootstyle="info")
        row(None, self.tried, column=0, columnspan=2, sticky="w")
        self.tried.grid_remove()
        self.tries = 0  # Find in this frame's runs: only the latest one's boxes show
        self.found = None  # what the latest found: (how many, notes), said in self.tried
        # The message says how they show, so it follows the switches that show them
        self.traces = [(v, v.trace_add("write", lambda *_: self._say_tried()))
                       for v in (app.outlines, app.show_effect)]
        buttons = tb.Frame(body)
        row(None, buttons, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tb.Button(buttons, text="Close", bootstyle="secondary",
                  command=self.destroy).pack(side="right")
        self.find_btn = tb.Button(buttons, text="Find in the whole video",
                                  icon={"faces": "person-bounding-box", "text": "fonts",
                                        "objects": "bounding-box", "plates": "car-front"}[what],
                                  bootstyle="primary", command=self._find)
        self.find_btn.pack(side="right", padx=(0, 6))
        self.try_btn = tb.Button(buttons, text="Find in this frame", icon="image",
                                 bootstyle="primary-outline", command=self._try)
        self.try_btn.pack(side="right", padx=(0, 6))
        tb.ToolTip(self.try_btn, text=f"Look for {what} in the frame on screen only, and show "
                                      "them on it (with a cyan outline while Outlines is on), "
                                      "without adding areas: "
                                      "to try the settings before the whole video")
        self.bind("<Escape>", lambda e: self.destroy())

    def _model_chosen(self):
        """Keep the least score typed for the model shown; show the chosen one's."""
        self.scores[self.shown] = self.score.get()
        self.shown = self.detector.get()
        self.score.set(self.scores[self.shown])

    def _chosen_kinds(self) -> tuple[str, ...]:
        """The kinds of object chosen in the list, in its order."""
        return tuple(OBJECT_CLASSES[i] for i in self.kinds.curselection())

    def _show_kinds(self):
        kinds = self._chosen_kinds()
        self.chosen.config(text="Click a kind to choose it, again to leave it out.\n\n"
                                + (f"Covers {len(kinds)}: {', '.join(kinds)}" if kinds
                                   else "None chosen yet."))

    def _choices(self) -> tuple[str, str, float, float, bool, tuple[str, ...],
                                tuple[int, ...], str] | None:
        """The choices made, checked and remembered: (model, effect, box size,
        least score, graphics card, kinds of object, numbers of the areas to
        leave out, folder of photos of the people to leave out); None after an error."""
        kinds = self._chosen_kinds() if self.kinds is not None else ()
        if self.kinds is not None and not kinds:
            messagebox.showerror(self.title(), "Choose at least one kind of object to cover.")
            return None
        try:
            scale = float(self.scale.get().replace(",", "."))
            if not 1 <= scale <= 3:
                raise ValueError
        except ValueError:
            messagebox.showerror(self.title(), "The box size must be a number from 1 to 3.")
            return None
        try:
            score = float(self.score.get().replace(",", "."))
            if not 0 < score < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror(self.title(),
                                 "The least score must be a number between 0 and 1.")
            return None
        name, mode = self.detector.get(), next(k for k, v in MODES.items()
                                              if v == self.mode.get())
        s = load_settings()
        excl = ()
        ref_dir = ""
        if self.what == "text":
            save_settings({**s, "text_effect": mode, "text_box_size": scale, "text_score": score,
                           "text_gpu": self.gpu.get()})
        elif self.what == "objects":
            save_settings({**s, "object_kinds": list(kinds), "object_effect": mode,
                           "object_box_size": scale, "object_score": score,
                           "object_gpu": self.gpu.get()})
        elif self.what == "plates":
            save_settings({**s, "plate_effect": mode, "plate_box_size": scale,
                           "plate_score": score})
        else:
            # Not remembered: the numbers are of this video's areas
            excl = tuple(int(v) for v in self.exclude_ids.get().replace(",", " ").split()
                         if v.strip().isdigit())
            ref_dir = self.ref_dir.get().strip()
            save_settings({**s, "face_model": name, "face_effect": mode, "face_box_size": scale,
                           "face_scores": {**s["face_scores"], name: score},
                           "face_gpu": self.gpu.get(), "face_ref_dir": ref_dir})
        return name, mode, scale, score, self.gpu.get(), kinds, excl, ref_dir

    def _browse_ref_dir(self):
        d = filedialog.askdirectory(parent=self, title="Folder of photos of the people to leave out")
        if d:
            self.ref_dir.set(d)

    def _find(self):
        if got := self._choices():
            name, mode, scale, score, gpu, kinds, excl, ref_dir = got
            self.destroy()
            self.app.start_faces(name, mode, scale, score, gpu, self.what, kinds, excl, ref_dir)

    def _try(self):
        """Find in this frame: look in the frame on screen only, in the
        background, and show what is found there with a cyan outline and the
        effect, as a search shows its boxes while it runs, without adding
        areas. The window stays open, to change the settings and try again."""
        app = self.app
        got = self._choices()
        if not got or app.frame is None or app._refuse_while_working():
            return
        name, mode, scale, score, gpu, kinds, excl, ref_dir = got
        self.tries += 1
        n, t, frame, (w, h) = self.tries, app._now(), app.frame, (app.info.width, app.info.height)
        excluded = app.areas_numbered(excl)
        self.found = None
        self.tried.config(text="Looking in this frame…")
        self.tried.grid()

        def work():
            notes = []
            try:
                bgr = np.ascontiguousarray(np.asarray(frame.convert("RGB"))[:, :, ::-1])
                detect = face_finder(name, score, gpu=gpu, say=notes.append, kinds=kinds)
                result = face_filter(detect, excluded, ref_dir, say=notes.append)(
                    bgr, t, detected_boxes(detect, bgr, scale, w, h))
            except Exception as e:  # shown in the window
                result = e
            app.events.put(("call", lambda: self._tried(n, t, mode, result, notes)))
        threading.Thread(target=work, daemon=True).start()

    def _tried(self, n: int, t: float, mode: str, result, notes: list[str]):
        app = self.app
        if n != self.tries or not self.winfo_exists() or app.scan_cancel:
            return  # a newer try, the window closed, or a search of the whole video began
        if isinstance(result, Exception):
            self.tried.config(text=f"It failed: {result}")
            return
        app.scan_boxes, app.scan_mode, app.scan_step = [(t, b) for b in result], mode, 0.0
        app.schedule_redraw()
        self.found = (len(result), notes)
        self._say_tried()

    def _say_tried(self):
        """What the latest Find in this frame found, and how it shows: with a
        cyan outline only while Outlines is on, else through the effect only
        while Show effect is on, else not at all."""
        if self.found is None or not self.winfo_exists():
            return
        (k, notes), app = self.found, self.app
        one, many = {"faces": ("face", "faces"), "text": ("piece of text", "pieces of text"),
                     "objects": ("object", "objects"), "plates": ("plate", "plates")}[self.what]
        if not k:
            text = f"No {one} in this frame: lower the least score, or try another frame."
        else:
            shown = ("shown on it with a cyan outline" if app.outlines.get() else
                     "shown on it with the effect only, since Outlines (L) is off: turn it on "
                     "to see their cyan outline" if app.show_effect.get() else
                     "not shown, since Show effect (E) and Outlines (L) are off")
            text = (f"{k} {one if k == 1 else many} in this frame, {shown}. Change the "
                    "settings and try again, or find them in the whole video.")
        self.tried.config(text=" ".join([text, *notes]))

    def destroy(self):
        for v, name in getattr(self, "traces", []):
            v.trace_remove("write", name)
        if self.tries and not self.app.scan_cancel and self.app.scan_boxes:
            self.app.scan_boxes = []  # the boxes tried go with the window
            self.app.schedule_redraw()
        super().destroy()


class ExportWindow(Dialog):
    """File > Export…: where to write the covered video, its quality, whether
    the graphics card encodes it, and what the file chosen converts or
    leaves out; Export writes it in the background."""

    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        self.title("Export")
        self.transient(app.root)
        body = tb.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        row = grid_rows(body)
        self.out = tk.StringVar(value=str(app.default_output()))
        where = tb.Frame(body)
        tb.Entry(where, textvariable=self.out, width=52).pack(side="left", fill="x", expand=True)
        tb.Button(where, text="Browse…", bootstyle="secondary-outline",
                  command=self._browse).pack(side="left", padx=(6, 0))
        row("File", where)
        quality = tb.Frame(body)
        self.crf_box = tb.Spinbox(quality, from_=0, to=63, width=4, textvariable=app.crf)
        self.crf_box.pack(side="left")
        tb.Label(quality, text="CRF: lower, better quality and a bigger file; 22 to 24 is "
                               "usually enough for HEVC", wraplength=380,
                 justify="left").pack(side="left", padx=(6, 0))
        row("Quality", quality, sticky="w")
        self.gpu_box = tb.Checkbutton(body, variable=app.gpu, bootstyle="round-toggle",
                                      text="Encode on the graphics card (NVIDIA or Intel)",
                                      command=self._show_notes)
        row("Graphics card", self.gpu_box, sticky="w")
        row(None, tb.Label(body, text="Many times faster, but at the same Quality the file "
                                      "comes out bigger. Without a graphics card that can, the "
                                      "CPU encodes.", bootstyle="secondary", wraplength=430,
                           justify="left"), sticky="w")
        row(None, tb.Separator(body), column=0, columnspan=2, pady=8)
        self.notes = tb.Label(body, wraplength=520, justify="left")
        row(None, self.notes, column=0, columnspan=2, sticky="w")
        buttons = tb.Frame(body)
        row(None, buttons, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tb.Button(buttons, text="Close", bootstyle="secondary",
                  command=self.destroy).pack(side="right")
        tb.Button(buttons, text="Export", icon="box-arrow-up-right", bootstyle="primary",
                  command=self._export).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.destroy())
        self.out.trace_add("write", lambda *_: self._show_notes())
        self._show_notes()

    def _show_notes(self):
        """What the file chosen keeps, converts or leaves out."""
        try:
            _, notes = self.app.render_command(Path(self.out.get().strip() or "covered.mp4"))
        except (ValueError, KeyError) as e:
            notes = [str(e)]
        self.notes.config(text="About this file:\n" + "\n".join(f"• {n}" for n in notes)
                          if notes else "The file keeps the video's codec, bit depth and "
                                        "colours, and every audio track, subtitle and chapter.")

    def _browse(self):
        now = Path(self.out.get().strip() or self.app.default_output())
        out = filedialog.asksaveasfilename(
            title="Export covered video as", initialdir=now.parent, initialfile=now.name,
            defaultextension=now.suffix or ".mp4", filetypes=OUTPUT_TYPES)
        if out:
            self.out.set(out)

    def _export(self):
        out = self.out.get().strip()
        if not out:
            messagebox.showerror("Export", "Choose where to write the covered video.")
        elif self.app.start_render(Path(out)):
            self.destroy()


class App:
    def __init__(self, root: tk.Tk, path: str | None = None):
        self.root = root
        root.title("Blurbox")
        # Kept on self: Tk drops an image once Python frees it
        self.icons = [tk.PhotoImage(data=png, format="png") for png in ICON_PNGS]
        root.iconphoto(True, *self.icons)
        root.geometry("1280x860")
        root.minsize(960, 640)
        # Light or dark as the system is (darkdetect: None where it cannot tell)
        self.dark = tk.BooleanVar(value=bool(darkdetect.isDark()))
        self.style = tb.Style(THEMES[self.dark.get()])

        self.video: Path | None = None
        self.info: VideoInfo | None = None
        self.project: Path | None = None  # project file, once saved or opened
        self.saved: dict | None = None  # snapshot at the last save/load
        self.areas: list[Area] = []
        self.cur: int | None = None  # selected area
        self.editing: int | None = None  # index of the range being edited
        self.frame: Image.Image | None = None
        self.photo = None
        self.scale, self.offx, self.offy = 1.0, 0, 0
        self.zoom: float | None = None  # screen px per video px; None = fit the canvas
        self.center: tuple[float, float] | None = None  # video point at the canvas centre
        self.pan: tuple[int, int] | None = None  # pointer during a right/middle drag
        self.preview = None  # (frame, areas, image): the last effect preview, reused
        self.gen = 0  # number of the latest frame request
        self.shown_gen = 0  # request whose frame is on screen
        self.shown_time: float | None = None
        self.loading = False
        self.loading_after = None
        self.repeat_after = None
        self.playing = False
        self.play_after = None
        self.play_from = (0.0, 0.0)  # clock and video time where playback started
        self.redraw_pending = False
        self.syncing = False  # filling the widgets from an area: ignore traces
        self.scrubbing = False  # timeline being dragged
        self.drag = None
        self.proc: subprocess.Popen | None = None
        self.render_out: Path | None = None  # the file the render writes
        self.cancelled = False
        self.scan_cancel: threading.Event | None = None  # set while an AI scan runs
        self.working = False  # a render or an AI scan runs (see _set_busy)
        self.scan_mode = "blur"  # effect of the areas the running scan adds
        self.scan_boxes: list[tuple[float, Rect]] = []  # its answers so far: (time, box)
        self.scan_step: float | None = None
        self.events: queue.Queue = queue.Queue()
        self.worker = FrameWorker(self.events)
        self.worker.start()

        self.pos = tk.DoubleVar(value=0)
        self.time_text = tk.StringVar(value="")
        self.zoom_text = tk.StringVar(value="")
        self.rect_vars = {k: tk.StringVar(value="0") for k in "xywh"}
        self.mode = tk.StringVar(value="black")
        self.strength = tk.StringVar(value="20")
        self.crf = tk.StringVar(value="18")
        settings = load_settings()
        self.gpu = tk.BooleanVar(value=settings["gpu"])
        self.numbers = tk.BooleanVar(value=settings["numbers"])  # and the areas off now
        self.outlines = tk.BooleanVar(value=settings["outlines"])
        for name, var in [("gpu", self.gpu), ("numbers", self.numbers),
                          ("outlines", self.outlines)]:
            var.trace_add("write", lambda *_, n=name, v=var: save_settings(
                {**load_settings(), n: v.get()}))
        self.start_text = tk.StringVar()
        self.end_text = tk.StringVar()
        self.show_effect = tk.BooleanVar(value=True)
        self.undo = None  # (what, areas before, areas after) of the last merge
        self.full = tk.BooleanVar(value=False)  # selected area covers the whole frame
        self.status = tk.StringVar(value="Open a video to start.")

        self._build()
        self.dark.trace_add("write", lambda *_: self._set_theme())
        for v in (*self.rect_vars.values(), self.full):
            v.trace_add("write", lambda *_: self._area_edited())
        self.mode.trace_add("write", lambda *_: self._area_edited("mode"))
        self.strength.trace_add("write", lambda *_: self._area_edited("strength"))
        self.show_effect.trace_add("write", lambda *_: self.schedule_redraw())
        self.numbers.trace_add("write", lambda *_: self.draw_areas())
        self.outlines.trace_add("write", lambda *_: self.draw_areas())
        self.pos.trace_add("write", lambda *_: self.timeline.draw_playhead())
        # While a range is edited, the timeline shows Start/End as they change
        for v in (self.start_text, self.end_text):
            v.trace_add("write", lambda *_: self.editing is not None and self.timeline.redraw())
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_after = root.after(POLL_MS, self._poll)
        try:  # files dropped on the window open as with File > Open
            from tkinterdnd2 import DND_FILES, TkinterDnD
            TkinterDnD.require(root)
            if not isinstance(root, tk.BaseWidget):  # a tk.Tk, as main() makes:
                # tkinterdnd2 equips only widgets and its own Tk, tk.Tk + DnDWrapper
                root.__class__ = type("Tk", (type(root), TkinterDnD.DnDWrapper), {})
            root.drop_target_register(DND_FILES)
            root.dnd_bind("<<Drop>>", self._drop)
        except (ImportError, RuntimeError, tk.TclError):
            pass  # no drag and drop here: the menus still open files
        if path:
            self.open_path(path)

    # UI layout ------------------------------------------------------------

    def _build(self):
        r = self.root
        self.font_head = tb.nametofont("TkDefaultFont").copy()
        self.font_head.configure(weight="bold")
        self._build_menu()

        # Toolbar: files on the left, output on the right
        top = tb.Frame(r, padding=(8, 6))
        top.pack(fill="x")
        for text, icon, command, tip in [
                ("Open video", "film", self.choose_video, "Open a video to cover"),
                ("Open project", "folder2-open", self.open_project, "Open a project (Ctrl+O)"),
                ("Save", "save", self.save_project, "Save the project (Ctrl+S)"),
                ("LLM search", "stars", self.find_areas,
                 "Ask a vision LLM to find faces, number plates or personal data and add areas")]:
            b = tb.Button(top, text=text, icon=icon, bootstyle="ghost", command=command)
            b.pack(side="left", padx=(0, 2))
            tb.ToolTip(b, text=tip)
        tb.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8, pady=4)
        show = tb.Checkbutton(top, text="Show effect (E)", variable=self.show_effect,
                              bootstyle="round-toggle")
        show.pack(side="left", padx=4)
        tb.ToolTip(show, text="On: the frame shows the areas covered (blur, pixelate, black "
                              "box) as the render will. Off: the original frame, with only "
                              "the areas' outlines, to see what is under them")
        nums = tb.Checkbutton(top, text="Numbers (N)", variable=self.numbers,
                              bootstyle="round-toggle")
        nums.pack(side="left", padx=4)
        tb.ToolTip(nums, text="On: every area's outline with its number, \"off\" on the areas "
                              "not covering this frame. Off: only the areas covering this frame, "
                              "without numbers, to see more of the picture; the selected area "
                              "is always shown")
        lines = tb.Checkbutton(top, text="Outlines (L)", variable=self.outlines,
                               bootstyle="round-toggle")
        lines.pack(side="left", padx=4)
        tb.ToolTip(lines, text="On: a yellow outline around every area. Off: the effect "
                               "alone, as the render will look; the selected area keeps "
                               "its red outline, and a click on an area still selects it")
        tb.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8, pady=4)
        for icon, command, tip in [
                ("zoom-out", lambda: self.zoom_by(1 / ZOOM_STEP), "Zoom out (-, or the wheel)"),
                (None, None, ("Zoom (100% = actual size): drag with the right or middle "
                              "button to move around the zoomed frame")),
                ("zoom-in", lambda: self.zoom_by(ZOOM_STEP), "Zoom in (+, or the wheel)"),
                ("aspect-ratio", lambda: self.zoom_to(None), "Fit the frame to the window (0)")]:
            w = (tb.Label(top, textvariable=self.zoom_text, width=5, anchor="center") if icon is None
                 else tb.Button(top, icon=icon, icon_only=True, bootstyle="ghost", command=command))
            w.pack(side="left")
            tb.ToolTip(w, text=tip)

        self.render_btn = tb.Button(top, text="Export…", icon="box-arrow-up-right",
                                    bootstyle="primary", command=self.render)
        self.render_btn.pack(side="right")
        tb.ToolTip(self.render_btn, text="Write the covered video: the file, its quality and "
                                         "the graphics card are chosen in the Export window")
        tb.Separator(top, orient="vertical").pack(side="right", fill="y", padx=8, pady=4)
        # The ffmpeg command is in Tools → ffmpeg…
        b = tb.Button(top, icon="moon-stars", icon_only=True, bootstyle="ghost",
                      command=self._toggle_theme)
        b.pack(side="right", padx=(2, 0))
        tb.ToolTip(b, text="Dark theme on/off")
        tb.Separator(r).pack(fill="x")

        # Status bar, packed before the body so a small window shrinks the body
        status = tb.Frame(r, padding=(10, 4))
        status.pack(side="bottom", fill="x")
        tb.Label(status, textvariable=self.status).pack(side="left", fill="x", expand=True)
        tb.Label(status, text="© 2026 blurbox", bootstyle="secondary").pack(side="right", padx=(10, 0))
        self.file_label = tb.Label(status, text="", bootstyle="secondary")
        self.file_label.pack(side="right")
        # Shown only while rendering (see _set_busy)
        self.cancel_btn = tb.Button(status, text="Cancel", icon="x-lg", bootstyle="danger-ghost",
                                    command=self.cancel, state="disabled")
        self.progress = tb.Progressbar(status, maximum=100, length=180, bootstyle="striped")
        tb.Separator(r).pack(side="bottom", fill="x")

        body = tb.Panedwindow(r, orient="horizontal")
        body.pack(fill="both", expand=True)

        # Left: the frame, and the seek bar under it
        player = tb.Frame(body)
        body.add(player, weight=1)
        self.canvas = tk.Canvas(player, background=VIDEO_BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.render_canvas())
        self.canvas.bind("<ButtonPress-1>", self._press)
        for mod in ("Shift", "Control"):  # as in the list of areas
            self.canvas.bind(f"<{mod}-ButtonPress-1>", self._toggle_press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<MouseWheel>", self._wheel)
        for button in (4, 5):  # the wheel on X11 with Tk 8.6
            self.canvas.bind(f"<ButtonPress-{button}>", self._wheel)
        for button in (2, 3):  # left drag draws areas, so middle and right pan
            self.canvas.bind(f"<ButtonPress-{button}>", self._pan_press)
            self.canvas.bind(f"<B{button}-Motion>", self._pan_motion)
            self.canvas.bind(f"<ButtonRelease-{button}>", self._pan_release)

        seek = tb.Frame(player, padding=(6, 6))
        seek.pack(fill="x")
        self.start_btn = tb.Button(seek, icon="skip-start-fill", icon_only=True,
                                   bootstyle="ghost", command=lambda: self.seek(0))
        self.start_btn.pack(side="left")
        tb.ToolTip(self.start_btn, text="Back to the start (Home)")
        self.play_btn = tb.Button(seek, icon="play-fill", icon_only=True, bootstyle="ghost",
                                  command=self.toggle_play)
        self.play_btn.pack(side="left")
        tb.ToolTip(self.play_btn, text="Play / pause (Space). Plays here, without sound, with "
                                       "the areas and, with Show effect on, their effects; "
                                       "frames are skipped when the PC cannot keep up")
        for icon, step, frame, tip in [
                ("chevron-double-left", -1, False, "Back 1 s (←), hold to repeat"),
                ("chevron-left", -1, True, "Back 1 frame (Shift+←), hold to repeat"),
                ("chevron-right", 1, True, "Forward 1 frame (Shift+→), hold to repeat"),
                ("chevron-double-right", 1, False, "Forward 1 s (→), hold to repeat")]:
            self._repeat_button(seek, icon, tip, lambda s=step, f=frame: self.step(s, f))
        # The time first, so a narrow window shrinks the timeline, not it
        tb.Label(seek, textvariable=self.time_text).pack(side="right")
        self.timeline = Timeline(seek, self)
        self.timeline.pack(side="left", fill="x", expand=True, padx=(8, 8))

        # Right: the areas and the selected one's settings, scrolling when the
        # window is too short for them (sized to them at the end of _build)
        side = self.side = tb.ScrolledFrame(body, padding=(14, 10, 14, 10), auto_hide=True)

        sec = self._section(side, "Areas")
        lf = tb.Frame(sec)
        lf.pack(fill="x")
        self.area_list = tb.Listbox(lf, height=6, exportselection=False, activestyle="none",
                                    selectmode="extended")  # Ctrl/Shift+click, to merge
        bar = tb.Scrollbar(lf, orient="vertical", command=self.area_list.yview)
        self.area_list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.area_list.pack(side="left", fill="x", expand=True)
        self.area_list.bind("<<ListboxSelect>>", self._area_selected)
        ab = tb.Frame(sec)
        ab.pack(fill="x", pady=(6, 0))
        tb.Button(ab, text="New area", icon="plus-lg", command=self.new_area).pack(side="left")
        tb.Button(ab, text="Duplicate", icon="files",
                  command=self.duplicate_area).pack(side="left", padx=4)
        tb.Button(ab, text="Delete", icon="trash3", bootstyle="danger-outline",
                  command=self.delete_area).pack(side="right")
        tb.Button(ab, text="Delete all", icon="trash3-fill", bootstyle="danger-outline",
                  command=self.delete_all).pack(side="right", padx=(0, 4))
        ab = tb.Frame(sec)
        ab.pack(fill="x", pady=(4, 0))
        self.select_all_btn = tb.Button(ab, text="Select all", icon="check2-all",
                                        command=self.select_all_areas)
        self.select_all_btn.pack(side="left")
        tb.ToolTip(self.select_all_btn, text="Select every area: a new effect or strength "
                                             "then changes them all, and Delete removes them")

        sec = self._section(side, "Time ranges")
        sec.columnconfigure(1, weight=1)
        for i, (label, var, key) in enumerate([("Start", self.start_text, "I"),
                                               ("End", self.end_text, "O")]):
            tb.Label(sec, text=label).grid(row=i, column=0, sticky="w", padx=(0, 10), pady=2)
            entry = tb.Entry(sec, textvariable=var, width=12)
            entry.grid(row=i, column=1, sticky="ew", pady=2)
            entry.bind("<Return>", lambda e: self.add_range())
            b = tb.Button(sec, text=f"Current ({key})", icon="geo-alt", bootstyle="ghost",
                          command=lambda v=var: self.mark(v))
            b.grid(row=i, column=2, sticky="ew", padx=(4, 0), pady=2)
            tb.ToolTip(b, text=f"Put the current time in {label} ({key})")
        row = tb.Frame(sec)
        row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 6))
        self.add_btn = tb.Button(row, text="Add range", icon="plus-lg", bootstyle="primary",
                                 command=self.add_range)
        self.add_btn.pack(side="left")
        # Shown only while a range is being edited (see _show_editing)
        self.cancel_edit_btn = tb.Button(row, text="Cancel", command=self.cancel_edit)
        tb.Button(row, text="Remove", icon="trash3", bootstyle="danger-outline",
                  command=self.remove_range).pack(side="right")
        lf = tb.Frame(sec)
        lf.grid(row=3, column=0, columnspan=3, sticky="ew")
        self.range_list = tb.Listbox(lf, height=4, exportselection=False, activestyle="none")
        bar = tb.Scrollbar(lf, orient="vertical", command=self.range_list.yview)
        self.range_list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.range_list.pack(side="left", fill="x", expand=True)
        self.range_list.bind("<<ListboxSelect>>", self._range_selected)
        self.range_list.bind("<Double-Button-1>", lambda e: self.edit_range())
        tb.Label(sec, text="No ranges = always (start to end). Each range has its own "
                           "position: click one to go to it, then move or resize the area. "
                           "Double-click a range, here or on the timeline, to edit its "
                           "times: seconds, m:ss or h:mm:ss.fff",
                 bootstyle="secondary", wraplength=SIDEBAR_WRAP, justify="left",
                 ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))

        sec = self._section(side, "Selected area")
        sec.columnconfigure(1, weight=1)
        pad = {"pady": 3}
        tb.Label(sec, text="Position (px)").grid(row=0, column=0, sticky="nw", padx=(0, 10), **pad)
        pos = tb.Frame(sec)
        pos.grid(row=0, column=1, sticky="w", **pad)
        self.rect_boxes = []
        for i, k in enumerate("xywh"):
            tb.Label(pos, text=k.upper()).grid(row=i // 2, column=(i % 2) * 2, sticky="e",
                                               padx=(0 if i % 2 == 0 else 12, 4), pady=2)
            box = tb.Spinbox(pos, from_=0, to=99999, width=6, textvariable=self.rect_vars[k])
            box.grid(row=i // 2, column=(i % 2) * 2 + 1, pady=2)
            self.rect_boxes.append(box)
        tb.Checkbutton(sec, text="Whole frame", variable=self.full,
                       bootstyle="round-toggle").grid(row=1, column=1, sticky="w", **pad)

        tb.Label(sec, text="Effect").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=(10, 3))
        eff = tb.Frame(sec)
        eff.grid(row=2, column=1, sticky="w", pady=(10, 3))
        icons = {"none": "ban", "black": "square-fill", "blur": "droplet-half",
                 "pixelate": "grid-3x3-gap-fill"}
        for value, label in MODES.items():
            tb.Radiobutton(eff, text=label, value=value, variable=self.mode,
                           icon=icons.get(value),
                           bootstyle="primary-outline-toolbutton").pack(side="left")
        self.strength_label = tb.Label(sec, text="")
        self.strength_label.grid(row=3, column=0, sticky="w", padx=(0, 10), **pad)
        self.strength_box = tb.Spinbox(sec, from_=1, to=200, width=6, textvariable=self.strength)
        self.strength_box.grid(row=3, column=1, sticky="w", **pad)
        side.update_idletasks()
        side.container.config(width=side.winfo_reqwidth() + side._vbar.winfo_reqwidth())
        # Only now: on Linux the window is already on screen, and a pane keeps
        # the width it is added with
        body.add(side.container, weight=0)

        r.bind("<Control-s>", lambda e: self.save_project())
        r.bind("<Control-S>", lambda e: self.save_project(ask=True))
        r.bind("<Control-o>", lambda e: self.open_project())
        r.bind("<Control-z>", lambda e: self._key(e, self.undo_last))
        r.bind("<space>", self._space)
        r.bind("<Home>", lambda e: self._key(e, lambda: self.seek(0), arrows=True))
        for key, step in [("Left", -1), ("Right", 1)]:
            r.bind(f"<{key}>", lambda e, s=step: self._key(e, lambda: self.step(s), arrows=True))
            r.bind(f"<Shift-{key}>", lambda e, s=step:
                   self._key(e, lambda: self.step(s, True), arrows=True))
        for key, action in [("i", lambda: self.mark(self.start_text)),
                            ("o", lambda: self.mark(self.end_text)),
                            ("e", lambda: self.show_effect.set(not self.show_effect.get())),
                            ("n", lambda: self.numbers.set(not self.numbers.get())),
                            ("l", lambda: self.outlines.set(not self.outlines.get()))]:
            r.bind(f"<Key-{key}>", lambda e, a=action: self._key(e, a))
            r.bind(f"<Key-{key.upper()}>", lambda e, a=action: self._key(e, a))
        for keys, action in [(("plus", "equal", "KP_Add"), lambda: self.zoom_by(ZOOM_STEP)),
                             (("minus", "KP_Subtract"), lambda: self.zoom_by(1 / ZOOM_STEP)),
                             (("0",), lambda: self.zoom_to(None)),
                             (("1",), lambda: self.zoom_to(1.0))]:
            for key in keys:
                r.bind(f"<Key-{key}>", lambda e, a=action: self._key(e, a))
        r.bind("<Return>", lambda e: self._key(e, self.add_range))
        r.bind("<Escape>", lambda e: self.cancel_edit())
        self._mode_changed()
        self._theme_colors()

    def _build_menu(self):
        menu = tb.Menu(self.root)
        file = tb.Menu(menu, tearoff=False)
        file.add_command(label="Open video…", command=self.choose_video)
        file.add_command(label="Open project…", accelerator="Ctrl+O", command=self.open_project)
        file.add_command(label="Save project", accelerator="Ctrl+S", command=self.save_project)
        file.add_command(label="Save project as…", accelerator="Ctrl+Shift+S",
                         command=lambda: self.save_project(ask=True))
        file.add_separator()
        file.add_command(label="Export…", command=self.render)
        file.add_separator()
        file.add_command(label="Quit", command=self.close)
        menu.add_cascade(label="File", menu=file)
        area = tb.Menu(menu, tearoff=False)
        area.add_command(label="New area", command=self.new_area)
        area.add_command(label="Duplicate", command=self.duplicate_area)
        area.add_command(label="Delete", command=self.delete_area)
        area.add_command(label="Delete all areas…", command=self.delete_all)
        area.add_separator()
        area.add_command(label="Merge nearby areas…", command=lambda: self.info and MergeWindow(self))
        area.add_command(label="Merge selected", command=self.merge_selected)
        area.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo_last)
        menu.add_cascade(label="Area", menu=area)
        view = tb.Menu(menu, tearoff=False)
        view.add_checkbutton(label="Show effect", accelerator="E", variable=self.show_effect)
        view.add_checkbutton(label="Numbers", accelerator="N", variable=self.numbers)
        view.add_checkbutton(label="Outlines", accelerator="L", variable=self.outlines)
        view.add_checkbutton(label="Dark theme", variable=self.dark)
        view.add_separator()
        view.add_command(label="Zoom in", accelerator="+", command=lambda: self.zoom_by(ZOOM_STEP))
        view.add_command(label="Zoom out", accelerator="-",
                         command=lambda: self.zoom_by(1 / ZOOM_STEP))
        view.add_command(label="Fit to window", accelerator="0", command=lambda: self.zoom_to(None))
        view.add_command(label="Actual size", accelerator="1", command=lambda: self.zoom_to(1.0))
        menu.add_cascade(label="View", menu=view)
        ai = tb.Menu(menu, tearoff=False)
        ai.add_command(label="LLM search…", command=self.find_areas)
        ai.add_command(label="LLM settings…", command=lambda: AiSettingsWindow(self))
        ai.add_separator()
        ai.add_command(label="Face detection…", command=self.face_detection)
        ai.add_command(label="Text detection…", command=lambda: self.face_detection("text"))
        ai.add_command(label="Object detection…",
                       command=lambda: self.face_detection("objects"))
        ai.add_command(label="Plate detection…", command=lambda: self.face_detection("plates"))
        menu.add_cascade(label="AI", menu=ai)
        tools = tb.Menu(menu, tearoff=False)
        tools.add_command(label="ffmpeg…", command=self.show_ffmpeg)
        menu.add_cascade(label="Tools", menu=tools)
        helpm = tb.Menu(menu, tearoff=False)
        helpm.add_command(label="Keyboard shortcuts", command=self.show_shortcuts)
        menu.add_cascade(label="Help", menu=helpm)
        self.root.config(menu=menu)

    def _section(self, parent, title: str) -> tb.Frame:
        """A titled group of the sidebar; widgets go into the frame returned."""
        tb.Label(parent, text=title, font=self.font_head).pack(anchor="w")
        tb.Separator(parent).pack(fill="x", pady=(3, 8))
        frame = tb.Frame(parent)
        frame.pack(fill="x", pady=(0, 16))
        return frame

    def _toggle_theme(self):
        self.dark.set(not self.dark.get())

    def _set_theme(self):
        self.style.theme_use(THEMES[self.dark.get()])
        self._theme_colors()

    def _theme_colors(self):
        """Colours the theme does not set, or would set otherwise: a theme
        switch repaints the plain Tk widgets, so this runs after each."""
        c = self.style.colors
        self.canvas.config(background=VIDEO_BG)
        self.timeline.config(background=c.bg)
        for lb in (self.area_list, self.range_list):
            lb.config(selectbackground=c.primary, selectforeground=c.selectfg)
        self.timeline.redraw()

    def show_shortcuts(self):
        width = max(len(k) for k, _ in SHORTCUTS)
        messagebox.showinfo("Keyboard shortcuts",
                            "\n".join(f"{k:<{width}}   {what}" for k, what in SHORTCUTS))

    def _repeat_button(self, parent, icon: str, tip: str, action):
        """A button that acts on press and, held down, repeats after a delay.
        Each repeat waits for the previous frame to be on screen."""
        b = tb.Button(parent, icon=icon, icon_only=True, bootstyle="ghost")
        b.pack(side="left")
        tb.ToolTip(b, text=tip)

        def tick():
            if self.shown_gen == self.gen:
                action()
            self.repeat_after = self.root.after(REPEAT_MS, tick)

        def press(_):
            self._stop_repeat()
            action()
            self.repeat_after = self.root.after(REPEAT_DELAY_MS, tick)

        b.bind("<ButtonPress-1>", press, add="+")
        b.bind("<ButtonRelease-1>", lambda e: self._stop_repeat(), add="+")
        b.bind("<Leave>", lambda e: self._stop_repeat(), add="+")

    def _stop_repeat(self):
        if self.repeat_after:
            self.root.after_cancel(self.repeat_after)
            self.repeat_after = None

    def _key(self, event, action, arrows: bool = False):
        # Letters and Enter belong to the text fields; arrows also to lists
        typing = (tk.Entry, ttk.Entry, ttk.Spinbox) + ((tk.Listbox,) if arrows else ())
        if not isinstance(event.widget, typing) and self.info:
            action()

    def _mode_changed(self):
        mode = self.mode.get()
        self.strength_label.config(text={"black": "", "blur": "Blur strength",
                                         "pixelate": "Block size (px)", "none": ""}[mode])
        self.strength_box.config(state="disabled" if mode in ("black", "none") else "normal")

    # Video and frames -----------------------------------------------------

    def open_path(self, path: str):
        """Open a video or a project, as File > Open would: asking first
        only if the work open has unsaved changes."""
        if path.lower().endswith(PROJECT_SUFFIXES):
            self.open_project(path)
        elif not self._refuse_while_working() and self._confirm_discard():
            self.open_video(path)

    def _drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if not paths:
            return
        before = (self.video, self.project)
        self.open_path(paths[0])
        if len(paths) > 1 and (self.video, self.project) != before:
            self.status.set(f"{len(paths)} files dropped: opened the first, "
                            f"{Path(paths[0]).name}. Drop one at a time.")

    def choose_video(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(title="Open video", filetypes=VIDEO_TYPES)
        if path:
            self.open_video(path)

    def open_video(self, path: str) -> bool:
        if self._refuse_while_working():
            return False
        try:
            info = probe(Path(path))
        except Exception as e:
            messagebox.showerror("Cannot open video", str(e))
            return False
        self.video, self.info = Path(path), info
        self.project = None
        self.frame = None
        self.preview = None
        self.zoom, self.center = None, None
        self.shown_time = None
        self.cancel_edit()
        self.areas, self.cur = [], None
        self.undo = None  # the last step was on the other video
        self._refresh_areas()
        depth = "10-bit " if "10" in info.pix_fmt else "12-bit " if "12" in info.pix_fmt else ""
        hdr = " HDR" if info.color.get("-color_trc") in ("smpte2084", "arib-std-b67") else ""
        self.file_label.config(text=f"{self.video.name}   {info.width}×{info.height}, "
                                    f"{fmt_time(info.duration)}, {info.fps:.2f} fps, "
                                    f"{depth}{info.codec.upper()}{hdr}")
        self.status.set("Drag on the frame to draw the first area.")
        self.saved = self._snapshot()
        self._update_title()
        self.seek(0)
        return True

    # Projects -------------------------------------------------------------

    def _snapshot(self) -> dict:
        """Everything a project stores except the playback position."""
        return {"areas": [a.to_json() for a in self.areas], "crf": self.crf.get()}

    def _dirty(self) -> bool:
        return self.video is not None and self._snapshot() != self.saved

    def _confirm_discard(self) -> bool:
        """True if it is fine to replace the current work."""
        if not self._dirty():
            return True
        answer = messagebox.askyesnocancel("Unsaved changes", "Save the current project first?")
        if answer is None:
            return False
        return self.save_project() if answer else True

    def _update_title(self):
        name = self.project.name if self.project else (self.video.name if self.video else "")
        self.root.title(f"{name} – Blurbox" if name else "Blurbox")

    def save_project(self, ask: bool = False) -> bool:
        if not self.video:
            messagebox.showerror("Cannot save", "Open a video first.")
            return False
        path = self.project
        if ask or path is None:
            path = filedialog.asksaveasfilename(
                title="Save project", initialdir=self.video.parent,
                initialfile=f"{self.video.stem}.blurbox", defaultextension=".blurbox",
                filetypes=PROJECT_TYPES)
            if not path:
                return False
            path = Path(path)
        try:
            crf = int(self.crf.get())
        except ValueError:
            crf = 18
        data = project_data(self.video, path, self.areas, crf, self.pos.get())
        try:
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        except OSError as e:
            messagebox.showerror("Cannot save project", str(e))
            return False
        self.project = path
        self.saved = self._snapshot()
        self._update_title()
        self.status.set(f"Project saved: {path}")
        return True

    def open_project(self, path: str | None = None):
        if self._refuse_while_working() or not self._confirm_discard():
            return
        if path is None:
            path = filedialog.askopenfilename(title="Open project", filetypes=PROJECT_TYPES)
            if not path:
                return
        path = Path(path)
        try:
            data, areas, candidates = read_project(path)
        except (OSError, ValueError) as e:
            messagebox.showerror("Cannot open project", str(e))
            return
        video = next((c for c in candidates if c.is_file()), None)
        if video is None:
            missing = candidates[-1].name if candidates else "the video"
            messagebox.showwarning("Video not found", f"Cannot find {missing}. Please locate it.")
            chosen = filedialog.askopenfilename(title=f"Locate {missing}", filetypes=VIDEO_TYPES)
            if not chosen:
                return
            video = Path(chosen)
        if not self.open_video(str(video)):
            return

        self.areas = areas
        self.cur = 0 if areas else None
        self.crf.set(str(data.get("crf", 18)))
        self._refresh_areas()
        self.project = path
        # A relocated video counts as a change, so the new path gets saved
        self.saved = self._snapshot() if video in candidates else None
        self._update_title()
        self.status.set(f"Project loaded: {path}")
        self.seek(float(data.get("position", 0)))

    # Seeking --------------------------------------------------------------

    def seek(self, t: float):
        self.pause()
        if self.info:
            self.pos.set(min(max(t, 0), self.info.duration))
            self._show_time()
            self.request_frame()

    def _show_time(self):
        self.time_text.set(f"{fmt_time(self.pos.get())} / {fmt_time(self.info.duration)}")

    def _snap(self):
        """Move the playhead exactly onto the time of the frame on screen, so
        marks and frame steps use real frame timestamps."""
        if self.shown_time is not None and self.shown_gen == self.gen:
            self.pos.set(self.shown_time)
            self._show_time()

    def _scrub_end(self, _=None):
        self.scrubbing = False
        self._snap()
        if self.shown_gen != self.gen:
            self._arm_loading()

    def step(self, step: int, frame: bool = False):
        """Move `step` seconds, or `step` frames when `frame` is true."""
        if self.info:
            self.seek(self.pos.get() + step * (1 / self.info.fps if frame else 1))

    def request_frame(self):
        if not self.video:
            return
        self.gen += 1
        self.worker.submit(self.gen, self.video, self.info, self.pos.get())
        self._arm_loading()

    def _arm_loading(self):
        # A frame that takes a while is replaced by "Loading…" rather than
        # leaving a stale one on screen; quick ones just swap in
        if self.loading_after:
            self.root.after_cancel(self.loading_after)
        self.loading_after = self.root.after(LOADING_MS, self._show_loading)

    def _show_loading(self):
        self.loading_after = None
        # While scrubbing, intermediate frames are more useful than a placeholder
        if (self.shown_gen != self.gen and not self.scrubbing and not self.loading
                and not self.playing):
            self.loading = True
            self.render_canvas()

    # Drawing --------------------------------------------------------------

    def schedule_redraw(self):
        """Redraw once when Tk is idle, however many edits come in first."""
        if not self.redraw_pending:
            self.redraw_pending = True
            self.root.after_idle(self._redraw)

    def _redraw(self):
        self.redraw_pending = False
        self.render_canvas()
        self.timeline.redraw()

    def _active_items(self, t: float) -> list[tuple[Area, tuple[int, int, int, int]]]:
        pad = 0.5 / self.info.fps
        items = []
        for a in self.areas:
            rect = a.clipped(self.info.width, self.info.height, t)
            if rect and a.active(t, pad):
                items.append((a, rect))
        return items + self._scan_items(t)

    def _scan_near(self, when: float, t: float) -> bool:
        """Whether a box the scan found at `when` shows at time `t`: from half
        a step before its frame to half after."""
        return abs(when - t) <= (self.scan_step or 0) / 2 + 0.5 / self.info.fps

    def _scan_items(self, t: float) -> list[tuple[Area, tuple[int, int, int, int]]]:
        """The boxes the running scan has had so far, as a preview until its
        areas come."""
        items = []
        for when, box in self.scan_boxes:
            if self._scan_near(when, t):  # an hour's scan has 100,000s of boxes
                a = Area(*box, self.scan_mode)
                if rect := a.clipped(self.info.width, self.info.height):
                    items.append((a, rect))
        return items

    def render_canvas(self):
        self.canvas.delete("img")
        self.canvas.delete("rect")
        if self.loading:
            self.canvas.create_text(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                    text="Loading…", fill="#c0c0c0", font=("TkDefaultFont", 16),
                                    tags="img")
            return
        if self.frame is None:
            return
        img = self._preview_image()
        self._layout()
        self.zoom_text.set(f"{self.scale * 100:.0f}%")
        # Scale only the part of the frame in view, so a deep zoom costs no
        # more than the fit
        s, (iw, ih) = self.scale, img.size
        x0, y0 = max(0, round(self.offx)), max(0, round(self.offy))
        x1 = min(self.canvas.winfo_width(), round(self.offx + iw * s))
        y1 = min(self.canvas.winfo_height(), round(self.offy + ih * s))
        if x1 > x0 and y1 > y0:
            box = (max(0.0, (x0 - self.offx) / s), max(0.0, (y0 - self.offy) / s),
                   min(iw, (x1 - self.offx) / s), min(ih, (y1 - self.offy) / s))
            sharp = self.zoom is not None and s >= SHARP_ZOOM
            resample = Image.Resampling.NEAREST if sharp else Image.Resampling.BILINEAR
            self.photo = ImageTk.PhotoImage(img.resize((x1 - x0, y1 - y0), resample, box=box))
            self.canvas.create_image(x0, y0, anchor="nw", image=self.photo, tags="img")
            self.canvas.tag_lower("img")
        self.draw_areas()

    def _preview_image(self) -> Image.Image:
        """The frame, with the active areas' effects when they are shown. The
        result is kept, so zooming and panning do not run the filters again."""
        if not self.show_effect.get():
            return self.frame
        t = self.shown_time if self.shown_time is not None else self.pos.get()
        items = self._active_items(t)
        key = [(a.mode, a.strength, rect) for a, rect in items]
        if self.preview and self.preview[0] is self.frame and self.preview[1] == key:
            return self.preview[2]
        try:
            img = apply_effects(self.frame, items)
        except Exception as e:
            self.status.set(f"Preview error: {e}")
            return self.frame
        self.preview = (self.frame, key, img)
        return img

    def _fit_scale(self) -> float:
        iw, ih = self.frame.size
        return min(self.canvas.winfo_width() / iw, self.canvas.winfo_height() / ih)

    def _layout(self):
        """Set the frame's scale and offset on the canvas from the zoom and
        the view centre. Along each axis the frame is centred while it is
        smaller than the canvas, and otherwise leaves no empty band."""
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        iw, ih = self.frame.size
        fit = self._fit_scale()
        s = fit if self.zoom is None else min(max(self.zoom, min(fit, 1.0)), max(fit, MAX_ZOOM_PX))
        cx, cy = self.center or (iw / 2, ih / 2)

        def offset(c, view, size):
            if size * s <= view:
                return (view - size * s) / 2
            return min(0.0, max(view - size * s, view / 2 - c * s))

        self.scale = s
        self.offx, self.offy = offset(cx, cw, iw), offset(cy, ch, ih)
        # Keep the centre as clamped, so a pan past an edge leaves nothing to undo
        self.center = ((cw / 2 - self.offx) / s, (ch / 2 - self.offy) / s)

    def _hidden(self, i: int) -> bool:
        """Whether area `i` is left off the frame: with Numbers off, an area
        not covering this frame, unless it is the selected one."""
        if self.numbers.get() or i == self.cur or i in self.area_list.curselection():
            return False
        t = self.shown_time if self.shown_time is not None else self.pos.get()
        return not self.areas[i].active(t, 0.5 / self.info.fps)

    def draw_areas(self):
        """Outlines: the selected areas red, the others yellow; thin and marked
        "off" when the area is not active at the current time. With Numbers
        off, no numbers, and only the areas active now and the selected ones."""
        self.canvas.delete("rect")
        if self.frame is None or self.loading:
            return
        t = self._now()
        pad = 0.5 / self.info.fps
        cur = self.current()
        if cur and (cur.keys or cur.places):  # the fields follow it as it moves
            now = [str(v) for v in cur.rect_at(t)]
            if [self.rect_vars[k].get() for k in "xywh"] != now:
                self.syncing = True
                try:
                    for k, v in zip("xywh", now):
                        self.rect_vars[k].set(v)
                finally:
                    self.syncing = False
        sel = set(self.area_list.curselection()) | {self.cur}
        # Selected areas last, on top, and the one being edited above them
        order = sorted(range(len(self.areas)), key=lambda i: (i == self.cur, i in sel))
        for i in order:
            a = self.areas[i]
            if (not a.full and (a.w <= 0 or a.h <= 0)) or self._hidden(i):
                continue
            if not self.outlines.get() and i not in sel:
                continue  # the effect alone; still there to click on
            x, y, w, h = (0, 0, self.info.width, self.info.height) if a.full else a.rect_at(t)
            c = [self.offx + x * self.scale, self.offy + y * self.scale,
                 self.offx + (x + w) * self.scale, self.offy + (y + h) * self.scale]
            color = "#ff3030" if i in sel else "#ffd000"
            # Thin outline and "off" when the area is not covering this frame
            # (Tk on Windows draws wide dashed lines as grey dots, so no dashes)
            on = a.active(t, pad)
            self.canvas.create_rectangle(*c, outline="black", width=4 if on else 3, tags="rect")
            self.canvas.create_rectangle(*c, outline=color, width=2 if on else 1, tags="rect")
            if self.numbers.get():
                self._draw_number(c, f"{i + 1}" if on else f"{i + 1} off", color)
            if i == self.cur and not a.full:  # resize handles: corners and edge midpoints
                mx, my = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
                for hx, hy in [(c[0], c[1]), (mx, c[1]), (c[2], c[1]), (c[2], my),
                               (c[2], c[3]), (mx, c[3]), (c[0], c[3]), (c[0], my)]:
                    self.canvas.create_rectangle(hx - 4, hy - 4, hx + 4, hy + 4, fill="white",
                                                 outline="black", tags="rect")
        for _, (x, y, w, h) in self._scan_items(t) if self.outlines.get() else []:
            c = [self.offx + x * self.scale, self.offy + y * self.scale,
                 self.offx + (x + w) * self.scale, self.offy + (y + h) * self.scale]
            # Cyan: what the model has found so far, until the scan's areas come, or
            # what Find in this frame found (its window says when Outlines hides it)
            self.canvas.create_rectangle(*c, outline="black", width=4, tags=("rect", "scanbox"))
            self.canvas.create_rectangle(*c, outline="#30d0ff", width=2, tags=("rect", "scanbox"))
            # Icon: a small crossed circle at the centre of each dummy box,
            # so it reads "candidate face, not yet an area" at a glance
            cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
            r = min(c[2] - c[0], c[3] - c[1]) * 0.22
            if r >= 3:
                self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                        fill="#30d0ff", outline="black", width=1,
                                        tags=("rect", "scanbox"))
                self.canvas.create_line(cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7,
                                        fill="black", width=2, tags=("rect", "scanbox"))
                self.canvas.create_line(cx - r * 0.7, cy + r * 0.7, cx + r * 0.7, cy - r * 0.7,
                                        fill="black", width=2, tags=("rect", "scanbox"))

    def _draw_number(self, c: list[float], text: str, color: str):
        """An area's number at the top left of its outline, on a black tag."""
        label = self.canvas.create_text(c[0] + 5, c[1] + 3, anchor="nw", text=text, fill=color,
                                        font=("TkDefaultFont", 11, "bold"), tags="rect")
        box = self.canvas.bbox(label)
        tag = self.canvas.create_rectangle(box[0] - 3, box[1] - 1, box[2] + 3, box[3] + 1,
                                           fill="black", outline="", tags="rect")
        self.canvas.tag_lower(tag, label)

    # Zoom and pan ---------------------------------------------------------

    def zoom_to(self, scale: float | None, at: tuple[float, float] | None = None):
        """Show the frame at `scale` screen pixels per video pixel, or fitting
        the canvas (None), keeping the video point under canvas point `at`
        (default: the centre) where it is. The zoom goes from the fit or the
        actual size, whichever is smaller, up to MAX_ZOOM_PX."""
        if self.frame is None:
            return
        self._layout()  # the current view, even if not redrawn yet
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        ax, ay = at or (cw / 2, ch / 2)
        vx, vy = (ax - self.offx) / self.scale, (ay - self.offy) / self.scale
        fit = self._fit_scale()
        if scale is not None:
            scale = min(max(scale, min(fit, 1.0)), max(fit, MAX_ZOOM_PX))
            if math.isclose(scale, fit):
                scale = None  # back at the fit, which follows the window's size
        if self.zoom is None and scale is not None and scale > fit:
            self.status.set("Zoomed in: drag with the right or middle button to move around, "
                            "0 fits the frame again.")
        self.zoom = scale
        s = fit if scale is None else scale
        self.center = (vx + (cw / 2 - ax) / s, vy + (ch / 2 - ay) / s)
        self._layout()
        self.schedule_redraw()

    def zoom_by(self, factor: float, at: tuple[float, float] | None = None):
        if self.frame is not None:
            self._layout()
            self.zoom_to(self.scale * factor, at)

    def _wheel(self, e):
        """The wheel zooms in (up) or out (down) around the pointer."""
        if e.num in (4, 5):
            notches = 1 if e.num == 4 else -1
        else:  # 120 per notch; touchpads send fractions of it
            notches = e.delta / 120
        self.zoom_by(ZOOM_STEP ** notches, (e.x, e.y))

    def _pan_press(self, e):
        if self.frame is not None and not self.loading:
            self.pan = (e.x, e.y)
            self.canvas.config(cursor="fleur")

    def _pan_motion(self, e):
        """Drag the frame along with the pointer."""
        if self.pan is None:
            return
        self._layout()
        (px, py), (cx, cy) = self.pan, self.center
        self.center = (cx - (e.x - px) / self.scale, cy - (e.y - py) / self.scale)
        self.pan = (e.x, e.y)
        self._layout()
        self.schedule_redraw()

    def _pan_release(self, e):
        self.pan = None
        self._hover(e)

    # Areas ----------------------------------------------------------------

    def current(self, create: bool = False) -> Area | None:
        if self.cur is None and create and self.info:
            self.areas.append(Area(mode=self.mode.get(), strength=self._strength_or(20)))
            self.cur = len(self.areas) - 1
            self._refresh_areas()
        return self.areas[self.cur] if self.cur is not None else None

    def _strength_or(self, default: int | None) -> int | None:
        try:
            return max(1, int(self.strength.get()))
        except ValueError:
            return default

    def _refresh_areas(self):
        self.area_list.delete(0, "end")
        for i, a in enumerate(self.areas):
            self.area_list.insert("end", a.label(i))
        if self.cur is not None:
            self.area_list.selection_set(self.cur)
            self.area_list.see(self.cur)
        self._sync_widgets()

    def _now(self) -> float:
        """The time of the frame on screen: where a moving area is edited."""
        return self.shown_time if self.shown_time is not None else self.pos.get()

    def _sync_widgets(self):
        """Show the selected area in the widgets on the right."""
        a = self.current()
        self.syncing = True
        try:
            for k, v in zip("xywh", a.rect_at(self._now()) if a else (0, 0, 0, 0)):
                self.rect_vars[k].set(str(v))
            self.full.set(bool(a and a.full))
            if a:
                self.mode.set(a.mode)
                self.strength.set(str(a.strength))
        finally:
            self.syncing = False
        self._mode_changed()
        self._full_changed()
        self._refresh_ranges()

    def _full_changed(self):
        # A whole-frame area has no rectangle to type in
        state = "disabled" if self.full.get() else "normal"
        for box in self.rect_boxes:
            box.config(state=state)

    def _area_edited(self, field: str | None = None):
        """A widget of the selected area changed (`field`: the effect or the
        strength, if one of them): store it in the area."""
        if self.syncing or not self.info:
            return
        self._mode_changed()
        self._full_changed()
        a = self.current(create=True)
        if a is None:
            return
        try:
            rect = tuple(max(0, int(float(self.rect_vars[k].get()))) for k in "xywh")
        except ValueError:
            rect = None  # half-typed number: keep the last valid one
        # A moving area takes a key only when its box really changes
        if rect and rect != tuple(a.rect_at(self._now())):
            a.set_at(self._now(), *rect, near=0.5 / self.info.fps)
        # The effect or strength set goes to every selected area, even one the
        # panel already showed; what was not set (an area's own strength, when
        # only the effect is) stays, and a half-typed strength changes nothing
        new = {k: v for k, v in (("mode", self.mode.get()), ("strength", self._strength_or(None)))
               if v is not None}
        changed = {k: v for k, v in new.items() if k == field or getattr(a, k) != v}
        a.full = self.full.get()
        for i in sorted(set(self.area_list.curselection()) | {self.cur}):
            for k, v in (new if i == self.cur else changed).items():
                setattr(self.areas[i], k, v)
            self.area_list.delete(i)
            self.area_list.insert(i, self.areas[i].label(i))
            self.area_list.selection_set(i)
        if a.ranges:  # each range's entry says where it is
            self._refresh_ranges()
        self.schedule_redraw()

    def _area_selected(self, _):
        sel = self.area_list.curselection()
        if len(sel) == 1 and sel[0] != self.cur:
            self.select_area(sel[0])
        elif len(sel) > 1 and self.cur not in sel:
            # Several selected, to merge: the first is the one edited, and the
            # list keeps the selection (select_area would reset it)
            self.cancel_edit()
            self.cur = sel[0]
            self._sync_widgets()
            self.schedule_redraw()

    def select_all_areas(self):
        self.area_list.selection_set(0, "end")
        self._area_selected(None)
        self.schedule_redraw()  # every selected area gets a red outline

    def merge_selected(self):
        sel = list(self.area_list.curselection())
        if len(sel) < 2:
            self.status.set("Select two or more areas in the list to merge them "
                            "(Ctrl+click or Shift+click).")
        else:
            self._merge([sel], "merge of the selected areas")

    def _merge(self, groups: list[list[int]], what: str):
        """Merge each group of area indices into its first area."""
        self.cancel_edit()
        before = copy.deepcopy(self.areas)
        for g in groups:
            self.areas[g[0]] = merge_areas([self.areas[i] for i in g])
        gone = {i for g in groups for i in g[1:]}
        if self.cur is not None:
            self.cur = next((g[0] for g in groups if self.cur in g), self.cur)
            self.cur -= sum(1 for i in gone if i < self.cur)
        self.areas = [a for i, a in enumerate(self.areas) if i not in gone]
        self.undo = (what, before, copy.deepcopy(self.areas))
        self._refresh_areas()
        self.schedule_redraw()
        self.status.set(f"{len(before)} areas merged into {len(self.areas)}. "
                        "Ctrl+Z undoes the merge.")

    def undo_last(self):
        """Undo the last merge, if the areas are still as it left them:
        undoing it after other edits would throw those away."""
        if self.undo is None:
            self.status.set("Nothing to undo: Ctrl+Z undoes a merge or a deletion of areas.")
            return
        what, before, after = self.undo
        self.undo = None
        if self.areas != after:
            self.status.set(f"The {what} cannot be undone: the areas changed since.")
            return
        self.cancel_edit()
        self.areas = before
        self.cur = min(self.cur, len(before) - 1) if self.cur is not None else None
        self._refresh_areas()
        self.schedule_redraw()
        self.status.set(f"Undone: the {what}.")

    def select_area(self, i: int):
        self.cancel_edit()  # an edit belongs to the area it started in
        self.cur = i
        self._refresh_areas()
        self.schedule_redraw()

    def new_area(self):
        if not self.info:
            return
        a = self.current()
        if a and not a.full and (a.w <= 0 or a.h <= 0):
            # The selected area is still empty: draw that one rather than
            # piling up undrawn areas, which would then block the render
            self.status.set(f"Area {self.cur + 1} is not drawn yet: drag on the frame to draw it.")
            return
        self.areas.append(Area(mode=self.mode.get(), strength=self._strength_or(20)))
        self.select_area(len(self.areas) - 1)
        self.status.set(f"Drag on the frame to draw area {self.cur + 1}.")

    def duplicate_area(self):
        a = self.current()
        if not a:
            return
        b = copy.deepcopy(a)
        b.move(min(b.x + 20, max(0, self.info.width - b.w)) - b.x,
               min(b.y + 20, max(0, self.info.height - b.h)) - b.y)
        self.areas.insert(self.cur + 1, b)
        self.select_area(self.cur + 1)

    def delete_area(self):
        """Delete the selected areas: those picked in the list or with
        Shift+click on the frame, and the one being edited."""
        gone = set(self.area_list.curselection()) | ({self.cur} - {None})
        if gone:
            self._delete(gone, f"{len(gone)} areas" if len(gone) > 1 else f"area {min(gone) + 1}")

    def delete_all(self):
        n = len(self.areas)
        if n and messagebox.askyesno("Delete all areas", f"Delete all {n} areas?",
                                     parent=self.root):
            self._delete(set(range(n)), f"all {n} areas")

    def _delete(self, gone: set[int], what: str):
        """Delete the areas `gone`; Ctrl+Z brings them back."""
        self.cancel_edit()
        before = copy.deepcopy(self.areas)
        self.areas = [a for i, a in enumerate(self.areas) if i not in gone]
        self.cur = min(min(gone), len(self.areas) - 1) if self.areas else None
        self.undo = (f"deletion of {what}", before, copy.deepcopy(self.areas))
        self._refresh_areas()
        self.schedule_redraw()
        self.status.set(f"Deleted {what}. Ctrl+Z brings {'it' if len(gone) == 1 else 'them'} back.")

    def set_rect(self, x, y, w, h):
        for k, v in zip("xywh", (x, y, w, h)):
            self.rect_vars[k].set(str(int(v)))

    def _to_video(self, cx, cy) -> tuple[int, int]:
        vx = round((cx - self.offx) / self.scale)
        vy = round((cy - self.offy) / self.scale)
        return min(max(vx, 0), self.info.width), min(max(vy, 0), self.info.height)

    def _area_at(self, vx, vy) -> int | None:
        """The area under the point: the selected one first, then the top one.
        Whole-frame areas are left out: they would catch every click."""
        def inside(i):
            a = self.areas[i]
            x, y, w, h = a.rect_at(self._now())
            return (not a.full and w > 0 and h > 0 and not self._hidden(i)
                    and x <= vx <= x + w and y <= vy <= y + h)
        if self.cur is not None and inside(self.cur):
            return self.cur
        return next((i for i in reversed(range(len(self.areas))) if inside(i)), None)

    def _handle_at(self, cx, cy) -> str | None:
        """The resize handle of the selected area under a screen point: which
        edges it moves, "l"/"r" then "t"/"b" (e.g. "rb" = bottom-right
        corner), or None. Works anywhere along an edge, not only on the
        drawn squares."""
        a = self.current()
        if self.frame is None or self.loading or not a or a.full:
            return None
        x, y, w, h = a.rect_at(self._now())
        if w <= 0 or h <= 0:
            return None
        left, top = self.offx + x * self.scale, self.offy + y * self.scale
        right, bottom = left + w * self.scale, top + h * self.scale
        in_x = left - GRAB_PX <= cx <= right + GRAB_PX
        in_y = top - GRAB_PX <= cy <= bottom + GRAB_PX
        handle = ""
        # On a tiny area both edges are in reach: take the nearer one
        dl, dr = abs(cx - left), abs(cx - right)
        if in_y and min(dl, dr) <= GRAB_PX:
            handle += "l" if dl < dr else "r"
        dt, db = abs(cy - top), abs(cy - bottom)
        if in_x and min(dt, db) <= GRAB_PX:
            handle += "t" if dt < db else "b"
        return handle or None

    def _hover(self, e):
        """Show with the cursor what a drag from here would do."""
        if self.frame is None or self.loading:
            cursor = ""
        elif handle := self._handle_at(e.x, e.y):
            cursor = RESIZE_CURSORS[handle]
        elif self._area_at(*self._to_video(e.x, e.y)) is not None:
            cursor = "fleur"
        else:
            cursor = "crosshair"
        if self.canvas.cget("cursor") != cursor:
            self.canvas.config(cursor=cursor)

    def _toggle_press(self, e):
        """Shift or Ctrl+click on the frame: the area under the pointer joins
        the selection, or leaves it; nothing moves."""
        self.drag = None
        if self.frame is None or self.loading:
            return
        hit = self._area_at(*self._to_video(e.x, e.y))
        sel = set(self.area_list.curselection())
        if hit is None or sel == {hit}:
            return  # the last selected area stays selected
        if hit in sel:
            self.area_list.selection_clear(hit)
            if self.cur == hit:  # the panel shows another selected area
                self.cancel_edit()
                self.cur = min(sel - {hit})
                self._sync_widgets()
        else:
            self.area_list.selection_set(hit)
            if self.cur is None:
                self.cur = hit
                self._sync_widgets()
        self.schedule_redraw()

    def _press(self, e):
        if self.frame is None or self.loading:
            return
        # An edge of the selected area resizes it, even where it overlaps
        # another area
        handle = self._handle_at(e.x, e.y)
        if handle:
            x, y, w, h = self.areas[self.cur].rect_at(self._now())
            self.drag = ("resize", handle, (x, y, x + w, y + h))
            return
        vx, vy = self._to_video(e.x, e.y)
        hit = self._area_at(vx, vy)
        if hit is not None:
            if hit != self.cur:
                self.select_area(hit)
            x, y, _, _ = self.areas[hit].rect_at(self._now())
            self.drag = ("move", vx - x, vy - y)
        else:
            a = self.current(create=True)
            if a.full:  # it has no rectangle to redraw: start a new area
                self.new_area()
            self.drag = ("click", (vx, vy), (e.x, e.y))  # a "new" drag once it moves

    def _motion(self, e):
        if not self.drag or self.cur is None:
            return
        vx, vy = self._to_video(e.x, e.y)  # already clamped to the frame
        kind, a, b = self.drag
        if kind == "click":  # a click that slips a pixel or two is not a drag
            if max(abs(e.x - b[0]), abs(e.y - b[1])) < Timeline.DRAG_PX:
                return
            self.drag = kind, a, b = ("new", *a)
        if kind == "move":
            _, _, w, h = self.areas[self.cur].rect_at(self._now())
            x = min(max(vx - a, 0), self.info.width - w)
            y = min(max(vy - b, 0), self.info.height - h)
            self.set_rect(x, y, w, h)
        elif kind == "resize":
            # Move only the grabbed edges; an edge stops short of the
            # opposite one instead of flipping the area over
            x0, y0, x1, y1 = b
            if "l" in a:
                x0 = min(vx, x1 - MIN_AREA_PX)
            if "r" in a:
                x1 = max(vx, x0 + MIN_AREA_PX)
            if "t" in a:
                y0 = min(vy, y1 - MIN_AREA_PX)
            if "b" in a:
                y1 = max(vy, y0 + MIN_AREA_PX)
            self.set_rect(x0, y0, x1 - x0, y1 - y0)
        else:
            self.set_rect(min(a, vx), min(b, vy), abs(vx - a), abs(vy - b))

    # Time ranges ----------------------------------------------------------

    def mark(self, var: tk.StringVar):
        if self.info:
            var.set(fmt_time(self.pos.get()))

    def add_range(self):
        """Add the Start/End range to the selected area, or update the range
        being edited."""
        if not self.info:
            return
        try:
            s, e = parse_time(self.start_text.get()), parse_time(self.end_text.get())
        except ValueError as err:
            messagebox.showerror("Invalid time", str(err))
            return
        e = min(e, self.info.duration)
        if s >= e:
            messagebox.showerror("Invalid range", "The start must come before the end.")
            return
        a = self.current(create=True)
        if self.editing is not None:
            a.retime_range(self.editing, s, e)
        else:  # where the area is around then: the nearest range's place
            a.add_range(s, e, a.rect_at(s))
        self.editing = None
        self.start_text.set("")
        self.end_text.set("")
        self.status.set("")
        self._show_editing()
        self._refresh_areas()
        self.schedule_redraw()

    def remove_range(self):
        a = self.current()
        if not a:
            return
        for i in reversed(self.range_list.curselection()):
            a.remove_range(i)
        self.cancel_edit()
        self._refresh_areas()
        self.schedule_redraw()

    def edit_range(self, j: int | None = None):
        """Start editing range `j` of the selected area (default: the one
        selected in the list), also selecting it in the list."""
        a = self.current()
        if j is None:
            sel = self.range_list.curselection()
            j = sel[0] if sel else None
        if j is None or not a or not 0 <= j < len(a.ranges):
            return
        self.range_list.selection_clear(0, "end")
        self.range_list.selection_set(j)
        self.range_list.see(j)
        self.editing = j
        s, e = a.ranges[self.editing]
        self.start_text.set(fmt_time(s))
        self.end_text.set(fmt_time(e))
        self.status.set(f"Editing range {self.editing + 1}: change Start/End, then Update range "
                        f"(Enter), or Cancel (Esc).")
        self._show_editing()

    def cancel_edit(self):
        """Leave range editing, discarding the times being edited."""
        if self.editing is None:
            return
        self.editing = None
        self.start_text.set("")
        self.end_text.set("")
        self.status.set("")
        self._show_editing()

    def _show_editing(self):
        """Buttons and timeline for editing a range, or for adding one."""
        if self.editing is None:
            self.add_btn.config(text="Add range")
            self.cancel_edit_btn.pack_forget()
        else:
            self.add_btn.config(text="Update range")
            self.cancel_edit_btn.pack(side="left", padx=(4, 0), after=self.add_btn)
        self.timeline.redraw()

    def _refresh_ranges(self):
        """List the selected area's ranges, each with where it is, keeping
        the range selected and the scroll position."""
        sel, top = self.range_list.curselection(), self.range_list.yview()[0]
        self.range_list.delete(0, "end")
        a = self.current()
        for i, (s, e) in enumerate(a.ranges if a else []):
            where = ("whole frame" if a.full else "moving" if a.keys else
                     "{2}×{3} at {0},{1}".format(*a.place(i)))
            self.range_list.insert("end", f"{fmt_time(s)}  →  {fmt_time(e)},  {where}")
        for i in sel:
            if i < self.range_list.size():
                self.range_list.selection_set(i)
        self.range_list.yview_moveto(top)
        if hasattr(self, "timeline"):
            self.timeline.redraw()

    def pending_range(self) -> tuple[float, float] | None:
        """The range being edited as Start/End now say (typed or dragged on
        the timeline), or its saved value while they do not parse."""
        if self.editing is None:
            return None
        try:
            s, e = parse_time(self.start_text.get()), parse_time(self.end_text.get())
            if s < e:
                return s, min(e, self.info.duration)
        except ValueError:
            pass
        return self.current().ranges[self.editing]

    def set_pending_range(self, s: float, e: float):
        self.start_text.set(fmt_time(s))
        self.end_text.set(fmt_time(e))

    def _range_selected(self, _):
        sel = self.range_list.curselection()
        a = self.current()
        if sel and a:
            self.seek(a.ranges[sel[0]][0])

    # Render ---------------------------------------------------------------

    def show_ffmpeg(self):
        """Open the ffmpeg window, or bring it forward up to date."""
        win = getattr(self, "ffmpeg_window", None)
        if win is not None and win.winfo_exists():
            win.refresh()
            win.lift()
        else:
            self.ffmpeg_window = FfmpegWindow(self)

    def check_renderable(self):
        """Raise ValueError, with a message for the user, if the current
        areas and settings cannot be rendered."""
        if not self.info:
            raise ValueError("Open a video first.")
        check_areas(self.areas, self.info)
        try:
            int(self.crf.get())
        except ValueError:
            raise ValueError("The quality (CRF) must be a whole number.") from None

    def default_output(self, suffix: str | None = None) -> Path:
        return default_output(self.video, suffix)

    def render_command(self, out: Path) -> tuple[list[str], list[str]]:
        """The ffmpeg command Render runs to write `out`, and the notes on
        what gets converted or left out. Raises ValueError like
        check_renderable. The ffmpeg window shows exactly this."""
        self.check_renderable()
        return render_command(self.video, self.info, self.areas, out, int(self.crf.get()),
                              self.gpu.get())

    def render(self) -> "ExportWindow | None":
        """File > Export…: the Export window, if the video can be exported
        now; otherwise None, after saying why."""
        if self._refuse_while_working():
            return None
        try:
            self.check_renderable()
        except ValueError as e:
            messagebox.showerror("Cannot export", str(e))
            return None
        if problem := ffmpeg_unsupported():
            messagebox.showerror("Cannot export", problem)
            return None
        return ExportWindow(self)

    def start_render(self, out: Path) -> bool:
        """Write the covered video to `out` in the background, as the Export
        window was left; False, after saying why, if it cannot."""
        if self._refuse_while_working():
            return False
        if out.resolve() == self.video.resolve():
            messagebox.showerror("Cannot export", "Choose a file other than the input video.")
            return False
        try:
            cmd, _ = self.render_command(out)
        except ValueError as e:
            messagebox.showerror("Cannot export", str(e))
            return False
        if out.exists() and not messagebox.askyesno(
                "Export", f"{out.name} already exists in {out.parent}. Replace it?"):
            return False
        self.cancelled = False
        self.progress["value"] = 0
        self.status.set("Exporting…")
        self._set_busy(True)
        self.render_out = out
        threading.Thread(target=self._run_ffmpeg, args=(cmd, out, self.info.duration),
                         daemon=True).start()
        return True

    def _run_ffmpeg(self, cmd, out, duration):
        try:
            rc, msg = run_ffmpeg(cmd, duration,
                                 lambda pct: self.events.put(("progress", pct)),
                                 lambda proc: setattr(self, "proc", proc))
        except Exception as e:  # ffmpeg never started: the window must not wait for it
            rc, msg = -1, f"Cannot start ffmpeg: {e}"
        self.events.put(("done", rc, msg, out))

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            self.cancelled = True
            self.proc.terminate()
        if self.scan_cancel:
            self.scan_cancel.set()
            self.status.set("Cancelling…")

    def _set_busy(self, busy: bool):
        self.working = busy
        self.render_btn.config(state="disabled" if busy else "normal")
        self.cancel_btn.config(state="normal" if busy else "disabled")
        # Progress and Cancel sit in the status bar only while rendering
        if busy:
            self.job_text, self.job_t0 = self.status.get(), time.monotonic()
            self.cancelled = False  # a job cancelled earlier is over
            self.progress.pack(side="left", padx=(8, 4), before=self.file_label)
            self.cancel_btn.pack(side="left", padx=(0, 12), before=self.file_label)
        else:
            self.progress.pack_forget()
            self.cancel_btn.pack_forget()

    def _show_progress(self, pct: float):
        """The bar, and after the job's text the time left, as the time spent
        so far predicts it, once there is enough to go on."""
        self.progress["value"] = pct
        if self.cancelled or (self.scan_cancel and self.scan_cancel.is_set()):
            return  # the status bar says "Cancelling…"
        spent = time.monotonic() - self.job_t0
        if 0 < pct < 100 and spent >= 2:
            self.status.set(f"{self.job_text} {pct:.0f}%, about "
                            f"{fmt_left(spent * (100 - pct) / pct)} left")

    # Events from worker threads (Tk may only be touched from this thread) --

    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "frame":
                    self._frame_arrived(*ev[1:])
                elif ev[0] == "progress":
                    self._show_progress(ev[1])
                elif ev[0] == "done":
                    self._finished(*ev[1:])
                elif ev[0] == "ai_boxes":
                    self.scan_boxes += [(ev[1], box) for box in ev[2]]
                    if ev[2] and self._scan_near(ev[1], self._now()):
                        self.schedule_redraw()
                elif ev[0] == "ai_done":
                    self._scan_finished(*ev[1:])
                elif ev[0] == "call":  # a thread's result, handled on Tk's thread
                    ev[1]()
        except queue.Empty:
            pass
        finally:  # an error in one event (Tk reports it) never stops the ones after it
            self.poll_after = self.root.after(POLL_MS, self._poll)

    def _frame_arrived(self, gen: int, result):
        # Only the latest request is shown, except while scrubbing, where
        # any frame newer than the one on screen beats waiting
        if gen <= self.shown_gen or (gen != self.gen and not self.scrubbing):
            return
        self.shown_gen = gen
        self.loading = False
        self.shown_time = None
        if isinstance(result, Exception):
            self.status.set(f"Frame error: {result}")
        elif result is not None:
            self.frame, self.shown_time = result
        self.render_canvas()
        if not self.scrubbing:
            self._snap()
        if self.playing and self.play_after is None:
            if self.shown_time is None:  # a frame that failed: stop rather than spin
                self.pause()
            else:
                due = self.shown_time + 1 / self.info.fps - self._play_clock()
                self.play_after = self.root.after(max(1, round(due * 1000)), self._play_next)

    # Playback -------------------------------------------------------------

    def _space(self, event):
        # A focused button or check box acts on Space itself; fields take it as text
        if not isinstance(event.widget, (tk.Button, ttk.Button, ttk.Checkbutton,
                                         ttk.Radiobutton, ttk.Combobox, tk.Listbox)):
            self._key(event, self.toggle_play)

    def toggle_play(self):
        if self.playing:
            self.pause()
        elif self.info:
            if self.pos.get() >= self.info.duration - 1 / self.info.fps:
                self.seek(0)  # from the end: start over
            self.playing = True
            self.play_from = (time.monotonic(), self.pos.get())
            self.play_btn.configure(icon="pause-fill")
            self._play_next()

    def pause(self):
        if not self.playing:
            return
        self.playing = False
        if self.play_after:
            self.root.after_cancel(self.play_after)
            self.play_after = None
        self.play_btn.configure(icon="play-fill")

    def _play_clock(self) -> float:
        """The video time playback has reached, in real time."""
        start, at = self.play_from
        return at + time.monotonic() - start

    def _play_next(self):
        """Ask for the frame at the time reached: the reader decodes forward
        to it, so frames the PC cannot show in time are skipped."""
        self.play_after = None
        if not self.playing:
            return
        t = self._play_clock()
        if t >= self.info.duration:
            t = self.info.duration
            self.pause()  # this one is the last frame
        self.pos.set(t)
        self._show_time()
        self.request_frame()

    def _finished(self, rc, msg, out: Path):
        self._set_busy(False)
        self.proc = None
        if self.cancelled:
            with contextlib.suppress(OSError):  # a player may hold it open
                out.unlink(missing_ok=True)
            self.progress["value"] = 0
            self.status.set("Cancelled.")
        elif rc == 0:
            self.progress["value"] = 100
            self.status.set(f"Saved {out}")
            messagebox.showinfo("Done", f"Saved:\n{out}")
        else:
            self.status.set("ffmpeg failed.")
            messagebox.showerror("ffmpeg failed", msg[-3000:] or f"Exit code {rc}")

    # AI prefill -------------------------------------------------------------

    def _refuse_while_working(self) -> bool:
        """True, with a note in the status bar, while a render or an AI scan
        runs: one job at a time, on the video it started on."""
        busy = self.working or bool(self.proc and self.proc.poll() is None)
        if busy:
            self.status.set("Wait for the render or the AI scan to end, or cancel it.")
        return busy

    def find_areas(self):
        if not self.info:
            messagebox.showerror("LLM search", "Open a video first.")
        elif not self._refuse_while_working():
            AiWindow(self)

    def face_detection(self, what: str = "faces"):
        """AI > Face detection, or Text, Object or Plate detection (FaceWindow)."""
        if not self.info:
            messagebox.showerror(DETECTION_TITLES[what], "Open a video first.")
        elif not self._refuse_while_working():
            FaceWindow(self, what)

    def start_scan(self, prompt: str, s: dict, step: float | None, mode: str):
        """Ask the model about the frame shown (step None) or one frame every
        `step` s; each answer's boxes show as they come, and the areas are
        added when every answer is in."""
        if step is None:
            times = [self.shown_time if self.shown_time is not None else self.pos.get()]
        else:
            times = scan_times(self.info.duration, step)
        self._start_job(f"Asking {s['model']} about {len(times)} frame"
                        f"{'s' * (len(times) != 1)}…", step, mode,
                        lambda cancel, progress, found: scan_video(
                            self.video, self.info, prompt, s, times, step, cancel, progress, found))

    def areas_numbered(self, numbers: tuple[int, ...]) -> tuple[Area, ...]:
        """Copies of the areas with these numbers (from 1, as in the list):
        a search reads them in its thread while the list may change."""
        return tuple(copy.deepcopy(a) for i, a in enumerate(self.areas, 1) if i in numbers)

    def start_faces(self, name: str, mode: str, scale: float = FACE_SCALE,
                    score: float | None = None, gpu: bool = False, what: str = "faces",
                    kinds: tuple[str, ...] = ("person",),
                    excl: tuple[int, ...] = (), ref_dir: str = ""):
        """Look for faces of at least `score` with face model `name` at every
        frame, or for text with TEXT_MODEL, for objects of `kinds` with
        OBJECT_MODEL, for plates with PLATE_MODEL, each box made `scale` times
        as large, on the graphics card if `gpu`, as start_scan.
        Faces in the areas numbered `excl`, where each is at that time, and
        those of the people in the photos of `ref_dir`, are left uncovered."""
        step, excluded = face_step(self.info.fps), self.areas_numbered(excl)
        self._start_job(f"Looking for {what} with {name}{' on the graphics card' * gpu}…",
                        step, mode, lambda cancel, progress, found: find_faces(
                            self.video, self.info, name, cancel, progress, found, scale,
                            score, gpu, lambda note: self.scan_notes.append(note), kinds,
                            excluded, ref_dir))

    def _start_job(self, text: str, step: float | None, mode: str, job):
        """Run `job(cancel, progress, found)` in a thread: an AI scan, whose
        areas, of effect `mode`, are added when it ends."""
        if self._refuse_while_working():
            return
        self.scan_cancel, self.scan_mode = threading.Event(), mode
        self.scan_boxes, self.scan_step = [], step
        self.scan_notes = []  # what the job says on the way, shown at its end
        self.progress["value"] = 0
        self.status.set(text)
        self._set_busy(True)
        threading.Thread(target=self._scan, args=(job, self.scan_cancel), daemon=True).start()

    def _scan(self, job, cancel: threading.Event):
        try:
            result = job(cancel, lambda pct: self.events.put(("progress", pct)),
                         lambda t, boxes: self.events.put(("ai_boxes", t, boxes)))
        except Exception as e:  # shown to the user; the app goes on
            result = e
        self.events.put(("ai_done", result, cancel.is_set()))

    def _scan_finished(self, result, cancelled: bool):
        self._set_busy(False)
        self.scan_cancel = None
        self.scan_boxes = []  # the areas take their place
        self.schedule_redraw()
        self.progress["value"] = 0
        if cancelled:
            self.status.set("Cancelled.")
        elif isinstance(result, Exception):
            self.status.set("The AI scan failed.")
            messagebox.showerror("AI scan failed", str(result))
        elif not result:
            self.status.set("The AI found nothing to cover.")
        else:
            first = len(self.areas)
            for (x, y, w, h), rng, keys in result:
                self.areas.append(Area(x, y, w, h, self.scan_mode, ranges=[rng] if rng else [],
                                       keys=keys))
            if self.cur is None:
                self.select_area(first)
            else:  # an area is being edited: it stays selected
                self._refresh_areas()
            n = len(result)
            self.status.set(f"The AI found {n} area{'s' * (n != 1)}: check them, "
                            "then adjust or delete any.")
        if self.scan_notes and not cancelled and not isinstance(result, Exception):
            self.status.set(f"{self.status.get()} {' '.join(self.scan_notes)}")

    def close(self):
        render = self.proc if self.proc and self.proc.poll() is None else None
        running = "A render" if render else "An AI scan" if self.scan_cancel else None
        if running and not messagebox.askyesno("Quit", f"{running} is running. Stop it and quit?"):
            return
        if not self._confirm_discard():
            return
        if running:
            self.cancel()
        if render and self.render_out:  # no half-written video left with the final name
            with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                render.wait(10)
                self.render_out.unlink(missing_ok=True)
        self.pause()
        for after_id in (self.poll_after, self.loading_after, self.repeat_after):
            if after_id:
                self.root.after_cancel(after_id)
        self.root.destroy()


# Command line ------------------------------------------------------------------

# Names on the command line for the prompts and providers of the AI dialog
LOOK_FOR = {"faces": "Faces", "personal-data": "Personal data (text)",
            "number-plates": "Number plates", "screens": "Screens and documents"}
FACES = {"yunet-n": "YuNet-n", "yunet": "YuNet", "yolo": "YOLOv9t-face"}  # and the face models
CLI_PROVIDERS = {"ollama": "Ollama (local)", "lmstudio": "LM Studio (local)",
                 "gemini": "Google Gemini", "openai": "OpenAI", "anthropic": "Anthropic Claude",
                 "openrouter": "OpenRouter", "mistral": "Mistral", "groq": "Groq",
                 "other": "Other (OpenAI-compatible)"}


def _say(msg: str):
    print(msg, file=sys.stderr, flush=True)


def _progress(what: str):
    """A progress callback that prints each tenth once, with the time left."""
    t0, shown = time.monotonic(), [-1]

    def report(pct: float):
        if int(pct // 10) > shown[0]:
            shown[0] = int(pct // 10)
            spent = time.monotonic() - t0
            left = f", about {fmt_left(spent * (100 - pct) / pct)} left" if 0 < pct < 100 else ""
            _say(f"{what}: {pct:.0f}%{left}")
    return report


def _cli_settings(parser: argparse.ArgumentParser, a: argparse.Namespace) -> dict:
    """The saved LLM settings, changed by the options. Another provider than
    the saved one brings the URL, model and key last used with it, or its
    own defaults: never the saved provider's."""
    s = load_ai_settings()
    name = CLI_PROVIDERS.get(a.provider)
    if name and name != s["provider"]:
        s.update(provider=name, key=s["keys"].get(name, ""), **ai_server(s["servers"], name))
    if a.url and a.url.rstrip("/") != s["url"].rstrip("/") and s["key"] and not a.key:
        s["key"] = ""
        _say("The saved API key goes only to the URL it was saved with: "
             "add --key to send one to this URL.")
    for k in ("url", "model", "key"):
        if getattr(a, k):
            s[k] = getattr(a, k)
    for k in ("url", "model"):
        if not s[k]:
            parser.error(f"--provider {a.provider} needs --{k}")
    return s


def _cli_find(parser, a, video: Path, info: VideoInfo, s: dict) -> list[Area]:
    """Ask the model what to cover in `video`; the areas, maybe none."""
    prompt = a.prompt or (AI_PRESETS[LOOK_FOR[a.look_for]] if a.look_for else ai_prompt(s))
    if a.at is not None:
        try:
            at = parse_time(a.at)
        except ValueError as e:
            parser.error(f"--at: {e}")
        if at > info.duration:
            parser.error(f"--at {a.at} is past the end of the video ({fmt_time(info.duration)})")
        times, step = [at], None
    else:
        step = a.every or float(s["step"])
        times = scan_times(info.duration, step)
    where = ("on this PC" if ai_is_local(s["url"])
             else f"the frames go to {urllib.parse.urlsplit(s['url']).hostname}")
    _say(f"Asking {s['model']} about {len(times)} frame{'s' * (len(times) != 1)} ({where})")
    found = scan_video(video, info, prompt, s, times, step, threading.Event(), _progress("Frames"))
    return [Area(*rect, a.effect or s["effect"], ranges=[rng] if rng else [], keys=keys)
            for rect, rng, keys in found]


def _object_kinds(text: str) -> tuple[str, ...]:
    """--objects' value: names of OBJECT_CLASSES (cell_phone or "cell phone")
    or groups of OBJECT_KINDS, joined by commas; the kinds of object they
    stand for, in OBJECT_CLASSES' order."""
    given = {k.strip().lower().replace("_", " ") for k in text.split(",")}
    if bad := sorted(given - set(OBJECT_CLASSES) - set(OBJECT_KINDS)):
        raise argparse.ArgumentTypeError(
            f"no such kind of object: {', '.join(bad)}. Give COCO's names joined by commas, "
            f"with _ for a space ({', '.join(c.replace(' ', '_') for c in OBJECT_CLASSES)}), "
            f"or the groups {', '.join(OBJECT_KINDS)}")
    return object_classes(given)


def _cli_faces(a, video: Path, info: VideoInfo, what: str) -> list[Area]:
    """What to cover in `video`: with `what` "faces", the faces, found as AI >
    Face detection was left; with "text", "objects" or "plates", the pieces
    of text, the objects or the number plates, as AI > Text, Object or Plate
    detection was left; changed by the options. The areas, maybe none."""
    kinds = ()
    gpu = a.gpu and what != "plates"  # plates on the CPU; render's --gpu still encodes
    if what == "text":
        effect, scale, score = text_choices()
        name = TEXT_MODEL
    elif what == "plates":
        effect, scale, score = plate_choices()
        name = PLATE_MODEL
    elif what == "objects":
        kinds, effect, scale, score = object_choices()
        kinds = a.objects if isinstance(a.objects, tuple) else kinds
        name = OBJECT_MODEL
    else:
        name, effect, scale, scores = face_choices()
        if isinstance(a.faces, str):
            name = FACES[a.faces]
        score = scores[name]
    where = (f"on the graphics card ({GPU_NAMES.get(rt, rt)})"
             if gpu and (rt := gpu_runtime()) else "on this PC")
    _say(f"Looking for {', '.join(kinds) or what} with {name} at every frame, {where}")
    found = find_faces(video, info, name, threading.Event(), _progress("Frames"),
                       scale=a.box_size or scale, score=a.least_score or score,
                       gpu=gpu, say=_say, kinds=kinds)
    return [Area(*rect, a.effect or effect, ranges=[rng], keys=keys) for rect, rng, keys in found]


def cli(argv: list[str]) -> int:
    """blurbox find and blurbox render; returns the exit code."""
    parser = argparse.ArgumentParser(
        prog="blurbox", description="Cover faces, number plates and personal data in a video. "
        "Without a command, blurbox opens its window.",
        epilog="Exit codes: 0 done, 1 error, 2 bad arguments, 3 nothing found to cover.")
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("find", help="ask an AI model what to cover, or find the faces, "
                          "the text, the objects or the number plates; write a project",
                          description="Ask an AI model what to cover in VIDEO, or find its "
                          "faces (--faces), text (--text), objects (--objects) or number "
                          "plates (--plates) on this PC, and write a project, which blurbox "
                          "render or the blurbox window can open.")
    find.add_argument("input", type=Path, metavar="VIDEO")
    find.add_argument("-o", "--output", type=Path, metavar="PROJECT",
                      help="the project file to write (default: <video>.blurbox)")
    find.add_argument("--gpu", action="store_true",
                      help="with --faces, --text or --objects, find them on the graphics card "
                           "(needs blurbox[gpu]; else on the CPU); --plates runs on the CPU "
                           "only")
    render = sub.add_parser("render", help="render a project, or find and render a video",
                            description="Render a project; or, given a video and --look-for, "
                            "--prompt, --faces, --text, --objects or --plates, find what to "
                            "cover and render it in one go.")
    render.add_argument("input", type=Path, metavar="PROJECT_OR_VIDEO")
    render.add_argument("-o", "--output", type=Path, metavar="VIDEO",
                        help="the video to write (default: <video>_covered.<ext>)")
    render.add_argument("--quality", type=int, metavar="CRF",
                        help="video quality, lower is better (default: the project's, or 18)")
    render.add_argument("--gpu", action="store_true",
                        help="encode on the graphics card (NVIDIA or Intel) if one can: "
                             "many times faster, bigger files; with --faces, --text or "
                             "--objects, find them on it too (needs blurbox[gpu]); --plates "
                             "are found on the CPU")
    for p in (find, render):
        what = p.add_mutually_exclusive_group()
        what.add_argument("--look-for", choices=LOOK_FOR,
                          help="what to cover (default: as in AI > LLM settings, at first faces)")
        what.add_argument("--prompt", help="what to cover, in your own words")
        # const True: argparse checks a string const against the choices
        what.add_argument("--faces", nargs="?", const=True, choices=FACES,
                          help="cover the faces a face detector finds on this PC, at every "
                               "frame, with no AI model: yunet-n, yunet or yolo (default: as "
                               "in AI > Face detection, at first yunet-n)")
        what.add_argument("--text", action="store_true",
                          help="cover the writing a text detector (PP-OCRv3) finds on this PC, "
                               "at every frame, with no AI model: documents, screens, signs")
        what.add_argument("--objects", nargs="?", const=True, type=_object_kinds,
                          metavar="KINDS",
                          help="cover the objects an object detector (YOLOX) finds on this PC, "
                               "at every frame, with no AI model: any of COCO's 80 kinds of "
                               "object joined by commas, as person,car,cell_phone, or the "
                               "groups people, vehicles, screens (default: as in AI > Object "
                               "detection, at first person)")
        what.add_argument("--plates", action="store_true",
                          help="cover the number plates a plate detector (tinylens) finds on "
                               "this PC, at every frame, with no AI model; on the CPU")
        p.add_argument("--box-size", type=float, metavar="X",
                       help="with --faces, --text, --objects or --plates, each area is X times "
                            "as large as what it covers, from 1 to 3 (default: as in AI > Face, "
                            "Text, Object or Plate detection, at first 1.2)")
        p.add_argument("--least-score", type=float, metavar="S",
                       help="with --faces, --text, --objects or --plates, keep what the model "
                            "scores at least S, between 0 and 1 (default: as in AI > Face, "
                            "Text, Object or Plate detection, at first 0.65 for yunet-n, 0.6 "
                            "for yunet, 0.5 for yolo, 0.6 for text, 0.35 for objects, 0.4 for "
                            "plates)")
        when = p.add_mutually_exclusive_group()
        when.add_argument("--every", type=float, metavar="S",
                          help="ask about one frame every S seconds "
                               "(default: as in AI > LLM settings, at first 0.5)")
        when.add_argument("--at", metavar="TIME",
                          help="ask about the frame at TIME only (s or m:ss); its areas stay on")
        p.add_argument("--effect", choices=list(MODES),
                       help="how the areas found are covered "
                            "(default: as in AI > LLM settings, or in AI > Face detection with "
                            "--faces, Text detection with --text, Object detection with "
                            "--objects, Plate detection with --plates; at first blur)")
        p.add_argument("--provider", choices=CLI_PROVIDERS,
                       help="where the model runs (default: as in AI > LLM settings)")
        p.add_argument("--url", help="the API URL, for --provider other")
        p.add_argument("--model", help="the model's name")
        p.add_argument("--key", help="the API key (default: the one saved for the provider)")
        p.add_argument("--force", action="store_true", help="replace the output if it exists")
    a = parser.parse_args(argv)
    if a.every is not None and not 0 < a.every < math.inf:
        parser.error("--every must be a number of seconds above 0")
    # A detector on this PC, at every frame: of faces, text, objects or plates
    what = ("text" if a.text else "plates" if a.plates else "objects" if a.objects is not None
            else "faces" if a.faces is not None else None)
    here = what is not None
    if not here and (a.box_size is not None or a.least_score is not None):
        parser.error("--box-size and --least-score go with --faces, --text, --objects or "
                     "--plates")
    if a.command == "find" and a.gpu and what in (None, "plates"):
        parser.error("--gpu goes with --faces, --text or --objects: " + (
            "plate detection runs on the CPU only" if what else
            "the AI models run where --provider says"))
    if a.box_size is not None and not 1 <= a.box_size <= 3:
        parser.error("--box-size must be a number from 1 to 3")
    if a.least_score is not None and not 0 < a.least_score < 1:
        parser.error("--least-score must be a number between 0 and 1")
    if here and (ai := [o for o in ("every", "at", "provider", "url", "model", "key")
                        if getattr(a, o) is not None]):
        parser.error(f"--{what} looks at every frame, on this PC: "
                     "leave out " + ", ".join(f"--{o}" for o in ai))
    if a.command == "render" and a.quality is not None and not 0 <= a.quality <= 63:
        parser.error("--quality must be between 0 and 63")
    if a.output and not a.output.parent.is_dir():
        parser.error(f"-o: there is no folder {a.output.parent}")
    if a.command == "render" and a.output and a.output.suffix.lower() not in OUTPUT_SUFFIXES:
        parser.error(f"-o: the video must end in {', '.join(OUTPUT_SUFFIXES)}")
    if not FFMPEG or not FFPROBE:
        _say("blurbox: ffmpeg and ffprobe must be on PATH.")
        return 1
    if a.command == "render" and (problem := ffmpeg_unsupported()):
        _say(f"blurbox: {problem}")
        return 1

    project = a.command == "render" and a.input.suffix.lower() in PROJECT_SUFFIXES
    asks = not project
    if project and (given := [o for o in ("look_for", "prompt", "faces", "text", "objects",
                                           "plates", "effect", "box_size", "least_score", "every",
                                           "at", "provider", "url", "model", "key")
                              if getattr(a, o) not in (None, False)]):
        parser.error("a project already has its areas: leave out "
                     + ", ".join("--" + o.replace("_", "-") for o in given))
    if a.command == "render" and not project and not (a.look_for or a.prompt or here):
        parser.error("a video to render needs --look-for, --prompt, --faces, --text, "
                     "--objects or --plates; or give a project")
    s = _cli_settings(parser, a) if asks and not here else None
    areas = None
    try:
        if project:
            data, areas, candidates = read_project(a.input)
            video = next((c for c in candidates if c.is_file()), None)
            if video is None:
                _say(f"Cannot find the project's video: {candidates[-1] if candidates else '?'}")
                return 1
            crf = a.quality if a.quality is not None else int(data.get("crf", 18))
        else:
            video = a.input
            crf = a.quality if a.command == "render" and a.quality is not None else 18
        out = a.output or (video.parent / f"{video.stem}.blurbox" if a.command == "find"
                           else default_output(video))
        if out.resolve() == video.resolve():
            _say("The output would replace the video: choose another file.")
            return 1
        if out.exists() and not a.force:
            _say(f"{out} exists: add --force to replace it.")
            return 1
        # Written under a temporary name first, so a failed render or Ctrl+C
        # leaves no half-written video and keeps an earlier file in place
        part = out.with_name(f"{out.stem}.part{out.suffix}")
        if a.command == "render" and part.resolve() == video.resolve():
            _say(f"The temporary file {part} would replace the video: choose another output.")
            return 1
        if a.command == "render" and part.exists() and not a.force:
            _say(f"{part} exists: add --force to replace it.")
            return 1
        info = probe(video)
        if asks and here:
            areas = _cli_faces(a, video, info, what)
            one, many = {"faces": ("face", "faces"), "text": ("piece of text", "pieces of text"),
                         "objects": ("object", "objects"), "plates": ("plate", "plates")}[what]
            if not areas:
                _say(f"No {'text' if what == 'text' else one} found: no file written.")
                return 3
            n = len(areas)
            _say(f"Found {n} {one if n == 1 else many}, each an area that moves with it.")
        elif asks:
            areas = _cli_find(parser, a, video, info, s)
            if not areas:
                _say("The AI found nothing to cover: no file written.")
                return 3
            _say(f"The AI found {len(areas)} area{'s' * (len(areas) != 1)}.")
        if a.command == "find":
            out.write_text(json.dumps(project_data(video, out, areas, crf), indent=2) + "\n",
                           encoding="utf-8", newline="\n")
            _say(f"Project written: {out}")
            return 0
        cmd, notes = render_command(video, info, areas, part, crf, a.gpu)
        for n in notes:
            _say(f"Note: {n}")
        _say(f"Rendering {out}")
        try:
            rc, msg = run_ffmpeg(cmd, info.duration, _progress("Rendering"))
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if rc != 0:
            part.unlink(missing_ok=True)
            _say(f"ffmpeg failed (exit code {rc}):\n{msg[-3000:]}")
            return 1
        os.replace(part, out)
        _say(f"Written: {out}")
        return 0
    except KeyboardInterrupt:
        _say("Stopped.")
        return 130
    except (OSError, ValueError, RuntimeError, av.FFmpegError) as e:
        _say(f"blurbox: {e}")
        return 1


def main():
    if sys.argv[1:2] and sys.argv[1] in ("find", "render", "-h", "--help"):
        sys.exit(cli(sys.argv[1:]))
    if sys.platform == "win32":
        try:  # sharp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    # The class Linux desktops match to the menu entry (tools/linux/blurbox.desktop)
    root = tk.Tk(className="blurbox")
    if not FFMPEG or not FFPROBE:
        root.withdraw()
        messagebox.showerror("ffmpeg not found", "ffmpeg and ffprobe must be on PATH.")
        sys.exit(1)
    App(root, sys.argv[1] if len(sys.argv) > 1 else None)
    root.mainloop()


if __name__ == "__main__":
    main()
