"""The command line, blurbox find and blurbox render, with a fake model that
finds one box in every frame. Needs ffmpeg for the test videos."""

import json
import shutil
import sys
from pathlib import Path

import pytest

import blurbox as bb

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


def test_find_writes_a_project_the_gui_reads(video, asked):
    assert run("find", video) == 0
    _, areas, candidates = bb.read_project(video.parent / "clip.blurbox")
    assert len(areas) == 1 and areas[0].mode == "blur"
    assert areas[0].ranges == [pytest.approx((0.0, 2.75))]
    assert candidates[0].resolve() == video.resolve()
    assert [p for p, s in asked] == [bb.AI_PRESETS["Faces"]] * 6  # one frame every 0.5 s


def test_find_at_one_time_gives_always_on_areas(video, asked, tmp_path):
    out = tmp_path / "mine.json"
    assert run("find", video, "--at", "1.5", "--prompt", "cats", "--effect", "pixelate",
               "-o", out) == 0
    _, areas, _ = bb.read_project(out)
    assert areas[0].ranges == [] and areas[0].mode == "pixelate"
    assert [p for p, s in asked] == ["cats"]


def test_find_with_nothing_found_exits_3_and_writes_nothing(video, monkeypatch, capsys):
    monkeypatch.setattr(bb, "detect", lambda *a: [])
    assert run("find", video) == 3
    assert not (video.parent / "clip.blurbox").exists()
    assert "nothing" in capsys.readouterr().err.lower()


def test_find_refuses_to_overwrite_without_force(video, asked):
    out = video.parent / "clip.blurbox"
    out.write_text("mine", encoding="utf-8")
    assert run("find", video) == 1 and out.read_text(encoding="utf-8") == "mine"
    assert asked == []  # refused before asking the model
    assert run("find", video, "--force") == 0 and '"blurbox"' in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("args", [
    ["--every", "0"], ["--every", "-1"], ["--at", "99"], ["--at", "x"],
    ["--look-for", "cats"], ["--every", "1", "--at", "1"], ["--provider", "openai"],
    ["--provider", "other"], ["-o", "no_such_folder/p.json"]])
def test_bad_find_arguments_exit_2(video, asked, args, monkeypatch):
    monkeypatch.chdir(video.parent)  # where a relative -o would land
    assert run("find", video, *args) == 2
    assert asked == []


def test_a_video_to_render_needs_something_to_look_for(video):
    assert run("render", video) == 2


def test_cli_provider_switch_takes_its_own_url_and_key(video, asked):
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "OpenAI", "url": "https://api.openai.com/v1",
                         "model": "gpt-x", "key": "sk-o"})
    assert run("find", video, "--provider", "mistral", "--model", "pixtral") == 0
    s = asked[-1][1]
    assert (s["url"], s["model"], s["key"]) == ("https://api.mistral.ai/v1", "pixtral", "")
    assert run("find", video, "--force") == 0  # the saved provider, with its key
    s = asked[-1][1]
    assert (s["provider"], s["model"], s["key"]) == ("OpenAI", "gpt-x", "sk-o")
    assert run("find", video, "--force", "--provider", "ollama") == 0
    assert asked[-1][1]["model"] == bb.AI_DEFAULTS["model"]


def test_cli_provider_switch_takes_the_url_and_model_last_used_with_it(video, asked):
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "Other (OpenAI-compatible)",
                         "url": "http://127.0.0.1:3456/v1", "model": "haiku"})
    bb.save_ai_settings({**bb.load_ai_settings(), "provider": "OpenAI",
                         "url": "https://api.openai.com/v1", "model": "gpt-x"})
    assert run("find", video, "--provider", "other") == 0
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


@pytest.mark.parametrize("args", [
    ["--quality", "-1"], ["--quality", "64"], ["-o", "out"], ["-o", "out.avi"],
    ["-o", "no_such_folder/out.mp4"]])
def test_bad_render_arguments_exit_2_before_asking(video, asked, args, monkeypatch):
    monkeypatch.chdir(video.parent)  # where a relative -o would land
    assert run("render", video, "--look-for", "faces", *args) == 2
    assert asked == []


def test_a_failed_render_keeps_the_earlier_output(video, monkeypatch):
    out = video.parent / "out.mp4"
    out.write_bytes(b"earlier")

    def fails(cmd, *a, **k):
        Path(cmd[-1]).write_bytes(b"half")
        return 1, "boom"
    monkeypatch.setattr(bb, "run_ffmpeg", fails)
    assert run("render", video, "--look-for", "faces", "-o", out, "--force") == 1
    assert out.read_bytes() == b"earlier" and list(video.parent.glob("out*")) == [out]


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


def test_render_on_the_gpu(video, monkeypatch):
    cmds = []
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: "h264_nvenc")
    monkeypatch.setattr(bb, "run_ffmpeg", lambda cmd, *a, **k: cmds.append(cmd) or (1, "no"))
    assert run("find", video) == 0
    assert run("render", video.parent / "clip.blurbox", "--gpu") == 1
    assert cmds[0][cmds[0].index("-c:v") + 1] == "h264_nvenc"


def test_render_a_video_in_one_go(video, asked):
    out = video.parent / "out.mkv"
    assert run("render", video, "--look-for", "number-plates", "-o", out) == 0
    assert out.stat().st_size > 0 and not (video.parent / "clip.blurbox").exists()
    assert asked[0][0] == bb.AI_PRESETS["Number plates"]


def test_render_refuses_its_input_and_an_existing_output(video, asked):
    assert run("render", video, "--look-for", "faces", "-o", video, "--force") == 1
    out = video.parent / "out.mp4"
    out.write_bytes(b"mine")
    assert run("render", video, "--look-for", "faces", "-o", out) == 1
    assert out.read_bytes() == b"mine" and asked == []


def test_render_an_older_json_project(video):
    assert run("find", video) == 0
    old = (video.parent / "clip.blurbox").rename(video.parent / "clip_blurbox.json")
    assert run("render", old) == 0  # read as a project, not as a video to scan


def test_render_reports_a_missing_video(video, capsys):
    assert run("find", video) == 0
    video.rename(video.parent / "moved.mp4")
    assert run("render", video.parent / "clip.blurbox") == 1
    assert "clip.mp4" in capsys.readouterr().err


def test_ctrl_c_during_a_render_leaves_no_output(video, monkeypatch):
    out = video.parent / "out.mp4"

    def interrupted(cmd, *a, **k):
        Path(cmd[-1]).write_bytes(b"half")
        raise KeyboardInterrupt
    monkeypatch.setattr(bb, "run_ffmpeg", interrupted)
    assert run("render", video, "--look-for", "faces", "-o", out) == 130
    assert list(video.parent.glob("out*")) == []


def test_render_refuses_an_old_ffmpeg_before_asking(video, asked, monkeypatch, capsys):
    monkeypatch.setattr(bb, "ffmpeg_version", lambda: "ffmpeg version 6.1.1-3ubuntu5")
    assert run("render", video, "--look-for", "faces") == 1
    assert "ffmpeg 9" in capsys.readouterr().err and asked == []


def test_without_ffmpeg_the_cli_says_so(video, monkeypatch, capsys):
    monkeypatch.setattr(bb, "FFMPEG", None)
    assert run("find", video) == 1
    assert "ffmpeg" in capsys.readouterr().err


def test_main_sends_subcommands_to_the_cli(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["blurbox", "find", "--help"])
    monkeypatch.setattr(bb.tk, "Tk", lambda: pytest.fail("the GUI started"))
    with pytest.raises(SystemExit) as e:
        bb.main()
    assert e.value.code == 0 and "--look-for" in capsys.readouterr().out
