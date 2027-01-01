"""Shared fixtures: small test videos built once per session with ffmpeg,
and helpers to render them and inspect the results."""

import json
import shutil
import subprocess
from pathlib import Path

import av
import pytest

import blurbox as bb

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FPS = 30


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture(scope="session")
def face_models(tmp_path_factory) -> Path:
    """A settings folder with the face models, the text, object and plate
    ones, downloaded once a session (103 MB); the tests that need them are
    skipped without a network."""
    folder = tmp_path_factory.mktemp("models_cfg")
    with pytest.MonkeyPatch.context() as m:
        m.setenv("APPDATA", str(folder))
        m.setenv("XDG_CONFIG_HOME", str(folder))
        try:
            for name in [*bb.FACE_MODELS, bb.SFACE_MODEL, bb.TEXT_MODEL, bb.OBJECT_MODEL,
                         bb.PLATE_MODEL]:
                bb.face_model(name)
        except OSError as e:
            pytest.skip(f"cannot download the face models: {e}")
    return folder


def moving_frames(n: int = 25, fps: float = 10.0):
    """Gray frames of a textured square going along a curve over a still
    textured background, at `fps`, with the square's true box at each."""
    import math

    import numpy as np
    rng = np.random.default_rng(7)
    bg = rng.integers(0, 256, (240, 320), dtype=np.uint8)
    obj = rng.integers(0, 256, (30, 30), dtype=np.uint8)
    frames, truth = [], []
    for k in range(n):
        f = k / (n - 1)
        x, y = round(40 + 200 * f), round(40 + 120 * math.sin(math.pi * f))
        img = bg.copy()
        img[y:y + 30, x:x + 30] = obj
        frames.append((k / fps, img))
        truth.append((k / fps, x, y, 30, 30))
    return frames, truth


def moving_video(path: Path) -> list[tuple]:
    """The frames of moving_frames() as a lossless 10 fps video at `path`;
    the square's true box at each."""
    frames, truth = moving_frames()
    with av.open(str(path), "w") as c:
        s = c.add_stream("libx264", rate=10)
        cc = s.codec_context
        cc.width, cc.height, cc.pix_fmt, cc.options = 320, 240, "yuv444p", {"qp": "0"}
        for _, img in frames:
            for p in s.encode(av.VideoFrame.from_ndarray(img, format="gray").reformat(
                    format="yuv444p")):
                c.mux(p)
        for p in s.encode():
            c.mux(p)
    return truth


def ffprobe_json(path: Path) -> dict:
    res = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_chapters",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def render(src: Path, out: Path, areas: list, crf: int = 18) -> list[str]:
    """Render `src` to `out` exactly as the GUI does; return the notes."""
    info = bb.probe(src)
    items = [(a, a.clipped(info.width, info.height)) for a in areas]
    args, notes = bb.plan_streams(info, out, crf)
    cmd = bb.build_render_cmd(src, out, bb.build_filter(items, info), args)
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return notes


def sequential_frames(path: Path) -> list[tuple[float, "av.VideoFrame"]]:
    """Every frame with its time from the first frame, by plain decoding from
    the start: the reference that involves no seeking at all."""
    with av.open(str(path)) as c:
        s = c.streams.video[0]
        t0 = (s.start_time or 0) * float(s.time_base)
        return [(f.time - t0, f.to_image()) for f in c.decode(s)]


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> dict[str, Path]:
    if not HAVE_FFMPEG:
        pytest.skip("ffmpeg/ffprobe not on PATH")
    d = tmp_path_factory.mktemp("media")
    m = {}
    # testsrc2 draws a frame counter, so every frame differs from its
    # neighbours; a keyframe every second gives the reader real seeks to do
    m["mp4"] = d / "basic.mp4"
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={FPS}:duration=3",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
           "-c:v", "libx264", "-g", FPS, "-c:a", "aac", "-shortest", m["mp4"])
    m["rot"] = d / "rot.mp4"
    ffmpeg("-display_rotation", 90, "-i", m["mp4"], "-c", "copy", m["rot"])
    # MPEG-TS: timestamps do not start at 0 and seeking is imprecise
    m["ts"] = d / "basic.ts"
    ffmpeg("-i", m["mp4"], "-c", "copy", m["ts"])

    srt = d / "subs.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:01,500\nHello\n", encoding="utf-8")
    chapters = d / "chapters.txt"
    chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=A\n"
                        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=B\n",
                        encoding="utf-8")
    m["mkv"] = d / "multi.mkv"
    ffmpeg("-i", m["mp4"], "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
           "-i", srt, "-f", "ffmetadata", "-i", chapters,
           "-map", "0:v", "-map", "0:a", "-map", "1:a", "-map", "2:s", "-map_chapters", 3,
           "-c:v", "copy", "-c:a:0", "copy", "-c:a:1", "flac", "-c:s", "srt",
           "-metadata:s:a:1", "language=ita", m["mkv"])

    if "libx265" in bb.available_encoders():
        m["hdr"] = d / "hdr10.mov"
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={FPS}:duration=2",
               "-f", "lavfi", "-i", "sine=duration=2",
               "-vf", "format=yuv420p10le,setparams=color_primaries=bt2020:"
                      "color_trc=smpte2084:colorspace=bt2020nc:range=tv",
               "-c:v", "libx265", "-x265-params", "log-level=error",
               "-c:a", "pcm_s16le", "-shortest", m["hdr"])
    return m


@pytest.fixture
def fake_api():
    """A local OpenAI-style server: records each request and answers with
    `reply` as the message content, or as the raw body if `status` != 200;
    first with each (status, body) in `fail`, if any. GET /models lists
    `models`, or answers `reply` as the raw body if it was changed."""
    import http.server
    import threading

    class State:
        reply, status, requests, fail, models = "[]", 200, [], [], []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            State.requests.append({"path": self.path, "auth": self.headers.get("Authorization"),
                                   "body": body})
            status, raw = State.fail.pop(0) if State.fail else (State.status, State.reply)
            out = (json.dumps({"choices": [{"message": {"content": raw}}]})
                   if status == 200 else raw).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "0")  # retries in tests need no wait
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):  # the list of models
            State.requests.append({"path": self.path, "auth": self.headers.get("Authorization")})
            out = (json.dumps({"object": "list", "data": [{"id": m} for m in State.models]})
                   if State.reply == "[]" else State.reply).encode()
            self.send_response(State.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    State.url = f"http://127.0.0.1:{server.server_address[1]}"
    State.requests, State.fail, State.models = [], [], []
    yield State
    server.shutdown()
