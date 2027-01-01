"""Real videos: probing, frame reading, and renders checked frame by frame
and stream by stream. Needs ffmpeg and ffprobe on PATH."""

import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import av
import numpy as np
import pytest
from PIL import Image, ImageChops, ImageStat

import blurbox as bb
from conftest import FPS, ffprobe_json, render, sequential_frames
from blurbox import Area

pytestmark = pytest.mark.media


def mean_diff(a, b) -> float:
    return max(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b.convert("RGB"))).mean)


def need(media, key):
    if key not in media:
        pytest.skip(f"test video {key!r} needs an encoder this ffmpeg lacks")
    return media[key]


def streams_by_type(path):
    data = ffprobe_json(path)
    by = {}
    for s in data["streams"]:
        by.setdefault(s["codec_type"], []).append(s)
    return by, len(data.get("chapters", []))


# Probe ----------------------------------------------------------------------

def test_probe_reads_size_codecs_and_streams(media, tmp_path):
    info = bb.probe(media["mp4"])
    assert (info.width, info.height, info.rotation) == (320, 240, 0)
    assert info.fps == pytest.approx(FPS)
    assert info.duration == pytest.approx(3, abs=0.1)
    assert (info.codec, info.pix_fmt, info.audio, info.subtitles) == ("h264", "yuv420p", ["aac"], [])
    assert not info.full_range
    info = bb.probe(media["mkv"])
    assert info.audio == ["aac", "flac"] and info.subtitles == ["subrip"]
    bad = tmp_path / "not_a_video.mp4"
    bad.write_bytes(b"hello")
    with pytest.raises(RuntimeError):
        bb.probe(bad)


def test_a_video_with_a_non_ascii_title_is_probed_without_python_utf8_mode(media, tmp_path):
    # The frozen exe and `uv tool install` run without UTF-8 mode, where
    # text=True decodes ffprobe's JSON as cp1252: 東京 has no cp1252 bytes
    src = tmp_path / "titled.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(media["mp4"]), "-c", "copy",
                    "-metadata", "title=東京 Łódź", str(src)], check=True)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    res = subprocess.run(
        [sys.executable, "-X", "utf8=0", "-c",
         "import blurbox, sys; print(blurbox.probe(sys.argv[1]).width)", str(src)],
        cwd=Path(bb.__file__).parent, env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "320"


def test_a_rotated_video_is_probed_read_and_rendered_upright(media, tmp_path):
    info = bb.probe(media["rot"])
    assert info.rotation in (90, 270)
    assert (info.width, info.height) == (240, 320)  # swapped
    reader = bb.FrameReader(media["rot"], info)
    img, _ = reader.get(0)
    reader.close()
    assert img.size == (info.width, info.height) == (240, 320)  # turned as ffmpeg turns it
    out = tmp_path / "out.mp4"
    render(media["rot"], out, [Area(10, 10, 50, 50)])
    v = streams_by_type(out)[0]["video"][0]
    assert (v["width"], v["height"]) == (240, 320)
    assert not any("rotation" in s for s in v.get("side_data_list", []))


# Frame reader ---------------------------------------------------------------

# Forward, backward, frame steps, big jumps and the very end, in one sequence,
# so the reader's cache, continue-decoding and seek paths are all exercised
SEEKS = [0, 1.0, 1 + 1 / FPS, 1 + 2 / FPS, 1 + 1 / FPS, 0.5, 2.9, 0.2, 2.0, 1.97, 99]


def test_frame_reader_matches_sequential_decode(media):
    for key in ("mp4", "ts", "rot"):
        path = media[key]
        info = bb.probe(path)
        reader = bb.FrameReader(path, info)
        ref = sequential_frames(path)
        try:
            for t in SEEKS:
                img, ft = reader.get(t)
                # the reference frame: the first at or after t, else the last one
                rt, rimg = next(((rt, ri) for rt, ri in ref if rt >= t - 0.25 / FPS), ref[-1])
                if info.rotation:
                    rimg = rimg.transpose(reader.transpose)
                assert ft == pytest.approx(rt, abs=1e-6), f"{key}: seek to {t}"
                assert ImageChops.difference(img.convert("RGB"),
                                             rimg.convert("RGB")).getbbox() is None, \
                    f"{key}: seek to {t}: different picture"
        finally:
            reader.close()


# Render: pixels -------------------------------------------------------------

AREAS = [
    Area(10, 10, 120, 60, "blur", 6, [(1.0, 2.0)]),
    Area(180, 100, 100, 100, "pixelate", 10, []),
    Area(200, 20, 80, 50, "black", 20, [(0.5, 1.5)]),
    Area(60, 30, 100, 60, "black", 20, [(1.5, 1.6)]),  # overlaps area 1
    Area(mode="pixelate", strength=8, ranges=[(2.4, 2.6)], full=True),
]
# Frames right on every range edge, one frame either side, and in between
TIMES = [0.2, 0.5 - 1 / FPS, 0.5, 1.0, 1.5, 1.5 + 1 / FPS, 1.6, 1.6 + 1 / FPS, 2.0,
         2.0 + 1 / FPS, 2.5]


def test_render_matches_live_preview(media, tmp_path):
    """What "Show effect" draws is what the render produces, frame by frame,
    including the first and last frame of each range and overlapping areas.
    The .ts source checks the start-time offset between preview and filter."""
    for key in ("mp4", "ts"):
        src = media[key]
        out = tmp_path / f"{key}.mp4"
        render(src, out, AREAS, crf=0)  # lossless, so only colour conversion differs
        info = bb.probe(src)
        src_reader, out_reader = bb.FrameReader(src, info), bb.FrameReader(out, bb.probe(out))
        pad = 0.5 / info.fps
        # Compared area by area, not over the whole frame, where untouched pixels
        # would dilute a mistake. Measured: a correct preview differs by at most
        # ~3.5/255 inside an area (colour rounding), an area wrongly on or off by
        # at least ~18/255
        try:
            for t in TIMES:
                raw, ft = src_reader.get(t)
                items = [(a, a.clipped(info.width, info.height)) for a in AREAS
                         if a.active(ft, pad)]
                preview = bb.apply_effects(raw, items)
                rendered, _ = out_reader.get(t)
                for i, a in enumerate(AREAS):
                    x, y, w, h = a.clipped(info.width, info.height)
                    box = (x, y, x + w, y + h)
                    assert mean_diff(preview.crop(box), rendered.crop(box)) < 8, \
                        f"{key}: t={ft:.4f}, area {i + 1}"
        finally:
            src_reader.close()
            out_reader.close()


def test_render_moves_a_moving_area_as_the_preview_does(media, tmp_path):
    face = Area(mode="black", ranges=[(0.3, 2.5)],
                keys=[(0.5, 20, 20, 40, 40), (2.0, 200, 150, 80, 60)])
    for key in ("mp4", "ts"):
        src = media[key]
        out = tmp_path / f"{key}.mp4"
        render(src, out, [face], crf=0)
        info = bb.probe(src)
        src_reader, out_reader = bb.FrameReader(src, info), bb.FrameReader(out, bb.probe(out))
        try:
            for t in [0.2, 0.5, 1.0, 1.25 + 1 / FPS, 2.0, 2.4]:
                raw, ft = src_reader.get(t)
                on = face.active(ft, 0.5 / info.fps)
                preview = bb.apply_effects(raw, [(face, face.clipped(info.width, info.height, ft))]
                                           if on else [])
                rendered, _ = out_reader.get(t)
                # Where the box is now, and where it was at the start
                for x, y, w, h in [face.rect_at(ft), face.rect_at(0.5)]:
                    box = (x, y, x + w, y + h)
                    assert mean_diff(preview.crop(box), rendered.crop(box)) < 8, \
                        f"{key}: t={ft:.4f}"
        finally:
            src_reader.close()
            out_reader.close()


def raw_frame(src, filtergraph=None) -> bytes:
    """The first frame as raw yuv420p10le bytes, optionally after a graph."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(src)]
    if filtergraph:
        cmd += ["-filter_complex", filtergraph, "-map", "[v]"]
    cmd += ["-frames:v", "1", "-pix_fmt", "yuv420p10le", "-f", "rawvideo", "-"]
    return subprocess.run(cmd, capture_output=True, check=True).stdout


def test_10_bit_video_keeps_its_bit_depth_in_the_areas_and_around_them(media, tmp_path):
    src = need(media, "hdr")
    out = tmp_path / "out.mp4"
    render(src, out, [Area(40, 40, 64, 32, "black")])
    with av.open(str(out)) as c:
        frame = next(c.decode(video=0))
    assert frame.format.name == "yuv420p10le"
    y_plane = frame.planes[0]
    row = bytes(y_plane)[50 * y_plane.line_size:][:y_plane.line_size]
    lumas = struct.unpack(f"<{frame.width}H", row[:2 * frame.width])
    # 10-bit limited-range black is 64 (8-bit black would be 16); HEVC
    # compression may nudge a few values by one or two
    assert all(64 <= y <= 66 for y in lumas[45:95]) and 64 in lumas[45:95]
    # Outside the areas the graph must pass 10-bit pixels through exactly:
    # any hidden trip through 8 bits (as overlay makes by default) changes them
    info = bb.probe(src)
    areas = [Area(40, 120, 64, 32, m, 8) for m in ("black", "blur", "pixelate")]
    for i, a in enumerate(areas):
        a.x += 90 * i
    fg = bb.build_filter([(a, a.clipped(info.width, info.height)) for a in areas], info)
    before, after = raw_frame(src), raw_frame(src, fg)
    # Luma rows 0-99 lie above every area (they start at y=120)
    rows = 100 * info.width * 2
    assert len(after) == len(before) and after[:rows] == before[:rows]


@pytest.mark.parametrize("codec, pix_fmt", [("qtrle", "rgb24"), ("ffv1", "gbrp")])
def test_rgb_video_keeps_its_colours_outside_the_areas_and_the_black_box_is_black(
        tmp_path, codec, pix_fmt):
    import numpy as np
    src, out = tmp_path / ("rgb.mov" if codec == "qtrle" else "rgb.mkv"), tmp_path / "out.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=64x64:d=0.2", "-c:v", codec, "-pix_fmt", pix_fmt, str(src)],
                   check=True)
    areas = [Area(0, 0, 16, 16, "black"), Area(32, 32, 16, 16, "blur", 5)]
    info = bb.probe(src)
    assert av.VideoFormat(info.pix_fmt).is_rgb
    fg = bb.build_filter([(a, a.clipped(64, 64)) for a in areas], info)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex", fg,
                    "-map", "[v]", "-c:v", "ffv1", str(out)], check=True)

    def rgb(path):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f",
                              "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(64, 64, 3).astype(int)

    before, after = rgb(src), rgb(out)
    outside = np.ones((64, 64), bool)
    outside[0:16, 0:16] = outside[32:48, 32:48] = False
    assert np.abs(before - after)[outside].mean() < 2
    assert after[0:16, 0:16].max() <= 2


# Render: streams ------------------------------------------------------------

def test_hdr_is_probed_and_rendered_with_its_codec_depth_and_colour(media, tmp_path):
    src = need(media, "hdr")
    info = bb.probe(src)
    assert (info.codec, info.pix_fmt) == ("hevc", "yuv420p10le")
    assert info.color == {"-color_primaries": "bt2020", "-color_trc": "smpte2084",
                          "-colorspace": "bt2020nc", "-color_range": "tv"}
    assert info.audio == ["pcm_s16le"]
    out = tmp_path / "out.mp4"
    notes = render(src, out, [Area(10, 10, 100, 60, "blur", 8), Area(150, 50, 80, 80, "pixelate", 8)])
    by, _ = streams_by_type(out)
    v = by["video"][0]
    assert (v["codec_name"], v["pix_fmt"], v["codec_tag_string"]) == ("hevc", "yuv420p10le", "hvc1")
    assert (v["color_primaries"], v["color_transfer"], v["color_space"]) == \
        ("bt2020", "smpte2084", "bt2020nc")
    assert [a["codec_name"] for a in by["audio"]] == ["alac"]  # PCM does not fit in MP4
    assert notes == ["Audio track 1 (pcm_s16le) converted to ALAC (lossless)."]


def test_render_mkv_keeps_tracks_and_chapters_in_mp4_and_mkv(media, tmp_path):
    out = tmp_path / "out.mp4"
    assert render(media["mkv"], out, [Area(10, 10, 50, 50)]) == []
    by, chapters = streams_by_type(out)
    assert [a["codec_name"] for a in by["audio"]] == ["aac", "flac"]
    assert by["audio"][1]["tags"]["language"] == "ita"
    assert [s["codec_name"] for s in by["subtitle"]] == ["mov_text"]
    assert chapters == 2
    out = tmp_path / "out.mkv"  # copies everything
    render(media["mkv"], out, [Area(10, 10, 50, 50)])
    by, chapters = streams_by_type(out)
    assert [a["codec_name"] for a in by["audio"]] == ["aac", "flac"]
    assert [s["codec_name"] for s in by["subtitle"]] == ["subrip"]
    assert chapters == 2


def test_render_mkv_converts_mp4_subtitles_that_matroska_cannot_hold(media, tmp_path):
    src = tmp_path / "subs.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(media["mp4"]), "-i",
                    str(media["mkv"].with_name("subs.srt")), "-map", "0:v", "-map", "1:s",
                    "-c:v", "copy", "-c:s", "mov_text", str(src)], check=True)
    assert bb.probe(src).subtitles == ["mov_text"]
    out = tmp_path / "out.mkv"
    render(src, out, [Area(10, 10, 50, 50)])
    by, _ = streams_by_type(out)
    assert [s["codec_name"] for s in by["subtitle"]] == ["subrip"]


def test_render_webm_converts_what_it_must(media, tmp_path):
    if not {"libvpx-vp9", "libopus"} <= bb.available_encoders():
        pytest.skip("needs libvpx-vp9 and libopus")
    out = tmp_path / "out.webm"
    notes = render(media["mkv"], out, [Area(10, 10, 50, 50)])
    by, _ = streams_by_type(out)
    assert by["video"][0]["codec_name"] == "vp9"
    assert [a["codec_name"] for a in by["audio"]] == ["opus", "opus"]
    assert [s["codec_name"] for s in by["subtitle"]] == ["webvtt"]
    assert len(notes) == 3  # video re-encode + two audio conversions


def test_render_with_hundreds_of_areas_is_fast_and_takes_a_graph_longer_than_a_command_line(
        media, tmp_path):
    """One effect pass per effect, not one chain per area: with a chain per
    area, 300 areas took minutes on this 3 s clip."""
    src, out = media["mp4"], tmp_path / "out.mp4"
    info = bb.probe(src)
    areas = [Area(5 + (i * 13) % 300, 5 + (i * 7) % 220, 10, 10, "blur", 3,
                  [(i * 0.007, i * 0.007 + 0.2)]) for i in range(300)]
    cmd, _ = bb.render_command(src, info, areas, out, 18)
    start = time.monotonic()
    rc, msg = bb.run_ffmpeg(cmd, info.duration, lambda pct: None)
    assert rc == 0, msg
    assert time.monotonic() - start < 20
    # A few hundred areas make a filtergraph longer than Windows takes on a
    # command line (32767 characters): ffmpeg then reads it from a file. The
    # graph is lengthened with null filters, which cost nothing to run, with long
    # names: thousands of filters with short ones crash ffmpeg on macOS
    out = tmp_path / "long_graph.mp4"
    cmd, _ = bb.render_command(src, info, [Area(10, 10, 40, 40, "blur", 3)], out, 18)
    i = cmd.index("-filter_complex")
    assert cmd[i + 1].count("[v]") == 1
    cmd[i + 1] = cmd[i + 1].replace("[v]", f",null@{'x' * 500}" * 70 + "[v]")
    assert len(subprocess.list2cmdline(cmd)) > 32767
    rc, msg = bb.run_ffmpeg(cmd, info.duration, lambda pct: None)
    assert rc == 0, msg
    assert bb.probe(out).duration == pytest.approx(info.duration, abs=0.1)


# GPU encoders ---------------------------------------------------------------

def test_an_encoder_works_only_if_it_keeps_the_bit_depth():
    """GPU encoders are listed whether or not their GPU is there, and ffmpeg
    feeds an encoder that lacks a pixel format a lesser one without a word:
    10-bit video, HDR included, would come out in 8 bits."""
    assert bb.encoder_works("libx264", "yuv420p10le")
    assert not bb.encoder_works("mjpeg", "yuv420p10le")  # 8-bit only
    assert bb.encoder_works("libx264", "")  # format unknown: 8-bit 4:2:0
    assert not bb.encoder_works("no_such_encoder", "yuv420p")


def test_an_area_with_no_effect_changes_nothing_in_the_render(media, tmp_path):
    areas = [bb.Area(10, 10, 60, 60, "none"), bb.Area(200, 100, 60, 60, "black")]
    out = tmp_path / "out.mp4"
    render(media["mp4"], out, areas)
    info = bb.probe(out)
    reader = bb.FrameReader(out, info)
    img = np.asarray(reader.get(1.0)[0].convert("RGB"))
    reader.close()
    assert img[110:150, 210:250].max() < 20 and img[15:65, 15:65].max() > 100
    frame = Image.fromarray(np.full((240, 320, 3), 200, np.uint8))
    shown = np.asarray(bb.apply_effects(frame, [(a, (a.x, a.y, a.w, a.h)) for a in areas]))
    assert (shown[10:70, 10:70] == 200).all() and (shown[100:160, 200:260] == 0).all()
    with pytest.raises(ValueError, match="effect None"):
        bb.check_areas(areas[:1], info)
