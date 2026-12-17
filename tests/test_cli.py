"""The command line, blurbox find and blurbox render, with a fake model that
finds one box in every frame. Needs ffmpeg for the test videos."""

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

import blurbox as bb
from blurbox import Area

pytestmark = pytest.mark.media


@pytest.fixture(autouse=True)
def asked(tmp_path, monkeypatch):
    """AI settings of the test's own, and the fake model; returns its calls."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    calls = []

    def fake(img, prompt, s):
        calls.append((prompt, s))
        return [(10, 10, 40, 40)]
    monkeypatch.setattr(bb, "detect", fake)
    return calls


@pytest.fixture
def video(media, tmp_path) -> Path:
    v = tmp_path / "clip.mp4"  # 3 s, 320x240, with sound
    shutil.copy(media["mp4"], v)
    return v


def run(*args) -> int:
    """The exit code of `blurbox <args>`, also when argparse exits."""
    try:
        return bb.cli([str(a) for a in args])
    except SystemExit as e:
        return e.code


def test_find_writes_a_project_the_gui_reads(video, asked, tmp_path):
    assert run("find", video) == 0
    _, areas, candidates = bb.read_project(video.parent / "clip.blurbox")
    assert len(areas) == 1 and areas[0].mode == "blur"
    assert areas[0].ranges == [pytest.approx((0.0, 3.0))]
    assert candidates[0].resolve() == video.resolve()
    assert [p for p, s in asked] == [bb.AI_PRESETS["Faces"]] * 6  # one frame every 0.5 s
    # At one time: areas always on
    out = tmp_path / "mine.json"
    assert run("find", video, "--at", "1.5", "--prompt", "cats", "--effect", "pixelate",
               "-o", out) == 0
    _, areas, _ = bb.read_project(out)
    assert areas[0].ranges == [] and areas[0].mode == "pixelate"
    assert [p for p, s in asked[6:]] == ["cats"]


def test_find_writes_nothing_over_a_file_or_when_nothing_is_found(video, asked, monkeypatch,
                                                                  capsys):
    out = video.parent / "clip.blurbox"
    out.write_text("mine", encoding="utf-8")
    assert run("find", video) == 1 and out.read_text(encoding="utf-8") == "mine"
    assert asked == []  # refused before asking the model
    assert run("find", video, "--force") == 0 and '"blurbox"' in out.read_text(encoding="utf-8")
    out.unlink()
    capsys.readouterr()  # only what the next run says
    monkeypatch.setattr(bb, "detect", lambda *a: [])
    assert run("find", video) == 3
    assert not out.exists()
    assert "nothing" in capsys.readouterr().err.lower()


def test_find_faces_on_this_pc_with_the_saved_choices_or_the_options(video, asked, monkeypatch,
                                                                     capsys):
    used, gpus = [], []

    def finder(name, score, gpu=False, say=None, kinds=()):
        used.append((name, score))
        gpus.append(gpu)
        return lambda bgr: [(100, 100, 40, 20)]
    monkeypatch.setattr(bb, "face_finder", finder)
    project = video.parent / "clip.blurbox"

    def area():
        [a] = bb.read_project(project)[1]
        return a.mode, (a.x, a.y, a.w, a.h)
    assert run("find", video, "--faces") == 0  # at first YuNet-n, with its own score
    assert used == [("YuNet-n", 0.65)] and asked == []
    assert area() == ("blur", (96, 98, 48, 24))  # 1.2 times as large, around its center
    # The choices AI > Face detection saved
    bb.save_settings({**bb.load_settings(), "face_model": "YOLOv9t-face", "face_effect": "black",
                      "face_box_size": 1.5, "face_scores": {"YOLOv9t-face": 0.4}})
    assert run("find", video, "--faces", "--force") == 0
    assert used[-1] == ("YOLOv9t-face", 0.4) and area() == ("black", (90, 95, 60, 30))
    # The options, which are not saved
    assert run("find", video, "--faces", "yunet-n", "--box-size", "2", "--least-score", "0.6",
               "--effect", "pixelate", "--force") == 0
    assert used[-1] == ("YuNet-n", 0.6) and area() == ("pixelate", (80, 90, 80, 40))
    assert run("find", video, "--faces", "yunet", "--force") == 0  # OpenCV's
    assert used[-1] == ("YuNet", 0.6)
    assert run("find", video, "--faces", "yolo", "--force") == 0
    assert used[-1] == ("YOLOv9t-face", 0.4) and not any(gpus)
    assert run("find", video, "--faces", "--gpu", "--force") == 0  # on the graphics card
    assert gpus[-1] is True
    assert bb.load_settings()["face_box_size"] == 1.5
    # Found and covered in one go
    assert run("render", video, "--faces") == 0
    assert (video.parent / "clip_covered.mp4").stat().st_size > 0
    monkeypatch.setattr(bb, "face_finder", lambda name, score, **_: lambda bgr: [])
    project.unlink()
    capsys.readouterr()
    assert run("find", video, "--faces") == 3 and not project.exists()
    assert "no face" in capsys.readouterr().err.lower()


def test_find_text_on_this_pc_with_the_saved_choices_or_the_options(video, asked, monkeypatch,
                                                                    capsys):
    used = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        used.append((name, score, gpu))
        return lambda bgr: [(100, 100, 40, 20)]
    monkeypatch.setattr(bb, "face_finder", finder)
    project = video.parent / "clip.blurbox"

    def area():
        [a] = bb.read_project(project)[1]
        return a.mode, (a.x, a.y, a.w, a.h)
    assert run("find", video, "--text") == 0  # at first blur, 1.2 times, 0.6
    assert used == [("PP-OCRv3", 0.6, False)] and asked == []
    assert area() == ("blur", (96, 98, 48, 24))
    # The choices AI > Text detection saved, not Face detection's
    bb.save_settings({**bb.load_settings(), "text_effect": "black", "text_box_size": 1.5,
                      "text_score": 0.4, "face_effect": "pixelate", "face_box_size": 2.0})
    assert run("find", video, "--text", "--force") == 0
    assert used[-1] == ("PP-OCRv3", 0.4, False) and area() == ("black", (90, 95, 60, 30))
    # The options
    assert run("find", video, "--text", "--box-size", "2", "--least-score", "0.5",
               "--effect", "pixelate", "--gpu", "--force") == 0
    assert used[-1] == ("PP-OCRv3", 0.5, True) and area() == ("pixelate", (80, 90, 80, 40))
    assert run("find", video, "--text", "--faces", "--force") == 2  # one or the other
    assert run("find", video, "--text", "--every", "1", "--force") == 2  # every frame already
    assert run("render", video, "--text") == 0  # found and covered in one go
    assert (video.parent / "clip_covered.mp4").stat().st_size > 0
    monkeypatch.setattr(bb, "face_finder", lambda name, score, **_: lambda bgr: [])
    project.unlink()
    capsys.readouterr()
    assert run("find", video, "--text") == 3 and not project.exists()
    assert "no text" in capsys.readouterr().err.lower()


def test_find_objects_of_the_kinds_chosen_with_the_saved_choices_or_the_options(
        video, asked, monkeypatch, capsys):
    used = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        used.append((name, score, gpu, kinds))
        return lambda bgr: [(100, 100, 40, 20)]
    monkeypatch.setattr(bb, "face_finder", finder)
    project = video.parent / "clip.blurbox"

    def area():
        [a] = bb.read_project(project)[1]
        return a.mode, (a.x, a.y, a.w, a.h)
    assert run("find", video, "--objects") == 0  # at first person, blur, 1.2 times, 0.35
    assert used == [("YOLOX", 0.35, False, ("person",))] and asked == []
    assert area() == ("blur", (96, 98, 48, 24))
    # The choices AI > Object detection saved, not Text detection's; blurbox
    # 0.5's groups stand for their kinds of object
    bb.save_settings({**bb.load_settings(), "object_kinds": ["screens", "vehicles"],
                      "object_effect": "black", "object_box_size": 1.5, "object_score": 0.4,
                      "text_effect": "pixelate", "text_box_size": 2.0})
    assert run("find", video, "--objects", "--force") == 0
    assert used[-1] == ("YOLOX", 0.4, False, ("car", "motorcycle", "bus", "truck", "tv",
                                              "laptop", "cell phone"))
    assert area() == ("black", (90, 95, 60, 30))
    # The options
    assert run("find", video, "--objects", "screens,people", "--box-size", "2",
               "--least-score", "0.5", "--effect", "pixelate", "--gpu", "--force") == 0
    assert used[-1] == ("YOLOX", 0.5, True, ("person", "tv", "laptop", "cell phone"))
    assert area() == ("pixelate", (80, 90, 80, 40))
    # Any of COCO's 80, with _ or a space in a name of two words, any case
    assert run("find", video, "--objects", "Cell_phone,dog,traffic light", "--force") == 0
    assert used[-1][3] == ("traffic light", "dog", "cell phone")
    assert run("find", video, "--objects", "people,cats", "--force") == 2  # no such kind
    assert run("find", video, "--objects", "--text", "--force") == 2  # one or the other
    assert run("find", video, "--objects", "--every", "1", "--force") == 2  # every frame already
    assert run("render", video, "--objects") == 0  # found and covered in one go
    assert (video.parent / "clip_covered.mp4").stat().st_size > 0
    monkeypatch.setattr(bb, "face_finder", lambda name, score, **_: lambda bgr: [])
    project.unlink()
    capsys.readouterr()
    assert run("find", video, "--objects") == 3 and not project.exists()
    assert "no object" in capsys.readouterr().err.lower()


def test_find_plates_on_the_cpu_with_the_saved_choices_or_the_options(video, asked, monkeypatch,
                                                                     capsys):
    used = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        used.append((name, score, gpu))
        return lambda bgr: [(100, 100, 40, 20)]
    monkeypatch.setattr(bb, "face_finder", finder)
    project = video.parent / "clip.blurbox"

    def area():
        [a] = bb.read_project(project)[1]
        return a.mode, (a.x, a.y, a.w, a.h)
    assert run("find", video, "--plates") == 0  # at first blur, 1.2 times, 0.4
    assert used == [("tinylens", 0.4, False)] and asked == []
    assert area() == ("blur", (96, 98, 48, 24))
    # The choices AI > Plate detection saved, not Text detection's
    bb.save_settings({**bb.load_settings(), "plate_effect": "black", "plate_box_size": 1.5,
                      "plate_score": 0.3, "text_effect": "pixelate", "text_box_size": 2.0})
    assert run("find", video, "--plates", "--force") == 0
    assert used[-1] == ("tinylens", 0.3, False) and area() == ("black", (90, 95, 60, 30))
    # The options
    assert run("find", video, "--plates", "--box-size", "2", "--least-score", "0.5",
               "--effect", "pixelate", "--force") == 0
    assert used[-1] == ("tinylens", 0.5, False) and area() == ("pixelate", (80, 90, 80, 40))
    capsys.readouterr()
    assert run("find", video, "--plates", "--gpu", "--force") == 2  # on the CPU only
    assert "CPU" in capsys.readouterr().err
    assert run("find", video, "--plates", "--text", "--force") == 2  # one or the other
    # The card encodes, if it can; the plates are found on the CPU all the same
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: None)
    assert run("render", video, "--plates", "--gpu") == 0
    assert used[-1] == ("tinylens", 0.3, False)
    assert (video.parent / "clip_covered.mp4").stat().st_size > 0
    monkeypatch.setattr(bb, "face_finder", lambda name, score, **_: lambda bgr: [])
    project.unlink()
    capsys.readouterr()
    assert run("find", video, "--plates") == 3 and not project.exists()
    assert "no plate" in capsys.readouterr().err.lower()


def test_bad_arguments_exit_2_before_asking(video, asked, monkeypatch):
    monkeypatch.chdir(video.parent)  # where a relative -o would land
    monkeypatch.setattr(bb, "face_finder", lambda *a: pytest.fail("looked for faces"))
    for args in [["--every", "0"], ["--every", "-1"], ["--at", "99"], ["--at", "x"],
                 ["--look-for", "cats"], ["--every", "1", "--at", "1"], ["--provider", "openai"],
                 ["--provider", "other"], ["-o", "no_such_folder/p.json"],
                 ["--faces", "dlib"], ["--faces", "--prompt", "cats"], ["--box-size", "2"],
                 ["--least-score", "0.5"], ["--faces", "--box-size", "0.9"],
                 ["--faces", "--box-size", "x"], ["--faces", "--least-score", "1"],
                 ["--faces", "--least-score", "0"], ["--faces", "--every", "1"],
                 ["--faces", "--at", "1"], ["--faces", "--model", "x"],
                 ["--faces", "--provider", "ollama"]]:
        assert run("find", video, *args) == 2, args
    assert run("render", video) == 2  # a video to render needs something to look for
    for args in [["--quality", "-1"], ["--quality", "64"], ["-o", "out"], ["-o", "out.avi"],
                 ["-o", "no_such_folder/out.mp4"]]:
        assert run("render", video, "--look-for", "faces", *args) == 2, args
    assert asked == []


def test_cli_provider_switch_takes_its_own_url_model_and_key(video, asked):
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "Other (OpenAI-compatible)",
                         "url": "http://127.0.0.1:3456/v1", "model": "haiku"})
    bb.save_ai_settings({**bb.load_ai_settings(), "provider": "OpenAI",
                         "url": "https://api.openai.com/v1", "model": "gpt-x", "key": "sk-o"})
    assert run("find", video, "--provider", "mistral", "--model", "pixtral") == 0
    s = asked[-1][1]
    assert (s["url"], s["model"], s["key"]) == ("https://api.mistral.ai/v1", "pixtral", "")
    assert run("find", video, "--force") == 0  # the saved provider, with its key
    s = asked[-1][1]
    assert (s["provider"], s["model"], s["key"]) == ("OpenAI", "gpt-x", "sk-o")
    assert run("find", video, "--force", "--provider", "ollama") == 0
    assert asked[-1][1]["model"] == bb.AI_DEFAULTS["model"]
    # The URL and model last used with it
    assert run("find", video, "--force", "--provider", "other") == 0
    s = asked[-1][1]
    assert (s["url"], s["model"]) == ("http://127.0.0.1:3456/v1", "haiku")


def test_cli_scans_with_the_saved_defaults(video, asked):
    bb.save_ai_settings({**bb.load_ai_settings(), "look_for": "Number plates", "step": "2",
                         "effect": "black"})
    assert run("find", video) == 0
    assert len(asked) == 2 and "plate" in asked[0][0].lower()  # 3 s, a frame every 2 s
    data = json.loads((video.parent / "clip.blurbox").read_text(encoding="utf-8"))
    assert {a["effect"] for a in data["areas"]} == {"black"}
    assert run("find", video, "--force", "--look-for", "faces", "--every", "1",
               "--effect", "blur") == 0
    assert len(asked) == 2 + 3 and "face" in asked[-1][0].lower()


def test_a_new_url_gets_no_saved_key(video, asked, capsys):
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "OpenAI", "url": "https://api.openai.com/v1",
                         "model": "gpt-x", "key": "sk-o"})
    assert run("find", video, "--url", "http://192.168.1.50:8000/v1", "--model", "llava") == 0
    assert asked[-1][1]["key"] == "" and "--key" in capsys.readouterr().err
    assert run("find", video, "--force", "--url", "http://192.168.1.50:8000/v1", "--key", "k2") == 0
    assert asked[-1][1]["key"] == "k2"
    assert run("find", video, "--force", "--url", "https://api.openai.com/v1/") == 0
    assert asked[-1][1]["key"] == "sk-o"  # the URL it was saved with


def test_a_failed_or_interrupted_render_keeps_the_earlier_output(video, monkeypatch):
    out = video.parent / "out.mp4"
    out.write_bytes(b"earlier")

    def fails(cmd, *a, **k):
        Path(cmd[-1]).write_bytes(b"half")
        return 1, "boom"
    monkeypatch.setattr(bb, "run_ffmpeg", fails)
    assert run("render", video, "--look-for", "faces", "-o", out, "--force") == 1
    assert out.read_bytes() == b"earlier" and list(video.parent.glob("out*")) == [out]
    out.unlink()

    def interrupted(cmd, *a, **k):  # Ctrl+C
        Path(cmd[-1]).write_bytes(b"half")
        raise KeyboardInterrupt
    monkeypatch.setattr(bb, "run_ffmpeg", interrupted)
    assert run("render", video, "--look-for", "faces", "-o", out) == 130
    assert list(video.parent.glob("out*")) == []


def test_render_a_project(video, monkeypatch, capsys):
    cmds, real = [], bb.run_ffmpeg
    monkeypatch.setattr(bb, "run_ffmpeg", lambda cmd, *a, **k: cmds.append(cmd) or real(cmd, *a, **k))
    assert run("find", video) == 0
    assert run("render", video.parent / "clip.blurbox", "--quality", "30") == 0
    out = video.parent / "clip_covered.mp4"
    assert out.stat().st_size > 0 and bb.probe(out).duration == pytest.approx(3, abs=0.1)
    assert cmds[0][cmds[0].index("-crf") + 1] == "30"
    err = capsys.readouterr().err
    assert "Rendering: 100%" in err and str(out) in err
    # An older .json project is read as a project, not as a video to scan
    old = (video.parent / "clip.blurbox").rename(video.parent / "clip_blurbox.json")
    assert run("render", old, "--force") == 0
    assert "Rendering: 100%" in capsys.readouterr().err
    video.rename(video.parent / "moved.mp4")
    assert run("render", old, "--force") == 1
    assert "clip.mp4" in capsys.readouterr().err  # the video it misses


def test_render_a_project_refuses_the_options_that_say_what_to_find(video, monkeypatch):
    monkeypatch.setattr(bb, "run_ffmpeg", lambda cmd, *a, **k: (Path(cmd[-1]).write_bytes(b"x"), (0, ""))[1])
    assert run("find", video) == 0
    project = video.parent / "clip.blurbox"
    for opt in (["--faces"], ["--look-for", "faces"], ["--prompt", "faces"], ["--text"],
                ["--objects"], ["--plates"], ["--effect", "black"], ["--box-size", 2],
                ["--least-score", 0.5], ["--every", 1], ["--at", 1], ["--provider", "other"],
                ["--url", "http://x/v1"], ["--model", "m"], ["--key", "k"]):
        assert run("render", project, *opt, "--force") == 2, opt
    assert run("render", project, "--force") == 0


def test_render_on_the_gpu(video, monkeypatch):
    cmds = []
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: "h264_nvenc")
    monkeypatch.setattr(bb, "run_ffmpeg", lambda cmd, *a, **k: cmds.append(cmd) or (1, "no"))
    assert run("find", video) == 0
    assert run("render", video.parent / "clip.blurbox", "--gpu") == 1
    assert cmds[0][cmds[0].index("-c:v") + 1] == "h264_nvenc"


def test_render_a_video_in_one_go_but_never_over_its_input_or_an_output(video, asked):
    assert run("render", video, "--look-for", "faces", "-o", video, "--force") == 1
    out = video.parent / "out.mp4"
    out.write_bytes(b"mine")
    assert run("render", video, "--look-for", "faces", "-o", out) == 1
    assert out.read_bytes() == b"mine" and asked == []
    out = video.parent / "out.mkv"
    assert run("render", video, "--look-for", "number-plates", "-o", out) == 0
    assert out.stat().st_size > 0 and not (video.parent / "clip.blurbox").exists()
    assert asked[0][0] == bb.AI_PRESETS["Number plates"]


def test_render_never_writes_its_temporary_file_over_the_video_or_a_file_of_yours(
        video, monkeypatch):
    seen = []
    monkeypatch.setattr(bb, "run_ffmpeg", lambda cmd, *a, **k: seen.append(cmd) or (1, "boom"))
    # The video is named like the temporary file of clip.mp4
    src = video.rename(video.parent / "clip.part.mp4")
    assert run("find", src, "-o", video.parent / "p.blurbox") == 0
    before = src.read_bytes()
    assert run("render", video.parent / "p.blurbox", "-o", video) == 1
    assert src.read_bytes() == before and seen == []
    # A file of yours with the temporary name is not overwritten without --force
    mine = video.parent / "out.part.mp4"
    mine.write_bytes(b"mine")
    assert run("render", video.parent / "p.blurbox", "-o", video.parent / "out.mp4") == 1
    assert mine.read_bytes() == b"mine" and seen == []


def test_the_cli_refuses_a_missing_or_old_ffmpeg_before_asking(video, asked, monkeypatch, capsys):
    with monkeypatch.context() as m:
        m.setattr(bb, "ffmpeg_version", lambda: "ffmpeg version 6.1.1-3ubuntu5")
        assert run("render", video, "--look-for", "faces") == 1
        assert "ffmpeg 9" in capsys.readouterr().err and asked == []
    monkeypatch.setattr(bb, "FFMPEG", None)
    assert run("find", video) == 1
    assert "ffmpeg" in capsys.readouterr().err


def test_face_stats_counts_the_areas_of_a_project_and_compares_two(video, tmp_path, capsys):
    spec = importlib.util.spec_from_file_location(
        "face_stats", Path(__file__).parents[1] / "tools" / "face_stats.py")
    fs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fs)
    still = Area(250, 150, 30, 30, "blur", ranges=[(1.0, 1.3)])  # on for less than 0.5 s
    old = [Area(10, 10, 230, 40, "blur", ranges=[(0.0, 2.75)],
                keys=[(0.0, 10, 10, 40, 40), (2.5, 200, 10, 40, 40)]),
           still,
           # 270 px in 0.1 s: handed from one face to another
           Area(10, 150, 290, 20, "blur", ranges=[(0.0, 1.2)],
                keys=[(0.0, 10, 150, 20, 20), (1.0, 10, 150, 20, 20), (1.1, 280, 150, 20, 20)])]
    new = [Area(10, 10, 236, 40, "blur", ranges=[(0.0, 2.75)],
                keys=[(0.0, 10, 10, 40, 40), (2.5, 206, 10, 40, 40)]),
           still,
           Area(10, 150, 20, 20, "blur", ranges=[(0.0, 1.2)],
                keys=[(0.0, 10, 150, 20, 20), (1.2, 10, 150, 20, 20)])]
    assert fs.stats(old) == (1, [(3, 1.0, 1.1, 270)])
    assert fs.stats(new) == (1, [])
    p1, p2, p3 = fs.pairs(old, new, 0.05)
    assert p1[:2] == (1, 1) and p1[2] == pytest.approx(6, abs=1)
    assert p2[:3] == (2, 2, 0)  # the still area, nearer than the moving one on as long
    assert p3[:3] == (3, 3, 270)
    paths = []
    for name, areas in (("old", old), ("new", new)):
        paths.append(tmp_path / f"{name}.blurbox")
        paths[-1].write_text(json.dumps(bb.project_data(video, paths[-1], areas, 18)),
                             encoding="utf-8")
    png = tmp_path / "differ.png"
    assert fs.main([str(p) for p in paths] + ["--png", str(png)]) == 0
    out = capsys.readouterr().out
    assert "3 areas, 1 shorter than 0.5 s, 1 jump" in out and "area 3 -> 3: 270 px" in out
    assert Image.open(png).size == (5 * 320, 240)  # 5 frames around where they differ most


def test_bench_detection_times_each_detection_on_the_cpu_and_the_card(video, tmp_path,
                                                                      monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location(
        "bench_detection", Path(__file__).parents[1] / "tools" / "bench_detection.py")
    bd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bd)
    used, fetched = [], []

    def finder(name, score, gpu=False, say=None, kinds=()):
        used.append((name, gpu, kinds))
        return lambda bgr: [(100, 100, 40, 20)] if name != "PP-OCRv3" else []
    monkeypatch.setattr(bb, "face_finder", finder)
    monkeypatch.setattr(bb, "face_model", fetched.append)  # no download in a test
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    out = tmp_path / "bench"
    assert bd.main([str(video), "--detect", "faces:yunet", "text", "objects:screens,people",
                    "--out", str(out)]) == 0
    # Each model fetched before the clock starts, then run on the CPU and on the card
    assert fetched == ["YuNet", "PP-OCRv3", "YOLOX"]
    assert used == [("YuNet", False, ()), ("YuNet", True, ()),
                    ("PP-OCRv3", False, ()), ("PP-OCRv3", True, ()),
                    ("YOLOX", False, ("person", "tv", "laptop", "cell phone")), ("YOLOX", True, ("person", "tv", "laptop", "cell phone"))]
    # The projects, for face_stats.py to compare; none where nothing was found
    assert sorted(p.name for p in out.iterdir()) == [
        "clip_faces_yunet_cpu.blurbox", "clip_faces_yunet_gpu.blurbox",
        "clip_objects_person_tv_laptop_cell_phone_cpu.blurbox",
        "clip_objects_person_tv_laptop_cell_phone_gpu.blurbox"]
    rows = capsys.readouterr().out.splitlines()
    assert rows[0].split() == ["video", "detection", "CPU", "s", "card", "s", "speed-up",
                               "areas", "CPU", "areas", "card"]
    assert rows[1].split()[:2] == ["clip.mp4", "faces:yunet"] and rows[1].split()[-2:] == ["1", "1"]
    assert rows[2].split()[:2] == ["clip.mp4", "text"] and rows[2].split()[-2:] == ["0", "0"]
    assert rows[3].split()[1] == "objects:person,tv,laptop,cell_phone"
    # Without a graphics card runtime: the CPU only
    monkeypatch.setattr(bb, "gpu_runtime", lambda: None)
    used.clear()
    assert bd.main([str(video), "--detect", "faces", "--out", str(out)]) == 0
    assert used == [("YuNet-n", False, ())]  # the face model AI > Face detection keeps
    assert capsys.readouterr().out.splitlines()[1].split()[-4:] == ["-", "-", "1", "-"]
    assert bd.table([("a.mp4", "text", 3.0, 1.5, 4, 4)])[1].split()[2:5] == ["3.0", "1.5", "2.0x"]
    # Plate detection on the CPU only, the card or not
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    used.clear()
    assert bd.main([str(video), "--detect", "plates", "--out", str(out)]) == 0
    assert used == [("tinylens", False, ())]
    row = capsys.readouterr().out.splitlines()[1].split()
    assert row[1] == "plates" and row[3:] == ["-", "-", "1", "-"]
    for bad in ("faces:foo", "text:people", "objects:cats", "plates:eu", "cars"):
        with pytest.raises(SystemExit) as e:
            bd.main([str(video), "--detect", bad, "--out", str(out)])
        assert e.value.code == 2


def test_main_sends_subcommands_to_the_cli(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["blurbox", "find", "--help"])
    monkeypatch.setattr(bb.tk, "Tk", lambda: pytest.fail("the GUI started"))
    with pytest.raises(SystemExit) as e:
        bb.main()
    out = capsys.readouterr().out
    assert e.value.code == 0 and "--look-for" in out and "--faces" in out


def test_remake_docs_runs_each_tool_and_says_what_changed(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location(
        "remake_docs", Path(__file__).parents[1] / "tools" / "remake_docs.py")
    rd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rd)
    monkeypatch.setattr(rd, "ROOT", tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "screenshot.png").write_bytes(b"same")
    ran = []

    def run(cmd, cwd, timeout, check):  # the real tools take minutes on a hidden desktop
        ran.append(cmd[1:])
        if "faces" in cmd:
            (tmp_path / "docs" / "face_detection.gif").write_bytes(b"new")
        if "text" in cmd:
            raise rd.subprocess.TimeoutExpired(cmd, timeout)
        return rd.subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(rd.subprocess, "run", run)
    assert rd.main(["--only", "screenshot", "faces", "text"]) == 1
    assert ran == [["tools/make_screenshot.py"], ["tools/make_detection_gif.py", "--detect", "faces"],
                   ["tools/make_detection_gif.py", "--detect", "text"]]
    out = capsys.readouterr().out
    assert "[2/3] faces" in out and "Changed: docs/face_detection.gif" in out
    assert "Failed: text" in out
    # All six by default, in order
    ran.clear()
    assert rd.main([]) == 1
    assert [r[-1] for r in ran] == ["tools/make_screenshot.py", "tools/make_drawing_gif.py",
                                    "faces", "text", "objects:people,vehicles", "plates"]
