"""Pure logic: time parsing, areas, filtergraphs, the stream plan and the
shell text of commands. No ffmpeg run is needed (the encoder list is
replaced where it matters)."""

import json
import shlex
import sys
from pathlib import Path

import pytest
from PIL import Image

import blurbox as bb
from blurbox import Area, VideoInfo
from conftest import ffmpeg, moving_frames, moving_video

DATA = Path(__file__).parent / "data"

ALL_ENCODERS = frozenset({"libx264", "libx265", "libsvtav1", "libvpx-vp9", "libopus",
                          "aac", "alac", "flac", "mov_text", "webvtt"})


def info(**kw) -> VideoInfo:
    base = dict(width=1920, height=1080, duration=60.0, offset=0.0, fps=25.0, rotation=0,
                codec="h264", pix_fmt="yuv420p")
    return VideoInfo(**{**base, **kw})


def value_after(args: list[str], opt: str) -> str:
    return args[args.index(opt) + 1]


def use_config(monkeypatch, folder):
    """Settings and downloaded models in `folder`, never the user's."""
    monkeypatch.setenv("APPDATA", str(folder))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(folder))


@pytest.fixture
def encoders(monkeypatch):
    """Pretend exactly these encoders exist; returns a setter."""
    def use(names=ALL_ENCODERS):
        monkeypatch.setattr(bb, "available_encoders", lambda: frozenset(names))
    use()
    return use


# Time -----------------------------------------------------------------------

def test_times_are_parsed_and_written_as_people_say_them():
    for text, secs in [("75.5", 75.5), ("1:05.5", 65.5), ("1:00:00", 3600.0), (" 2:03 ", 123.0)]:
        assert bb.parse_time(text) == pytest.approx(secs)
    for bad in ["", "abc", "1:2:3:4", "-5"]:
        with pytest.raises(ValueError):
            bb.parse_time(bad)
    assert bb.fmt_time(3661.25) == "1:01:01.250"
    assert bb.fmt_time(59.9999) == "0:01:00.000"  # rounds before splitting minutes
    # The time left of a job
    assert [bb.fmt_left(s) for s in (0.3, 45, 59.6, 200, 3599, 3900)] == [
        "1 s", "45 s", "1 min 00 s", "3 min 20 s", "59 min 59 s", "1 h 05 min"]


# Areas ----------------------------------------------------------------------

def moving(ranges=((0.5, 3.5),)) -> Area:
    return Area(mode="black", ranges=list(ranges),
                keys=[(1.0, 100, 50, 40, 20), (3.0, 200, 70, 60, 40)])


def test_area_is_on_during_its_ranges_and_clipped_to_the_frame():
    assert Area().active(123.4, pad=0)  # no ranges: always
    a = Area(ranges=[(1.0, 2.0), (5.0, 6.0)])
    assert a.active(1.0, 0) and a.active(2.0, 0) and not a.active(3.0, 0)
    # the pad widens both ends: a frame rounded slightly outside still counts
    assert a.active(0.99, 0.02) and not a.active(2.03, 0.02)
    assert Area(1800, 1000, 300, 200).clipped(1920, 1080) == (1800, 1000, 120, 80)
    assert Area(-10, -10, 50, 50).clipped(1920, 1080) == (0, 0, 50, 50)
    assert Area().clipped(1920, 1080) is None  # not drawn
    assert Area(1919, 10, 50, 50).clipped(1920, 1080) is None  # 1 px left
    # whole frame: covers everything, and keeps its rectangle for later
    a = Area(10, 20, 30, 40, full=True)
    assert a.clipped(640, 480) == (0, 0, 640, 480)
    a.full = False
    assert a.clipped(640, 480) == (10, 20, 30, 40)


def test_area_json_roundtrip_keeps_moving_keys_and_sanitises():
    a = Area(10, 20, 300, 400, "pixelate", 12, [(1.23456, 2.5)], full=True)
    b = Area.from_json(a.to_json())
    assert (b.x, b.y, b.w, b.h, b.mode, b.strength, b.full) == (10, 20, 300, 400, "pixelate", 12, True)
    assert b.ranges == [(1.2346, 2.5)]  # stored to 4 decimals
    c = Area.from_json({"effect": "sparkles", "strength": 0, "ranges": [[9, 10], [1, 2]]})
    assert (c.mode, c.strength, c.full) == ("black", 1, False)
    assert c.ranges == [(1.0, 2.0), (9.0, 10.0)]  # sorted
    m = moving()
    d = m.to_json()
    # An older blurbox reads x/y/w/h only: the rectangle around the whole way
    assert (d["x"], d["y"], d["w"], d["h"]) == (100, 50, 160, 60)
    b = Area.from_json(json.loads(json.dumps(d)))
    assert b.keys == m.keys and b.rect_at(2.0) == (150, 60, 50, 30)
    assert "keys" not in Area(1, 2, 3, 4).to_json()


def test_area_label():
    assert Area(200, 100, 400, 150, "blur", 25, [(1, 2), (3, 4)]).label(0) == \
        "1.  Blur 25,  400×150 at 200,100,  2 ranges"
    assert Area().label(2) == "3.  Black box,  not drawn yet,  always"
    assert Area(full=True, ranges=[(1, 2)]).label(0) == "1.  Black box,  whole frame,  1 range"
    assert "moving" in moving().label(0)


def test_a_moving_area_goes_straight_between_its_keys_and_takes_a_key_where_moved():
    a = moving()
    assert (a.x, a.y, a.w, a.h) == (100, 50, 160, 60)  # the rectangle around its way
    assert a.rect_at(0.0) == (100, 50, 40, 20)  # before the first key: there
    assert a.rect_at(2.0) == (150, 60, 50, 30)
    assert a.rect_at(9.0) == (200, 70, 60, 40)
    assert a.clipped(640, 360, 2.0) == (150, 60, 50, 30)
    assert a.clipped(640, 360) == (100, 50, 160, 60)
    still = Area(10, 20, 30, 40)
    assert still.rect_at(5.0) == (10, 20, 30, 40)
    a.set_at(2.0, 10, 10, 50, 30, near=0.02)  # between the keys: a new one
    assert [k[0] for k in a.keys] == [1.0, 2.0, 3.0] and a.rect_at(2.0) == (10, 10, 50, 30)
    assert (a.x, a.y) == (10, 10)
    a.set_at(3.01, 300, 70, 60, 40, near=0.02)  # on a key: that key moves
    assert a.keys[-1] == (3.0, 300, 70, 60, 40) and len(a.keys) == 3
    still.set_at(2.0, 1, 2, 3, 4, near=0.02)
    assert (still.x, still.y, still.w, still.h, still.keys) == (1, 2, 3, 4, [])


def test_a_moving_area_with_many_keys_gives_its_box_at_every_frame_fast():
    # A face followed for 15 minutes at 30 fps; the export asks for the box
    # at every frame, so one lookup must not walk all the keys
    import time
    n = 27000
    a = Area(ranges=[(0.0, n / 30)], keys=[(i / 30, i % 500, 10, 40, 40) for i in range(n)])
    start = time.perf_counter()
    boxes = [a.rect_at((i + 0.5) / 30) for i in range(n)]
    assert time.perf_counter() - start < 2.0
    assert boxes[0] == (0, 10, 40, 40) and boxes[101] == (102, 10, 40, 40)  # half way: rounds
    assert boxes[-1] == ((n - 1) % 500, 10, 40, 40)  # after the last key: there


def test_each_time_range_has_its_own_place():
    a = Area(10, 10, 20, 20, "blur", ranges=[(2.0, 3.0), (0.0, 1.0)])
    assert a.ranges == [(0.0, 1.0), (2.0, 3.0)]
    assert a.rect_at(0.5) == a.rect_at(2.5) == (10, 10, 20, 20)  # as in older projects
    a.set_at(2.5, 100, 50, 30, 30, near=0.02)  # moved where the range at 2.5 s is
    assert a.rect_at(0.5) == (10, 10, 20, 20) and a.rect_at(2.5) == (100, 50, 30, 30)
    assert (a.x, a.y, a.w, a.h) == (10, 10, 120, 70)  # around every place, for older versions
    assert a.rect_at(1.8) == (100, 50, 30, 30)  # between ranges: the nearest one's
    a.add_range(4.0, 5.0, a.rect_at(4.0))  # a new range starts at the nearest one's place
    a.retime_range(0, 0.0, 1.5)
    assert a.ranges == [(0.0, 1.5), (2.0, 3.0), (4.0, 5.0)]
    assert [a.rect_at(t) for t in (1.2, 2.5, 4.5)] == [(10, 10, 20, 20), (100, 50, 30, 30),
                                                      (100, 50, 30, 30)]
    a.remove_range(1)
    assert [a.rect_at(t) for t in (0.5, 4.5)] == [(10, 10, 20, 20), (100, 50, 30, 30)]
    b = Area.from_json(json.loads(json.dumps(a.to_json())))
    assert b.ranges == a.ranges and [b.rect_at(t) for t in (0.5, 4.5)] == [(10, 10, 20, 20),
                                                                           (100, 50, 30, 30)]
    assert "2 places" in a.label(0)
    assert "places" not in Area(1, 2, 3, 4, ranges=[(0, 1)]).to_json()  # one place: as before
    # A range with no place yet takes the first one drawn
    a = Area(mode="blur", ranges=[(0.0, 1.0), (2.0, 3.0)])  # ranges set, nothing drawn
    a.set_at(0.5, 10, 10, 20, 20, near=0.02)
    assert a.rect_at(2.5) == (10, 10, 20, 20)
    # A moved copy moves every place and key
    a = Area(10, 10, 20, 20, ranges=[(0.0, 1.0), (2.0, 3.0)])
    a.set_at(2.5, 100, 50, 30, 30, near=0.02)
    a.move(20, 5)
    assert [a.rect_at(t) for t in (0.5, 2.5)] == [(30, 15, 20, 20), (120, 55, 30, 30)]
    m = moving()
    m.move(20, 5)
    assert m.rect_at(1.0) == (120, 55, 40, 20) and (m.x, m.y) == (120, 55)


# Filters --------------------------------------------------------------------

def vars_black(full_range: bool) -> str:
    (name, args), = bb.effect_chain("black", 100, 100, 20, full_range)
    assert name == "lutyuv"
    return args


def test_effects_use_their_strength_in_the_filter_and_the_preview():
    assert vars_black(False) == "y=minval:u=(minval+maxval)/2:v=(minval+maxval)/2"
    assert vars_black(True).startswith("y=0:")  # full-range black is 0
    assert bb.effect_chain("blur", 100, 100, 7, False) == [("gblur", "sigma=7")]
    assert bb.effect_chain("pixelate", 300, 120, 16, False) == [("pixelize", "w=16:h=16")]
    # block sizes kept within pixelize's 1..1024
    assert bb.effect_chain("pixelate", 10, 10, 0, False) == [("pixelize", "w=1:h=1")]
    assert bb.effect_chain("pixelate", 4000, 3000, 2000, False) == [("pixelize", "w=1024:h=1024")]
    # "Block size (px)" means it in the preview: blocks start every `strength`
    # pixels from the area's corner, whatever ffmpeg's scaler does (the last
    # block may be cut short; on 4:2:0 video pixelize rounds odd sizes down to even)
    img = Image.new("RGB", (100, 20))
    img.putdata([(x * 2, x * 2, x * 2) for _ in range(20) for x in range(100)])
    out = bb.apply_effects(img, [(Area(0, 0, 100, 20, "pixelate", 8), (0, 0, 100, 20))])
    row = [out.getpixel((x, 10)) for x in range(100)]
    assert [x for x in range(1, 100) if row[x] != row[x - 1]] == list(range(8, 100, 8))


def test_build_filter_chains_areas_and_keeps_pixel_format():
    fg = bb.build_filter([(Area(mode="blur", strength=9), (10, 20, 30, 40))], info())
    assert fg == ("[0:v]split=3[b0][e0][m0];[e0]gblur=sigma=9[f0];"
                  "[m0]format=yuv420p,lutyuv=y=0:u=0:v=0,"
                  "drawbox=x=10:y=20:w=30:h=40:c=white:t=fill,format=yuv420p,"
                  "lutyuv=y='gt(val,0)*255':u='gt(val,0)*255':v='gt(val,0)*255'[k0];"
                  "[b0][f0][k0]maskedmerge[o0];[o0]format=yuv420p[v]")
    items = [(Area(mode="black"), (0, 0, 10, 10)), (Area(mode="blur"), (5, 5, 10, 10))]
    fg = bb.build_filter(items, info(pix_fmt="yuv420p10le"))
    assert "[o0]split=3[b1][e1][m1]" in fg and fg.count("maskedmerge") == 2
    assert "lutyuv=y='gt(val,0)*1023'" in fg  # the mask's maximum at 10 bits
    assert fg.endswith("[o1]format=yuv420p10le[v]")
    assert bb.build_filter(items, info(pix_fmt="")).endswith("null[v]")


def test_build_filter_moves_a_moving_area_frame_by_frame():
    a = Area(mode="black", ranges=[(0.0, 1.0)], keys=[(0.0, 10, 10, 20, 20), (1.0, 50, 10, 40, 20)])
    fg = bb.build_filter([(a, a.clipped(320, 240))], info(fps=10.0, offset=0.5))
    # The box drawn at the first frame, then moved by a command at each frame
    # where it changes, half a frame early (times count from the file start)
    assert "drawbox@k0_0=x=10:y=10:w=20:h=20:c=white:t=fill" in fg
    assert "sendcmd=c='" in fg
    assert "0.9500 drawbox@k0_0 x 30, drawbox@k0_0 w 30;" in fg
    assert fg.count("drawbox@k0_0 x") == 10


def test_build_filter_runs_each_effect_once_in_a_fixed_order_black_last():
    items = [(Area(mode="blur", strength=5), (i, i, 10, 10)) for i in range(300)]
    items.append((Area(mode="black"), (0, 0, 5, 5)))
    fg = bb.build_filter(items, info())
    assert fg.count("gblur") == 1 and fg.count("maskedmerge") == 2
    assert fg.count("drawbox=") == 301
    # The order cannot depend on which areas are on, or the preview of a
    # frame (only the areas on) would stack overlapping effects differently
    # from the render (all areas). Black last: it wins where areas overlap
    items = [(Area(mode=m, strength=s), (0, 0, 10, 10))
             for m, s in [("black", 1), ("pixelate", 8), ("blur", 3), ("pixelate", 4)]]
    fg = bb.build_filter(items, info())
    assert (fg.index("gblur") < fg.index("pixelize=w=4") < fg.index("pixelize=w=8")
            < fg.index("lutyuv=y=minval"))
    assert [(m, s) for (m, s), _ in bb.effect_groups(items)] == [
        ("blur", 3), ("pixelate", 4), ("pixelate", 8), ("black", 0)]


def test_build_filter_turns_each_range_on_at_its_place_in_file_time(encoders):
    a = Area(mode="black", ranges=[(1.0, 2.0), (5.0, 6.5)])
    fg = bb.build_filter([(a, (0, 0, 10, 10))], info(offset=0.5, fps=25.0))
    # pad = half a frame = 0.02 s; offset shifts into ffmpeg's file time
    assert ":enable='between(t,1.4800,2.5200)+between(t,5.4800,7.0200)'" in fg
    a = Area(10, 10, 20, 20, "blur", ranges=[(0.0, 1.0), (2.0, 3.0)])
    a.set_at(2.5, 100, 50, 30, 30, near=0.02)
    cmd, _ = bb.render_command(Path("in.mp4"), info(), [a], Path("out.mp4"), 18)
    graph = value_after(cmd, "-filter_complex")
    assert "drawbox=x=10:y=10:w=20:h=20:c=white:t=fill:enable='between(t,-0.0200,1.0200)'" in graph
    assert "drawbox=x=100:y=50:w=30:h=30:c=white:t=fill:enable='between(t,1.9800,3.0200)'" in graph


# Stream plan ----------------------------------------------------------------

def test_gpu_encoder_takes_the_first_that_works(encoders, monkeypatch):
    encoders(bb.available_encoders() | {"hevc_nvenc", "hevc_qsv", "h264_qsv"})
    works = {"hevc_qsv", "h264_qsv"}
    monkeypatch.setattr(bb, "encoder_works", lambda enc, pix: enc in works)
    assert bb.gpu_encoder("hevc", "yuv420p10le") == "hevc_qsv"  # nvenc listed, but no GPU
    assert bb.gpu_encoder("av1", "yuv420p") is None
    assert bb.gpu_encoder("vp9", "yuv420p") is None


def test_gpu_encoding_maps_the_quality_or_falls_back_to_the_cpu(encoders, monkeypatch):
    for enc, quality in [("hevc_nvenc", ["-preset", "p5", "-rc", "vbr", "-cq", "30", "-b:v", "0"]),
                         ("hevc_qsv", ["-global_quality", "30"])]:
        monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: enc)
        args, notes = bb.plan_streams(info(codec="hevc"), Path("o.mp4"), 30, gpu=True)
        i = args.index("-c:v")
        assert args[i + 1] == enc and args[i + 2:i + 2 + len(quality)] == quality, enc
        assert "-crf" not in args and value_after(args, "-tag:v") == "hvc1" and notes == []
    # The quality stays in the encoder's range
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: "av1_nvenc")
    args, _ = bb.plan_streams(info(codec="av1"), Path("o.mp4"), 63, gpu=True)
    assert value_after(args, "-cq") == "51"
    # Without a GPU encoder the CPU encodes, and says so
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: None)
    args, notes = bb.plan_streams(info(codec="hevc"), Path("o.mp4"), 18, gpu=True)
    assert value_after(args, "-c:v") == "libx265"
    assert any("GPU" in n for n in notes)


def test_video_encoder_follows_source_or_falls_back_to_h264(encoders):
    for codec, ext, encoder in [("h264", ".mp4", "libx264"),
                                ("hevc", ".mp4", "libx265"),
                                ("av1", ".mp4", "libsvtav1"),
                                ("vp9", ".mov", "libx264"),  # no VP9 in QuickTime
                                ("h264", ".webm", "libvpx-vp9")]:
        args, _ = bb.plan_streams(info(codec=codec), Path("out" + ext), 20)
        assert value_after(args, "-c:v") == encoder, (codec, ext)
        assert value_after(args, "-crf") == "20"
    _, notes = bb.plan_streams(info(codec="h264"), Path("o.mp4"), 18)
    assert not any("re-encoded" in n for n in notes)
    encoders(ALL_ENCODERS - {"libx265"})
    args, notes = bb.plan_streams(info(codec="hevc"), Path("o.mp4"), 18)
    assert value_after(args, "-c:v") == "libx264"
    assert any("re-encoded as H264" in n and "hevc" in n for n in notes)


def test_hevc_tag_and_colour_metadata(encoders):
    color = {"-color_primaries": "bt2020", "-color_trc": "smpte2084"}
    mp4, _ = bb.plan_streams(info(codec="hevc", color=color), Path("o.mp4"), 18)
    mkv, _ = bb.plan_streams(info(codec="hevc"), Path("o.mkv"), 18)
    assert value_after(mp4, "-tag:v") == "hvc1" and "-tag:v" not in mkv
    assert value_after(mp4, "-color_trc") == "smpte2084" and "+faststart" in mp4


def test_every_audio_track_is_copied_or_converted(encoders):
    for audio, ext, codec in [("aac", ".mp4", "copy"),
                              ("pcm_s16le", ".mp4", "alac"),  # lossless where the container allows
                              ("pcm_s16le", ".mov", "copy"),
                              ("dts", ".mp4", "aac"),
                              ("dts", ".mkv", "copy"),
                              ("aac", ".webm", "libopus")]:
        args, notes = bb.plan_streams(info(audio=[audio]), Path("o" + ext), 18)
        assert value_after(args, "-map") == "0:a:0" and value_after(args, "-c:a:0") == codec, \
            (audio, ext)
        assert any(n.startswith("Audio") for n in notes) == (codec != "copy"), (audio, ext)
    args, _ = bb.plan_streams(info(audio=["aac", "pcm_s24le", "ac3"]), Path("o.mp4"), 18)
    assert [args[i + 1] for i, a in enumerate(args) if a == "-map"] == ["0:a:0", "0:a:1", "0:a:2"]


def test_subtitles_and_attachments(encoders):
    subs = ["hdmv_pgs_subtitle", "subrip"]
    mp4, notes = bb.plan_streams(info(subtitles=subs, attachments=1), Path("o.mp4"), 18)
    # picture subtitles cannot go into MP4: the text track becomes output track 0
    assert value_after(mp4, "-map") == "0:s:1" and value_after(mp4, "-c:s:0") == "mov_text"
    assert any("Subtitle track 1" in n for n in notes) and any("attachment" in n for n in notes)
    webm, _ = bb.plan_streams(info(subtitles=["subrip"]), Path("o.webm"), 18)
    assert value_after(webm, "-c:s:0") == "webvtt"
    mkv, notes = bb.plan_streams(info(subtitles=subs, attachments=1), Path("o.mkv"), 18)
    assert mkv.count("copy") >= 2 and "0:t" in mkv and not notes


# Shell text -----------------------------------------------------------------

TRICKY = ["C:\\Program Files\\ffmpeg.exe", "-i", "my clip.mp4", "-filter_complex",
          "[0:v]split[b][s];[b][s]overlay=0:0:enable='between(t,1,2)'[v]", "-crf", "18"]


def test_shell_command_quotes_for_posix_and_powershell():
    assert shlex.split(bb.shell_command(TRICKY, windows=False)) == TRICKY
    text = bb.shell_command(TRICKY, windows=True)
    assert text.startswith("& 'C:\\Program Files\\ffmpeg.exe' -i 'my clip.mp4' ")
    # ; and ' would break an unquoted PowerShell line: quoted, ' doubled
    assert "'[0:v]split[b][s];[b][s]overlay=0:0:enable=''between(t,1,2)''[v]'" in text
    assert text.endswith(" -crf 18")  # plain arguments stay bare


def test_ffmpeg_listing_gives_the_encoders_and_only_the_latest_version_renders(monkeypatch):
    for line, ok in [("ffmpeg version 9.0.2-full_build-www.gyan.dev", True),
                     ("ffmpeg version n9.1-2-gabc1234", True),
                     ("ffmpeg version 10.0", True),
                     # Git builds name no release: they are newer than the last one
                     ("ffmpeg version N-121000-g1234567", True),
                     ("ffmpeg version 2026-11-01-git-abc1234-full_build-www.gyan.dev", True),
                     ("ffmpeg version 8.0.1", False),
                     ("ffmpeg version 6.1.1-3ubuntu5", False)]:
        monkeypatch.setattr(bb, "ffmpeg_version", lambda: line)
        problem = bb.ffmpeg_unsupported()
        assert (problem is None) == ok, line
        assert ok or "ffmpeg 9" in problem
    listing = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC
 A....D aac                  AAC (Advanced Audio Coding)
"""
    class Result:
        stdout = listing
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: Result())
    bb.available_encoders.cache_clear()
    try:
        assert bb.available_encoders() == {"libx264", "aac"}  # not the legend's "="
    finally:
        bb.available_encoders.cache_clear()


def test_run_ffmpeg_ends_at_100_only_when_the_render_succeeds():
    """ffmpeg's last report can stop short of the duration (98% with
    Ubuntu's ffmpeg 6.1): a finished render still shows 100%."""
    import sys
    report = "print('out_time_us=2940000'); print('progress=end'); raise SystemExit({})"
    seen = []
    assert bb.run_ffmpeg([sys.executable, "-c", report.format(0)], 3.0, seen.append)[0] == 0
    assert seen == [98.0, 100.0]
    seen.clear()
    assert bb.run_ffmpeg([sys.executable, "-c", report.format(1)], 3.0, seen.append)[0] == 1
    assert seen == [98.0]


# AI prefill -----------------------------------------------------------------

def test_parse_boxes_reads_every_way_a_model_answers():
    reply = 'Found:\n```json\n[{"label": "face", "box_2d": [100, 200, 300, 400]}]\n```'
    assert bb.parse_boxes(reply, 1000, 500) == [(200, 50, 200, 100)]
    assert bb.parse_boxes("[]", 1000, 500) == []
    assert bb.parse_boxes("No faces here.", 1000, 500) == []
    # Qwen-VL's native order, x first, and a small model's boxes repeated in one object
    reply = '[{"label": "face", "bbox_2d": [200, 100, 400, 300], "bbox_2d": [0, 0, 100, 100]}]'
    assert bb.parse_boxes(reply, 1000, 500) == [(200, 50, 200, 100), (0, 0, 100, 50)]
    # Corners in either order, clamped to the frame; empty boxes and labels without one dropped
    reply = '[{"box_2d": [400, 300, 100, -50]}, {"box_2d": [10, 10, 10, 900]}, {"label": "x"}]'
    assert bb.parse_boxes(reply, 1000, 1000) == [(0, 100, 300, 300)]
    # Thinking, prose in brackets and numbers that are not numbers skipped
    text = ('<think>A face at [1, 2]? [{"bbox_2d": [0, 0, 999, 999]}]</think>'
            'Found faces [see below]:\n```json\n'
            '[{"bbox_2d": [0, 0, 500, 500]}, {"bbox_2d": [NaN, 0, 10, 10]}]\n```\n'
            'Plates: [{"bbox_2d": [600, 600, 700, 700]}] Again: [{"bbox_2d": [0, 0, 500, 500]}]')
    assert bb.parse_boxes(text, 100, 100) == [(0, 0, 50, 50), (60, 60, 10, 10)]



def test_parse_boxes_survives_a_reply_that_is_hostile_to_the_json_parser():
    good = '[{"bbox_2d": [0, 0, 500, 500]}]'
    # A number of 400 digits overflows float(); a few thousand nested brackets overflow the stack
    huge = '[{"bbox_2d": [' + "9" * 400 + ", 0, 10, 10]}]"
    assert bb.parse_boxes(huge + " " + good, 100, 100) == [(0, 0, 50, 50)]
    assert bb.parse_boxes("[" * 3000 + " " + good, 100, 100) == [(0, 0, 50, 50)]


def runner(t):
    """A 40 px face going 60 px a second: no overlap from one sample to the next."""
    return (round(100 + 60 * t), 100, 40, 40)


def covered(areas, box, t) -> bool:
    """Whether one of the areas on at time t holds the whole box."""
    x, y, w, h = box
    return any(s <= t <= e and ax <= x and ay <= y and x + w <= ax + aw and y + h <= ay + ah
               for (ax, ay, aw, ah), (s, e) in areas)


def test_merge_links_each_box_to_the_nearest_box_of_about_its_size():
    still = (100, 100, 50, 50)
    areas = bb.merge_detections([(0.0, [still]), (1.0, [(105, 100, 50, 50)]), (2.0, [])],
                                step=1.0, duration=10.0, width=640, height=360)
    assert len(areas) == 1
    (x, y, w, h), (s, e) = areas[0]
    assert (s, e) == (0.0, 1.5)
    assert x <= 100 and y <= 100 and x + w >= 155 and y + h >= 150  # union plus margin
    # Far moves and separate objects are split
    left, right = (0, 0, 40, 40), (500, 300, 40, 40)
    areas = bb.merge_detections([(0.0, [left, right]), (1.0, [right]), (2.0, [left])],
                                step=1.0, duration=2.0, width=640, height=360)
    assert sorted(r for _, r in areas) == [(0.0, 1.5), (0.0, 2.0)]  # left missed once only
    # Face 1 steps left; face 2, just right of it, stands still and keeps its own box
    one, two = (100, 100, 40, 40), (140, 100, 40, 40)
    areas = bb.merge_detections([(0.0, [one, two]), (1.0, [(55, 100, 40, 40), two])],
                                1.0, 10.0, 640, 360)
    assert sorted(r for _, r in areas) == [(0.0, 1.5), (0.0, 1.5)]
    face, crowd = (100, 100, 40, 40), (100, 100, 100, 100)  # same corner, 2.5 times larger
    assert len(bb.merge_detections([(0.0, [face]), (1.0, [crowd])], 1.0, 10.0, 640, 360)) == 2


def test_merge_bridges_missed_samples_up_to_its_patience():
    box = (100, 100, 50, 50)
    once = bb.merge_detections([(0.0, [box]), (1.0, [box]), (2.0, []), (3.0, [box])],
                               step=1.0, duration=10.0, width=640, height=360)
    assert [r for _, r in once] == [(0.0, 3.5)]
    twice = bb.merge_detections([(0.0, [box]), (1.0, []), (2.0, []), (3.0, [box])],
                                step=1.0, duration=10.0, width=640, height=360)
    assert sorted(r for _, r in twice) == [(0.0, 0.5), (2.5, 3.5)]
    # After a missed sample it follows farther
    areas = bb.merge_detections([(0.0, [runner(0)]), (1.0, []), (2.0, [runner(2)])],
                                1.0, 10.0, 640, 360)
    assert len(areas) == 1
    # A face detector at every frame loses a face for a few frames (a turn,
    # a hand in front): the face stays one area, moving across the gap
    samples = [(0.0, [(100, 100, 40, 40)]), (0.1, []), (0.2, []), (0.3, []),
               (0.4, [(110, 100, 40, 40)])]
    (rect, rng, keys), = bb.merge_detections(samples, 0.1, 1.0, 640, 480, moving=True,
                                             patience=3)
    assert rng == pytest.approx((0.0, 0.45)) and [k[0] for k in keys] == [0.0, 0.4]
    assert len(bb.merge_detections(samples, 0.1, 1.0, 640, 480, moving=True)) == 2


def test_merge_lasts_to_the_end_of_the_video_for_what_is_seen_in_the_last_sample():
    box = (100, 100, 50, 50)
    samples = [(i * 0.25, [box]) for i in range(16)]  # the last sample at 3.75 s of 4
    (_, rng), = bb.merge_detections(samples, 0.25, 4.0, 640, 360)
    assert rng == (0.0, 4.0)  # not 3.875: the frames after it have no sample
    (_, rng, _), = bb.merge_detections(samples, 0.25, 4.0, 640, 360, moving=True)
    assert rng == (0.0, 4.0)
    # What was gone from the last sample ends half a step after its last one
    (_, rng), = bb.merge_detections(samples[:-1] + [(3.75, [])], 0.25, 4.0, 640, 360)
    assert rng == (0.0, 3.625)


def test_merge_follows_a_face_that_runs_in_still_or_moving_areas():
    run = [(float(t), [runner(t)]) for t in range(4)]
    areas = bb.merge_detections(run, 1.0, 10.0, 640, 360)
    assert len(areas) < 4
    # Covered between the samples too, where one piece hands over to the next included
    assert all(covered(areas, runner(i / 4), i / 4) for i in range(13))
    apart = bb.merge_detections(run, 1.0, 10.0, 640, 360, follow=False)
    assert len(apart) == 4 and not covered(apart, runner(0.5), 0.5)
    # A still area never grows to sweep the frame: the track is split
    walk = [(float(t), [(t * 20, 0, 40, 40)]) for t in range(10)]  # overlaps step to step
    areas = bb.merge_detections(walk, 1.0, 10.0, 640, 360)
    assert len(areas) > 1 and all(w < 240 for (_, _, w, _), _ in areas)
    areas = bb.merge_detections(run + [(0.0, [(500, 300, 40, 40)])], 1.0, 10.0, 640, 360,
                                moving=True)
    (rect, rng, keys), = [a for a in areas if a[2]]
    assert rng == (0.0, 3.5) and [k[0] for k in keys] == [0.0, 1.0, 2.0, 3.0]
    face = Area(*rect, keys=keys)
    # Only as large as the face plus its margin, wherever the face is
    assert all(face.rect_at(i / 4)[2] == 48 for i in range(13))
    assert all(covered([(face.rect_at(i / 4), rng)], runner(i / 4), i / 4) for i in range(13))
    assert [a[2] for a in areas if not a[2]] == [[]]  # seen once: a still area


def test_merge_of_a_long_track_takes_time_in_proportion_to_its_length():
    import time
    box = (100, 100, 50, 50)  # a face on screen for an hour, found every frame
    samples = [(i / 30, [box]) for i in range(5000)]
    start = time.perf_counter()
    (_, rng, keys), = bb.merge_detections(samples, 1 / 30, 5000 / 30, 640, 360,
                                             moving=True, patience=3, grow=0)
    assert time.perf_counter() - start < 1.5  # quadratic: 9 s
    assert len(keys) == 5000 and rng[0] == 0.0


def near(a, b, px=2) -> bool:
    return max(abs(p - q) for p, q in zip(a, b)) <= px


def test_tracking_follows_an_object_and_keeps_only_the_keys_a_straight_line_needs():
    frames, truth = moving_frames()
    keys, = bb.track_keys(iter(frames), [[truth[0], truth[-1]]], fps=10.0, reach=0.0)
    a = Area(keys=keys)
    for t, *box in truth:
        assert near(a.rect_at(t), box), t
    # A straight line between the two keys misses it by 120 px halfway
    assert Area(keys=[truth[0], truth[-1]]).rect_at(1.2)[1] == 40
    assert len(keys) < len(truth)  # only the keys a straight line cannot do without
    # Before its first key and after its last too
    frames, truth = moving_frames()
    keys, = bb.track_keys(iter(frames), [[truth[5], truth[19]]], fps=10.0, reach=0.5)
    a = Area(keys=keys)
    for t, *box in truth:
        assert near(a.rect_at(t), box), t
    # A key more than its size from where the object was followed to: what
    # was followed was something else, so a straight line to it
    frames, truth = moving_frames()
    away = (truth[-1][0], truth[-1][1], truth[-1][2] - 40, 30, 30)
    keys, = bb.track_keys(iter(frames), [[truth[0], away]], fps=10.0, reach=0.0)
    assert keys == [truth[0], away]
    line = [(float(t), 10 * t, 0, 20, 20) for t in range(6)]
    assert bb.simplify_keys(line, 1) == [line[0], line[-1]]
    bent = line[:3] + [(3.0, 30, 9, 20, 20)] + line[4:]
    assert bb.simplify_keys(bent, 1) == [line[0], line[2], bent[3], line[4], line[5]]


def test_simplifying_thousands_of_jittering_keys_keeps_the_same_keys_and_stays_quick():
    import random
    import time

    def reference(keys, tol):  # Ramer-Douglas-Peucker, one key at a time
        keep, todo = {0, len(keys) - 1}, [(0, len(keys) - 1)]
        while todo:
            a, b = todo.pop()
            (ta, *pa), (tb, *pb) = keys[a], keys[b]
            worst, at = tol, None
            for m in range(a + 1, b):
                f = (keys[m][0] - ta) / (tb - ta) if tb > ta else 0.0
                d = max(abs(v - (p + (q - p) * f)) for v, p, q in zip(keys[m][1:], pa, pb))
                if d > worst:
                    worst, at = d, m
            if at is not None:
                keep.add(at)
                todo += [(a, at), (at, b)]
        return [keys[i] for i in sorted(keep)]
    random.seed(1)
    keys = [(i / 30, 500 + random.randint(-3, 3), 300 + random.randint(-3, 3), 80, 80)
            for i in range(5000)]
    start = time.perf_counter()
    got = bb.simplify_keys(keys, 1)
    elapsed = time.perf_counter() - start
    assert got == reference(keys, 1)
    assert elapsed < 1.0  # the loop over keys in Python: about 3 s


def test_tracking_backwards_keeps_at_most_about_200_mb_of_frames():
    import weakref

    import numpy as np
    alive, peak = [], [0]

    def frames():  # 2 MB gray frames: a 10 s reach at 60 fps would keep 600 of them
        for k in range(150):
            gray = np.zeros((1000, 2000), np.uint8)
            alive.append(weakref.ref(gray))
            yield k / 60, gray
            peak[0] = max(peak[0], sum(r() is not None for r in alive))
    key = (149 / 60, 1000, 400, 40, 40)  # the first key is on the last frame
    keys, = bb.track_keys(frames(), [[key, (key[0] + 1, *key[1:])]], fps=60.0, reach=10.0)
    assert peak[0] * 2e6 <= 200e6 + 3 * 2e6  # the buffer, the frame in hand and the next
    assert keys[0][0] < key[0]  # it still follows back, as far as the buffer goes


def test_tracking_a_close_up_stays_quick():
    import math
    import time

    import numpy as np
    rng = np.random.default_rng(3)

    def texture(h, w):  # in blocks of 8 px
        return np.kron(rng.integers(0, 256, (h // 8, w // 8), dtype=np.uint8),
                       np.ones((8, 8), np.uint8))
    # A 360-px square going along a curve over a 1280x720 frame
    bg, obj = texture(720, 1280), texture(360, 360)
    frames, truth = [], []
    for k in range(13):
        x, y = 40 + 60 * k, round(40 + 300 * math.sin(math.pi * k / 12))
        img = bg.copy()
        img[y:y + 360, x:x + 360] = obj
        frames.append((k / 10, img))
        truth.append((k / 10, x, y, 360, 360))
    start = time.perf_counter()
    keys, = bb.track_keys(iter(frames), [[truth[0], truth[-1]]], fps=10.0, reach=0.0)
    assert time.perf_counter() - start < 2  # matched at full size: about 0.5 s a frame
    a = Area(keys=keys)
    for t, *box in truth:
        assert near(a.rect_at(t), box, px=8), t


def test_the_models_of_a_server_are_listed_or_the_failure_raised(fake_api):
    fake_api.models = ["zeta-vl", "alpha-vl", "zeta-vl"]
    s = {**bb.AI_DEFAULTS, "provider": "Other (OpenAI-compatible)",
         "url": fake_api.url + "/v1/", "key": "sk-1"}
    assert bb.list_models(s) == ["alpha-vl", "zeta-vl"]
    assert fake_api.requests[-1]["path"] == "/v1/models"
    assert fake_api.requests[-1]["auth"] == "Bearer sk-1"
    for status, body, error in [(404, "no", OSError), (200, '{"models": 3}', ValueError),
                                (200, "not json", ValueError)]:
        fake_api.status, fake_api.reply = status, body
        with pytest.raises(error):
            bb.list_models({**bb.AI_DEFAULTS, "url": fake_api.url})


def test_ai_settings_roundtrip_and_fall_back_to_the_defaults(tmp_path, monkeypatch):
    use_config(monkeypatch, tmp_path)
    s = bb.load_ai_settings()
    assert s == {**bb.AI_DEFAULTS, "keys": {}, "servers": {
        "Ollama (local)": {"url": "http://localhost:11434/v1", "model": "qwen3-vl:4b-instruct"}}}
    # The defaults of a scan
    assert ([s[k] for k in ("look_for", "prompt", "frames", "step", "effect", "workers")]
            == ["Faces", "", "video", "0.5", "blur", "4"])
    assert s["follow"] == "on" and s["moving"] == "off" and s["track"] == "on"
    bb.save_ai_settings({**bb.AI_DEFAULTS, "model": "m", "key": "k"})
    assert bb.load_ai_settings()["model"] == "m"
    assert bb.ai_settings_path().is_relative_to(tmp_path)
    bb.save_ai_settings({**s, "look_for": "Number plates", "frames": "frame", "step": "2.5",
                         "effect": "black", "workers": "2"})
    s = bb.load_ai_settings()
    assert ([s[k] for k in ("look_for", "frames", "step", "effect", "workers")]
            == ["Number plates", "frame", "2.5", "black", "2"])
    assert bb.ai_prompt(s) == bb.AI_PRESETS["Number plates"]  # no prompt of its own
    assert bb.ai_prompt({**s, "prompt": "Every cat"}) == "Every cat"
    # Values out of range fall back to the defaults
    for workers in ("0", "x", "17"):
        bb.ai_settings_path().write_text(json.dumps({
            "look_for": "Cats", "frames": "some", "step": "-1", "effect": "glow",
            "workers": workers, "follow": "yes", "moving": 1, "track": ""}), encoding="utf-8")
        s = bb.load_ai_settings()
        for k in ("look_for", "frames", "step", "effect", "workers", "follow", "moving", "track"):
            assert s[k] == bb.AI_DEFAULTS[k], (workers, k)


def test_ai_settings_keep_each_providers_key_url_and_model_apart(tmp_path, monkeypatch):
    use_config(monkeypatch, tmp_path / "keys")
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "OpenAI", "key": "sk-o"})
    bb.save_ai_settings({**bb.load_ai_settings(), "provider": "Mistral", "key": "sk-m"})
    s = bb.load_ai_settings()
    assert s["provider"] == "Mistral" and s["key"] == "sk-m"
    assert s["keys"] == {"OpenAI": "sk-o", "Mistral": "sk-m"}
    use_config(monkeypatch, tmp_path / "servers")  # settings of their own: no server saved yet
    other, ollama = "Other (OpenAI-compatible)", "Ollama (local)"
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": other, "url": "http://127.0.0.1:3456/v1",
                         "model": "claude-haiku-5-5"})
    bb.save_ai_settings({**bb.load_ai_settings(), "provider": ollama,
                         "url": "http://localhost:11434/v1", "model": "qwen3-vl:8b-instruct"})
    s = bb.load_ai_settings()
    assert s["servers"] == {
        other: {"url": "http://127.0.0.1:3456/v1", "model": "claude-haiku-5-5"},
        ollama: {"url": "http://localhost:11434/v1", "model": "qwen3-vl:8b-instruct"}}
    assert bb.ai_server(s["servers"], other)["url"] == "http://127.0.0.1:3456/v1"
    # A provider never used: its own URL, never the one of the provider before
    assert bb.ai_server(s["servers"], "Mistral") == {"url": "https://api.mistral.ai/v1",
                                                     "model": ""}
    assert bb.ai_server({}, other) == {"url": "", "model": ""}


def test_detect_sends_an_openai_request_with_the_key_and_boxes_the_model_knows(fake_api,
                                                                               monkeypatch):
    fake_api.reply = '[{"label": "face", "box_2d": [0, 0, 500, 500]}]'
    img = Image.new("RGB", (2000, 1000))
    s = {**bb.AI_DEFAULTS, "url": fake_api.url, "model": "m", "key": "sk-1"}
    assert bb.detect(img, "find faces", s) == [(0, 0, 1000, 500)]
    req = fake_api.requests[0]
    assert req["path"] == "/chat/completions" and req["auth"] == "Bearer sk-1"
    assert req["body"]["model"] == "m"
    content = req["body"]["messages"][0]["content"]
    assert any(c.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,")
               for c in content)
    assert "find faces" in json.dumps(content)
    assert "bbox_2d" in json.dumps(content)  # x first, as most models are trained
    # Gemini is asked for its native y-first boxes
    bb.detect(Image.new("RGB", (10, 10)), "p",
              {**bb.AI_DEFAULTS, "url": fake_api.url, "model": "google/gemini-3-flash"})
    text = json.dumps(fake_api.requests[-1]["body"]["messages"])
    assert "box_2d" in text and "ymin" in text and "bbox_2d" not in text
    # A key variable goes only to its provider
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    s = {**bb.AI_DEFAULTS, "provider": "OpenAI", "url": fake_api.url, "model": "m"}
    bb.detect(Image.new("RGB", (100, 100)), "faces", s)
    assert fake_api.requests[-1]["auth"] is None  # not OpenAI's URL: the key stays here
    monkeypatch.setitem(bb.AI_PROVIDERS, "OpenAI", (fake_api.url, "OPENAI_API_KEY"))
    bb.detect(Image.new("RGB", (100, 100)), "faces", s)
    assert fake_api.requests[-1]["auth"] == "Bearer sk-env"


def test_detect_retries_busy_servers_a_few_times_and_reports_errors(fake_api):
    fake_api.fail = [(429, '{"error": {"message": "slow down"}}'), (503, "busy")]
    fake_api.reply = '[{"box_2d": [0, 0, 500, 500]}]'
    s = {**bb.AI_DEFAULTS, "url": fake_api.url, "model": "m"}
    assert bb.detect(Image.new("RGB", (100, 100)), "faces", s) == [(0, 0, 50, 50)]
    assert len(fake_api.requests) == 3
    # A model that refuses a temperature is asked again without one
    fake_api.requests.clear()
    fake_api.fail = [(400, '{"error": {"message": "Unsupported value: temperature does not '
                           'support 0 with this model. Only the default (1) value is supported."}}')]
    bb.detect(Image.new("RGB", (10, 10)), "p", {**bb.AI_DEFAULTS, "url": fake_api.url})
    assert ["temperature" in r["body"] for r in fake_api.requests] == [True, False]
    fake_api.requests.clear()
    fake_api.status, fake_api.reply = 503, '{"error": {"message": "overloaded"}}'
    with pytest.raises(RuntimeError, match="overloaded"):
        bb.detect(Image.new("RGB", (10, 10)), "p", {**bb.AI_DEFAULTS, "url": fake_api.url})
    assert len(fake_api.requests) == bb.AI_RETRIES + 1
    fake_api.status, fake_api.reply = 401, '{"error": {"message": "bad key"}}'
    with pytest.raises(RuntimeError, match="bad key"):
        bb.detect(Image.new("RGB", (10, 10)), "p", {**bb.AI_DEFAULTS, "url": fake_api.url})


def test_detect_retries_dropped_connections_and_timeouts_as_it_does_busy_servers(monkeypatch):
    import socket
    import urllib.error

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"choices": [{"message": {"content": "[]"}}]}'
    errors, slept = [], []

    def urlopen(req, timeout):
        if errors:
            raise errors.pop(0)
        return Reply()
    monkeypatch.setattr(bb.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(bb.time, "sleep", slept.append)
    s = {**bb.AI_DEFAULTS, "url": "https://api.example.com/v1", "model": "m"}
    img = Image.new("RGB", (10, 10))
    errors[:] = [urllib.error.URLError(ConnectionResetError()), TimeoutError(),
                 urllib.error.URLError(TimeoutError())]
    assert bb.detect(img, "faces", s) == [] and slept == [1, 2, 4] and not errors
    # After as many tries as for a busy server, the error is reported
    errors[:] = [TimeoutError()] * (bb.AI_RETRIES + 1)
    with pytest.raises(RuntimeError, match="Cannot reach"):
        bb.detect(img, "faces", s)
    # Another failure (a name that does not resolve) is not tried again,
    # nor a refused connection: no server runs there (Ollama not started)
    for error in (socket.gaierror(), ConnectionRefusedError()):
        errors[:], slept[:] = [urllib.error.URLError(error)], []
        with pytest.raises(RuntimeError, match="Cannot reach"):
            bb.detect(img, "faces", s)
        assert slept == []


def test_a_local_request_waits_for_those_queued_before_it(monkeypatch):
    """A local server may answer the requests sent at once one after the
    other: the last one waits for the others before its own answer."""
    seen = []

    def urlopen(req, timeout):
        seen.append(timeout)
        raise OSError("refused")
    monkeypatch.setattr(bb.urllib.request, "urlopen", urlopen)
    for url in ("http://localhost:11434/v1", "https://api.openai.com/v1"):
        with pytest.raises(RuntimeError):
            bb.detect(Image.new("RGB", (64, 64)), "faces",
                      {**bb.AI_DEFAULTS, "url": url, "workers": "3"})
    assert seen == [120 * 3, 120]  # local, then not


def test_project_data_roundtrip(tmp_path):
    video = tmp_path / "v" / "clip.mp4"
    video.parent.mkdir()
    video.write_bytes(b"")
    path = tmp_path / "p" / "clip_blurbox.json"
    path.parent.mkdir()
    areas = [Area(1, 2, 30, 40, "blur", 20, [(0.5, 2.0)]), Area(full=True)]
    data = bb.project_data(video, path, areas, 23, 1.5)
    assert data["video"] == "../v/clip.mp4" and data["crf"] == 23 and data["position"] == 1.5
    path.write_text(json.dumps(data), encoding="utf-8")
    got, got_areas, candidates = bb.read_project(path)
    assert got_areas == areas and candidates[0].resolve() == video.resolve()
    assert candidates[1] == video.resolve()
    path.write_text('{"app": "other"}', encoding="utf-8")
    with pytest.raises(ValueError):
        bb.read_project(path)
    path.write_text('[1, 2]', encoding="utf-8")
    with pytest.raises(ValueError):
        bb.read_project(path)


def test_scans_cover_the_whole_video_in_time_and_space():
    assert bb.scan_times(3.0, 1.0) == [0.0, 1.0, 2.0]
    assert bb.scan_times(2.5, 1.0) == [0.0, 1.0, 2.0]
    assert bb.scan_times(0.4, 1.0) == [0.0]
    # Faces are looked for at up to 30 frames a second
    assert bb.face_step(30) == pytest.approx(1 / 30)
    assert bb.face_step(25) == pytest.approx(1 / 25)
    assert bb.face_step(59.94) == pytest.approx(2 / 59.94)
    assert bb.face_step(120) == pytest.approx(4 / 120)
    # Tiles cover the frame and overlap
    assert bb.tile_starts(500, 640) == [0]
    starts = bb.tile_starts(1920, 640)
    assert starts[0] == 0 and starts[-1] == 1920 - 640
    assert all(0 < b - a <= 640 - bb.TILE_OVERLAP for a, b in zip(starts, starts[1:]))


@pytest.mark.media
def test_scan_video_without_tk_moves_the_progress_at_every_frame_answered(media, monkeypatch):
    import threading
    monkeypatch.setattr(bb, "detect", lambda img, p, s: [(10, 10, 40, 40)])
    info = bb.probe(media["mp4"])
    done = []
    found = bb.scan_video(media["mp4"], info, "faces", dict(bb.AI_DEFAULTS), [0.0, 1.0, 2.0],
                          1.0, threading.Event(), done.append)
    assert len(found) == 1 and found[0][1] == pytest.approx((0.0, 3.0))
    assert done[-1] == 100
    one = bb.scan_video(media["mp4"], info, "faces", dict(bb.AI_DEFAULTS), [1.0], None,
                        threading.Event(), done.append)
    assert one[0][1] is None
    # Ollama answering one request at a time took 80 s for a batch of four:
    # the bar must not wait for the whole batch
    monkeypatch.setattr(bb, "detect", lambda img, p, s: [])
    done = []
    bb.scan_video(media["mp4"], info, "faces", {**bb.AI_DEFAULTS, "workers": "4"},
                  [0.0, 0.5, 1.0, 1.5], 0.5, threading.Event(), done.append)
    assert done[:3] == [25, 50, 75] and done[-1] == 100


@pytest.mark.media
def test_scan_video_follows_and_tracks_moving_objects_as_the_settings_say(media, tmp_path,
                                                                          monkeypatch):
    import threading
    info = bb.probe(media["mp4"])
    times = [0.0, 1.0, 2.0]
    monkeypatch.setattr(bb, "detect", lambda img, p, s: [(10 + 60 * len(seen), 10, 40, 40)]
                        if not seen.append(1) else [])
    found = {}
    for follow in ("on", "off"):
        seen = []
        found[follow] = bb.scan_video(media["mp4"], info, "faces",
                                      {**bb.AI_DEFAULTS, "workers": "1", "follow": follow},
                                      times, 1.0, threading.Event(), lambda pct: None)
    assert (len(found["on"]), len(found["off"])) == (1, 3)
    assert all(keys == [] for _, _, keys in found["on"])
    seen = []
    (rect, rng, keys), = bb.scan_video(media["mp4"], info, "faces",
                                       {**bb.AI_DEFAULTS, "workers": "1", "moving": "on",
                                        "track": "off"},  # its boxes match nothing to follow
                                       times, 1.0, threading.Event(), lambda pct: None)
    assert len(keys) == 3 and rng == pytest.approx((0.0, 3.0))
    # Tracking moves an area between the frames asked about
    video = tmp_path / "curve.mp4"
    truth = moving_video(video)
    info = bb.probe(video)
    monkeypatch.setattr(bb, "detect", lambda img, p, s: next(asked))
    monkeypatch.setattr(bb, "LINK_DIST", 6)  # the frames asked about are far apart here

    def center(r):
        return r[0] + r[2] / 2, r[1] + r[3] / 2
    found = {}
    for track in ("on", "off"):
        asked = iter([[truth[0][1:]], [truth[12][1:]], [truth[24][1:]]])
        (_, _, keys), = bb.scan_video(video, info, "squares",
                                      {**bb.AI_DEFAULTS, "workers": "1", "moving": "on",
                                       "track": track},
                                      [0.0, 1.2, 2.4], 1.2, threading.Event(), lambda pct: None)
        found[track] = Area(keys=keys)
    for t, *box in truth:
        assert near(center(found["on"].rect_at(t)), center(box)), t
    assert not near(center(found["off"].rect_at(0.6)), center(truth[6][1:]), 20)


@pytest.mark.media
def test_a_local_server_gets_several_requests_at_a_time(media, monkeypatch):
    """Ollama on a laptop GPU answered 4 requests at a time in 1.1 s a
    frame, one at a time in 3 s."""
    import threading
    import time
    lock, running, peak = threading.Lock(), [0], [0]

    def slow(img, p, s):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.2)
        with lock:
            running[0] -= 1
        return []
    monkeypatch.setattr(bb, "detect", slow)
    info = bb.probe(media["mp4"])
    assert bb.ai_is_local(bb.AI_DEFAULTS["url"])
    for workers in ("4", "2"):
        peak[0] = 0
        bb.scan_video(media["mp4"], info, "faces", {**bb.AI_DEFAULTS, "workers": workers},
                      [0.0, 0.5, 1.0, 1.5], 0.5, threading.Event(), lambda pct: None)
        assert peak[0] == int(workers)


@pytest.mark.media
def test_find_faces_looks_at_every_frame_and_makes_moving_areas(media, monkeypatch):
    import threading
    seen = []

    def finder(name, score, **_):
        assert (name, score) == ("YuNet", None)  # None: the model's own least score

        def detect(bgr):
            seen.append(bgr.shape)
            return [(10 + len(seen), 20, 40, 40)]  # a face going right, a px a frame
        return detect
    monkeypatch.setattr(bb, "face_finder", finder)
    info = bb.probe(media["mp4"])
    done, live = [], []
    (rect, rng, keys), = bb.find_faces(media["mp4"], info, "YuNet", threading.Event(),
                                       done.append, lambda t, boxes: live.append(boxes))
    assert seen == [(240, 320, 3)] * 90 and len(live) == 90  # 30 fps: every frame
    assert done[-1] == 100 and rng == pytest.approx((0.0, 3.0), abs=0.02)
    assert len(keys) == 2  # a straight line needs only its ends
    assert Area(keys=keys).rect_at(1.5)[0] == pytest.approx(10 + 46 - 4, abs=1)  # 1.2 by default

    monkeypatch.setattr(bb, "face_finder", lambda name, score, **_: lambda bgr: [(100, 100, 40, 20)])
    for scale, box in ((1.5, (90, 95, 60, 30)), (1.0, (100, 100, 40, 20))):
        (rect, _, _), = bb.find_faces(media["mp4"], info, "YuNet", threading.Event(),
                                      done.append, lambda t, boxes: live.append(boxes),
                                      scale=scale)
        assert rect == box and live[-1] == [box]  # around its center, as previewed

    cancel, seen = threading.Event(), []

    def stopper(name, score, **_):
        def detect(bgr):
            seen.append(1)
            if len(seen) == 5:
                cancel.set()
            return []
        return detect
    monkeypatch.setattr(bb, "face_finder", stopper)
    assert bb.find_faces(media["mp4"], info, "YuNet", cancel, done.append) == []
    assert len(seen) == 5


@pytest.mark.media
def test_find_faces_goes_on_after_a_dropped_frame_to_the_end_of_the_clip(tmp_path, monkeypatch):
    import threading
    video = tmp_path / "dropped.mp4"  # a phone's variable frame rate: frames missing
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=4",
           "-vf", r"select='not(between(n,20,22)+eq(n,60)+eq(n,61))'",
           "-fps_mode", "passthrough", "-c:v", "libx264", "-pix_fmt", "yuv420p", video)
    monkeypatch.setattr(bb, "face_finder",
                        lambda name, score, **_: lambda bgr: [(100, 100, 40, 40)])
    seen = []
    info = bb.probe(video)
    (_, rng, _), = bb.find_faces(video, info, "YuNet", threading.Event(), lambda p: None,
                                       lambda t, boxes: seen.append(t))
    assert seen[-1] > info.duration - 0.1 and rng[1] >= info.duration - 0.05


@pytest.mark.media
def test_find_faces_follows_a_face_it_misses_for_up_to_a_second(media, tmp_path, monkeypatch):
    import threading
    video = tmp_path / "curve.mp4"
    truth = moving_video(video)  # 10 fps: every frame is looked at
    seen = []

    def finder(name, score, **_):
        def detect(bgr):
            seen.append(1)
            k = len(seen) - 1
            return [] if 6 <= k <= 15 else [truth[k][1:]]  # in profile for a second
        return detect
    monkeypatch.setattr(bb, "face_finder", finder)
    done = []
    (_, _, keys), = bb.find_faces(video, bb.probe(video), "YuNet", threading.Event(),
                                  done.append, scale=1.0)
    assert done[-1] == 100 and len(seen) == 25

    def center(r):
        return r[0] + r[2] / 2, r[1] + r[3] / 2
    for t, *box in truth[5:17]:  # along its curve, not straight across the gap
        assert near(center(Area(keys=keys).rect_at(t)), center(box)), t

    # Lost for 0.4 s at 30 frames a second: a face 3 box sizes on is the
    # same, another 14 box sizes away is not
    def found_again(far):
        n = []

        def detect(bgr):
            n.append(1)
            return [] if 30 <= len(n) <= 41 else [(10 + far * (len(n) > 41), 100, 20, 20)]
        return lambda name, score, **_: detect
    info = bb.probe(media["mp4"])
    for far, areas in ((60, 1), (280, 2)):
        monkeypatch.setattr(bb, "face_finder", found_again(far))
        found = bb.find_faces(media["mp4"], info, "YuNet", threading.Event(), done.append,
                              scale=1.0)
        assert len(found) == areas, far


@pytest.mark.media
def test_frame_reader_gives_upright_bgr_frames(media):
    import numpy as np
    info = bb.probe(media["rot"])
    reader = bb.FrameReader(media["rot"], info)
    try:
        bgr, t = reader.bgr(1.0)
        img, _ = reader.get(1.0)
    finally:
        reader.close()
    assert bgr.shape == (img.height, img.width, 3) == (320, 240, 3)
    assert np.abs(bgr[..., ::-1].astype(int) - np.asarray(img).astype(int)).mean() < 1


@pytest.mark.media
def test_frame_reader_opens_a_video_whose_tags_are_not_utf8(tmp_path):
    src = tmp_path / "src.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=1", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-metadata:s:v", "handler_name=Gestor de v_deo", src)
    data = src.read_bytes()
    assert data.count(b"v_deo") == 1
    video = tmp_path / "apple.mp4"  # "vídeo" in Mac Roman, as an old Apple camera wrote it
    video.write_bytes(data.replace(b"v_deo", b"v" + bytes([0x92]) + b"deo"))
    reader = bb.FrameReader(video, bb.probe(video))
    try:
        assert reader.bgr(0.0)[0].shape == (120, 160, 3)
    finally:
        reader.close()


def test_the_ready_made_program_uses_its_own_ffmpeg(tmp_path, monkeypatch):
    exe = ".exe" if sys.platform == "win32" else ""
    (tmp_path / "ffmpeg" / "bin").mkdir(parents=True)
    (tmp_path / "ffmpeg" / "bin" / f"ffprobe{exe}").write_bytes(b"")
    assert bb.bundled("ffprobe") is None  # not a ready-made program
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert bb.bundled("ffprobe") == str(tmp_path / "ffmpeg" / "bin" / f"ffprobe{exe}")
    assert bb.bundled("ffmpeg") is None  # only what is there


def test_a_face_model_is_downloaded_once_and_checked(tmp_path, monkeypatch):
    import hashlib
    use_config(monkeypatch, tmp_path / "cfg")
    src = tmp_path / "src.onnx"
    src.write_bytes(b"model")
    monkeypatch.setitem(bb.FACE_MODELS, "Test", ("test.onnx", src.as_uri(),
                                                 hashlib.sha256(b"model").hexdigest()))
    path = bb.face_model("Test")
    assert path == bb.config_dir() / "models" / "test.onnx" and path.read_bytes() == b"model"
    src.unlink()
    assert bb.face_model("Test") == path  # kept: not downloaded again
    path.unlink()
    src.write_bytes(b"something else")
    with pytest.raises(ValueError, match="SHA-256"):
        bb.face_model("Test")
    assert list(path.parent.iterdir()) == []  # nothing half-checked is left


def tos_frame():
    """A frame of Tears of Steel with two faces, as BGR (tests/data/README.md)."""
    import numpy as np
    return np.ascontiguousarray(np.asarray(Image.open(DATA / "tos_faces.jpg"))[:, :, ::-1])


def text_document():
    """Five lines of text and a screen with some, as BGR (tests/data/README.md)."""
    import numpy as np
    return np.ascontiguousarray(np.asarray(Image.open(DATA / "text_document.png")
                                           .convert("RGB"))[:, :, ::-1])


def test_text_detection_boxes_each_line_of_a_document(face_models, monkeypatch):
    use_config(monkeypatch, face_models)
    found = sorted(bb.face_finder(bb.TEXT_MODEL)(text_document()))
    # Each line, the small print (10 px high) too, and the screen's
    lines = [(58, 339, 117, 16), (58, 291, 331, 19), (59, 159, 344, 27), (60, 47, 258, 41),
             (60, 233, 333, 22), (830, 426, 226, 36)]
    assert len(found) == len(lines)
    for a, b in zip(found, sorted(lines)):
        assert near(a, b, 4), (a, b)
    assert len(bb.face_finder(bb.TEXT_MODEL, 0.995)(text_document())) < len(lines)  # fewer so sure


def test_object_detection_finds_the_kinds_chosen_and_no_others(face_models, monkeypatch):
    use_config(monkeypatch, face_models)
    found = sorted(bb.face_finder(bb.OBJECT_MODEL, kinds=("people",))(tos_frame()))
    # The two people, head to the frame's bottom edge
    people = [(298, 45, 292, 489), (635, 65, 277, 469)]
    assert len(found) == len(people)
    for a, b in zip(found, people):
        assert near(a, b, 4), (a, b)
    assert bb.face_finder(bb.OBJECT_MODEL, kinds=("vehicles", "screens"))(tos_frame()) == []


def test_plate_detection_finds_each_plate_of_a_street(face_models, monkeypatch):
    import numpy as np
    use_config(monkeypatch, face_models)
    # A street with three number plates, as BGR (tests/data/README.md)
    street = np.ascontiguousarray(np.asarray(Image.open(DATA / "plates_street.jpg"))[:, :, ::-1])
    found = sorted(bb.face_finder(bb.PLATE_MODEL)(street))
    # The Danish plate in front, and two on cars down the street
    plates = [(76, 222, 33, 20), (681, 200, 24, 13), (774, 434, 86, 77)]
    assert len(found) == len(plates)
    for a, b in zip(found, plates):
        assert near(a, b, 4), (a, b)
    assert len(bb.face_finder(bb.PLATE_MODEL, 0.8)(street)) == 1  # only the one in front so sure


@pytest.mark.parametrize("name", [*bb.FACE_MODELS, bb.TEXT_MODEL, bb.OBJECT_MODEL])
def test_on_the_graphics_card_a_model_finds_what_it_finds_with_opencv(
        name, face_models, monkeypatch):
    pytest.importorskip("onnxruntime")
    use_config(monkeypatch, face_models)
    img, n = (text_document(), 6) if name == bb.TEXT_MODEL else (tos_frame(), 2)
    cpu = sorted(bb.face_finder(name)(img))
    # The graphics card's way, onnxruntime, here on the CPU
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "CPUExecutionProvider")
    notes = []
    card = sorted(bb.face_finder(name, gpu=True, say=notes.append)(img))
    assert len(cpu) == n and len(card) == n and notes == []
    for a, b in zip(cpu, card):
        assert near(a, b), (a, b)


def test_face_detection_goes_on_on_the_cpu_without_a_graphics_card(face_models, monkeypatch):
    use_config(monkeypatch, face_models)
    notes = []
    monkeypatch.setattr(bb, "gpu_runtime", lambda: None)  # blurbox[gpu] not installed
    assert len(bb.face_finder("YuNet", gpu=True, say=notes.append)(tos_frame())) == 2
    assert ("Mac" if sys.platform == "darwin" else "blurbox[gpu]") in notes[0]
    ort = pytest.importorskip("onnxruntime")
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")

    def fails(*a, **k):
        raise RuntimeError("no device")
    monkeypatch.setattr(ort, "InferenceSession", fails)
    assert len(bb.face_finder("YuNet", gpu=True, say=notes.append)(tos_frame())) == 2
    assert "no device" in notes[1] and "CPU" in notes[1]


def test_on_the_graphics_card_each_frame_size_has_its_own_session(face_models, monkeypatch):
    # DirectML runs fast only the input size a session first saw: YuNet's
    # look at a third of the frame, after the full one, was 5 times slower
    ort = pytest.importorskip("onnxruntime")
    use_config(monkeypatch, face_models)
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "CPUExecutionProvider")
    real, shapes = ort.InferenceSession, []

    class Session(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.seen = set()
            shapes.append(self.seen)

        def run(self, out, feed):
            self.seen.update(v.shape for v in feed.values())
            return super().run(out, feed)
    monkeypatch.setattr(ort, "InferenceSession", Session)
    find = bb.face_finder("YuNet-n", gpu=True)
    img = tos_frame()
    assert len(find(img)) == 2 and len(find(img)) == 2
    assert sorted(len(s) for s in shapes) == [1, 1]  # two sizes, a session each --------------------------------------------------------------

def test_merge_areas_covers_them_all_during_all_their_ranges():
    a = Area(10, 10, 20, 20, "pixelate", 8, [(3.0, 4.0), (0.0, 1.0)])
    b = Area(25, 5, 30, 10, "blur", 3, [(1.0, 2.0)])
    m = bb.merge_areas([a, b])
    assert (m.x, m.y, m.w, m.h, m.mode, m.strength, m.full) == (10, 5, 45, 25, "pixelate", 8, False)
    assert m.ranges == [(0.0, 2.0), (3.0, 4.0)]  # ranges that touch become one
    assert bb.merge_areas([a, Area(0, 0, 5, 5)]).ranges == []  # one always on: always on
    assert bb.merge_areas([a, Area(0, 0, 5, 5, full=True, ranges=[(5.0, 6.0)])]).full
    # Moving areas give a still area around their ways
    m = bb.merge_areas([moving(), Area(0, 0, 10, 10, "black")])
    assert (m.x, m.y, m.w, m.h, m.keys) == (0, 0, 260, 110, [])


def test_merging_with_an_area_not_drawn_yet_keeps_the_box_of_the_drawn_ones():
    # Select all, then Merge selected, with an area still to draw (0, 0, 0, 0)
    m = bb.merge_areas([Area(1000, 800, 100, 100), Area(0, 0, 0, 0, ranges=[(1.0, 2.0)])])
    assert (m.x, m.y, m.w, m.h) == (1000, 800, 100, 100) and m.ranges == []
    m = bb.merge_areas([Area(0, 0, 0, 0), Area(5, 5, 0, 0)])  # none drawn: still one area
    assert (m.w, m.h) == (5, 5)


def test_nearby_groups_join_areas_within_the_distance_of_the_group_quickly():
    import time
    areas = [Area(0, 0, 10, 10), Area(15, 0, 10, 10),  # 5 px apart
             Area(100, 100, 10, 10),  # far from all
             Area(35, 0, 10, 10),  # 10 px from the second
             Area(0, 0, 50, 50, full=True),  # whole frame: left out
             Area(5, 5, 0, 0)]  # not drawn yet: left out
    assert bb.nearby_groups(areas, 5) == [[0, 1]]
    assert bb.nearby_groups(areas, 10) == [[0, 1, 3]]
    assert bb.nearby_groups(areas, 4) == []
    assert bb.nearby_groups([Area(0, 0, 10, 10), Area(5, 5, 10, 10)], 0) == [[0, 1]]  # overlap
    # The third area is far from each of the first two, but near the
    # rectangle that covers both once they are merged
    a, b, c = Area(100, 100, 20, 20), Area(125, 125, 20, 20), Area(85, 150, 15, 15)
    assert bb.nearby_groups([a, c], 20) == [] and bb.nearby_groups([b, c], 20) == []
    assert bb.nearby_groups([a, b, c], 20) == [[0, 1, 2]]
    # Quick with hundreds of areas
    areas = [Area((i % 20) * 50, (i // 20) * 50, 30, 30) for i in range(400)]
    start = time.monotonic()
    assert bb.nearby_groups(areas, 10) == []  # 20 px apart
    assert bb.nearby_groups(areas, 20) == [list(range(400))]
    assert time.monotonic() - start < 2


def test_nearby_groups_never_make_a_rectangle_much_larger_than_their_pieces():
    bar, post = Area(0, 0, 100, 5), Area(0, 10, 5, 100)  # 5 px apart, at a right angle
    assert bb.nearby_groups([bar, post], 20) == []  # the rectangle around them: 11 times
    assert bb.nearby_groups([bar, Area(0, 10, 100, 5)], 20) == [[0, 1]]  # 3 times
    # The limit holds at every moment a merged area is on
    small = Area(0, 0, 10, 10, ranges=[(0.0, 1.0)])
    big = Area(15, 0, 30, 30, ranges=[(0.5, 3.0)])
    # Together they cover most of the rectangle, but from 0 to 0.5 s only the
    # small one is on, under a rectangle 13 times its size
    assert bb.nearby_groups([small, big], 20) == []
    assert bb.nearby_groups([Area(0, 0, 10, 10), big], 20) == []  # always on: alone before 0.5
    assert bb.nearby_groups([small, big], 20, max_growth=None) == [[0, 1]]


def test_nearby_groups_can_require_the_areas_to_be_on_together():
    a = Area(0, 0, 10, 10, ranges=[(0.0, 1.0)])
    b = Area(5, 0, 10, 10, ranges=[(1.0, 2.0)])  # touches the first in time
    c = Area(8, 0, 10, 10, ranges=[(5.0, 6.0)])  # overlaps in space, not in time
    d = Area(100, 100, 10, 10)
    assert bb.nearby_groups([a, b, c, d], 0) == [[0, 1, 2]]
    assert bb.nearby_groups([a, b, c, d], 0, same_time=True) == [[0, 1]]
    # An area always on is on together with every other: it joins the two
    assert bb.nearby_groups([a, c, Area(3, 3, 5, 5)], 0, same_time=True) == [[0, 1, 2]]
