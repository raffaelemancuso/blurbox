"""The GUI, driven through its methods and real Tk events: one test per
feature, walking through its behaviour. Needs a display (skipped without
one) and ffmpeg for the test video."""

import gc
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tkinter as tk
import _tkinter

import pytest

import blurbox as bb
from conftest import FPS

pytestmark = [pytest.mark.gui, pytest.mark.media]

TOL = 1.5 / FPS  # a seek or drag lands on a whole frame near its target


@pytest.fixture
def dialogs(monkeypatch):
    """Replace every dialog; tests set the answers and read what was shown."""
    state = {"errors": [], "save_as": None, "open": None, "discard": False, "yes": True}
    monkeypatch.setattr(bb.messagebox, "showerror", lambda title, msg: state["errors"].append(msg))
    monkeypatch.setattr(bb.messagebox, "showwarning", lambda *a: None)
    monkeypatch.setattr(bb.messagebox, "showinfo", lambda *a: None)
    monkeypatch.setattr(bb.messagebox, "askyesnocancel", lambda *a: state["discard"])
    monkeypatch.setattr(bb.messagebox, "askyesno", lambda *a, **k: state["yes"])
    monkeypatch.setattr(bb.filedialog, "asksaveasfilename", lambda **k: state["save_as"])
    monkeypatch.setattr(bb.filedialog, "askopenfilename", lambda **k: state["open"])
    return state


@pytest.fixture(autouse=True)
def free_closed_windows_here():
    """After each test, free its closed windows in the main thread. Python's
    cycle collector runs in whichever thread allocates, and with no main
    loop running (as in tests) tkinter cannot free a variable from another
    thread: a later test's worker thread would report an error."""
    yield
    gc.collect()


@pytest.fixture(autouse=True)
def no_model_list(request, monkeypatch):
    """AI > Settings asks its server for the models, in a thread. Unless a
    test brings the fake server, the answer is at once and asks no server:
    a request to a closed port takes about 2 s on Windows, and a thread that
    outlives its test can free a closed window's tkinter variables while no
    main loop runs, which tkinter reports as an error."""
    if "fake_api" not in request.fixturenames:
        monkeypatch.setattr(bb, "list_models", lambda s, timeout=10: [])


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    """Settings files of the test's own, never the user's."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))


@pytest.fixture(scope="session")
def tk_root():
    # One Tk interpreter for the whole run: creating many in one process
    # fails now and then on Windows ("Can't find a usable tk.tcl")
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"no display for Tk: {e}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(media, dialogs, tk_root):
    window = tk.Toplevel(tk_root)  # the app treats it as its root window
    # Far off-screen: a window that keeps drawing on a hidden desktop gets
    # killed by some security software, and none should show on a real one
    window.geometry("1100x850+-20000+-20000")
    a = bb.App(window, str(media["mp4"]))
    wait_frame(a)
    yield a
    a.saved = a._snapshot()  # nothing to save on close
    a.close()


def test_the_sidebar_shows_its_whole_width(tk_root):
    window = tk.Toplevel(tk_root)
    window.geometry("1280x860+-20000+-20000")
    window.update()  # on screen before blurbox fills it, as on Linux
    a = bb.App(window)
    pump(a, 0.3)
    try:
        assert a.side.container.winfo_width() >= a.side.winfo_reqwidth()
    finally:
        a.close()


def pump(app, seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        app.root.update()
        time.sleep(0.002)


def wait_frame(app, limit=10):
    end = time.time() + limit
    while app.shown_gen != app.gen and time.time() < end:
        app.root.update()
        time.sleep(0.002)
    pump(app)
    assert app.shown_gen == app.gen, "frame never arrived"


def key(app, keysym):
    app.canvas.focus_force()
    pump(app)
    app.canvas.event_generate(f"<{keysym}>")
    pump(app)


# Frame canvas helpers (points in video pixels)

def to_canvas(app, x, y):
    return round(app.offx + x * app.scale), round(app.offy + y * app.scale)


def drag(app, start, end):
    (a, b), (c, d) = to_canvas(app, *start), to_canvas(app, *end)
    app.canvas.event_generate("<ButtonPress-1>", x=a, y=b)
    app.canvas.event_generate("<B1-Motion>", x=c, y=d)
    app.canvas.event_generate("<ButtonRelease-1>", x=c, y=d)
    pump(app)


def hover(widget, x, y):
    widget.event_generate("<Motion>", x=x, y=y)
    widget.update()
    return widget.cget("cursor")


def rect(app, i=None):
    a = app.areas[app.cur if i is None else i]
    return a.x, a.y, a.w, a.h


# Timeline helpers (points in seconds)

BAND_Y = 20  # inside the row of the selected area's ranges
SAVED = [(1.0, 2.0), (2.5, 2.8)]


@pytest.fixture
def ranged(app):
    """One area with the ranges in SAVED (the test video lasts 3 s)."""
    app.new_area()
    app.set_rect(10, 10, 50, 50)
    for s, e in SAVED:
        app.start_text.set(str(s))
        app.end_text.set(str(e))
        app.add_range()
    pump(app)
    return app


def tl_drag(app, t0, t1, y=BAND_Y):
    tl = app.timeline
    x0, x1 = int(round(tl.x_of(t0))), int(round(tl.x_of(t1)))
    tl.event_generate("<ButtonPress-1>", x=x0, y=y)
    for i in range(1, 6):  # in steps, so it counts as a drag
        tl.event_generate("<B1-Motion>", x=x0 + (x1 - x0) * i // 5, y=y)
        pump(app, 0.01)
    tl.event_generate("<ButtonRelease-1>", x=x1, y=y)
    wait_frame(app)


def fields(app):
    return bb.parse_time(app.start_text.get()), bb.parse_time(app.end_text.get())


# Seeking --------------------------------------------------------------------

def test_seeking_lands_on_frame_times(app):
    assert app.frame.size == (320, 240) and app.shown_time == 0
    app.step(1, frame=True)
    wait_frame(app)
    assert app.pos.get() == pytest.approx(1 / FPS, abs=1e-6)
    app.seek(1.01)  # between two frames: snaps to the one shown
    wait_frame(app)
    assert app.pos.get() == pytest.approx(app.shown_time) == pytest.approx(31 / FPS)
    key(app, "Shift-Right")
    wait_frame(app)
    assert app.pos.get() == pytest.approx(32 / FPS)
    key(app, "Left")
    wait_frame(app)
    assert app.pos.get() == pytest.approx(2 / FPS)


# Areas ----------------------------------------------------------------------

def test_draw_select_and_move_areas(app):
    drag(app, (20, 20), (120, 80))  # no area yet: creates area 1
    assert len(app.areas) == 1 and rect(app) == pytest.approx((20, 20, 100, 60), abs=2)
    drag(app, (200, 150), (250, 200))  # empty space: redraws the selected area
    assert len(app.areas) == 1 and rect(app) == pytest.approx((200, 150, 50, 50), abs=2)
    app.new_area()
    drag(app, (20, 20), (100, 80))
    assert len(app.areas) == 2 and app.cur == 1
    drag(app, (220, 170), (230, 180))  # inside area 1: selects and moves it
    assert app.cur == 0 and rect(app, 0) == pytest.approx((210, 160, 50, 50), abs=3)
    assert rect(app, 1) == pytest.approx((20, 20, 80, 60), abs=2)


def test_a_click_on_the_frame_that_slips_a_pixel_keeps_the_selected_area(app):
    drag(app, (20, 20), (120, 80))
    x, y = to_canvas(app, 250, 200)  # empty space
    app.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    app.canvas.event_generate("<B1-Motion>", x=x + 1, y=y)  # a hand's slip, not a drag
    app.canvas.event_generate("<ButtonRelease-1>", x=x + 1, y=y)
    pump(app)
    assert rect(app) == pytest.approx((20, 20, 100, 60), abs=2)


def test_resize_and_cursor(app):
    app.new_area()
    app.set_rect(100, 60, 80, 60)
    pump(app)
    cursors = {(180, 120): "bottom_right_corner", (100, 60): "top_left_corner",
               (180, 90): "sb_h_double_arrow", (140, 60): "sb_v_double_arrow",
               (140, 90): "fleur", (250, 200): "crosshair"}
    for point, cursor in cursors.items():
        assert hover(app.canvas, *to_canvas(app, *point)) == cursor, point
    drag(app, (180, 120), (220, 150))  # bottom-right corner
    assert rect(app) == pytest.approx((100, 60, 120, 90), abs=2)
    drag(app, (100, 90), (60, 90))  # left edge: height untouched
    assert rect(app) == pytest.approx((60, 60, 160, 90), abs=2)
    drag(app, (220, 100), (0, 100))  # right edge past the left one: stops, no flip
    assert rect(app)[2] == bb.MIN_AREA_PX
    x = rect(app)[0] + 1
    drag(app, (x, 150), (x, 5000))  # bottom edge beyond the picture: the frame border
    assert rect(app)[1] + rect(app)[3] == app.info.height
    assert len(app.areas) == 1  # resizing never creates an area


def test_widgets_add_edit_and_delete_areas_in_a_list_that_scrolls(app):
    app.new_area()
    app.set_rect(10, 20, 30, 40)
    app.mode.set("pixelate")
    app.strength.set("7")
    a = app.areas[0]
    assert (a.x, a.y, a.w, a.h, a.mode, a.strength) == (10, 20, 30, 40, "pixelate", 7)
    app.strength.set("")  # half-typed: the last valid value stays
    assert a.strength == 7
    app.duplicate_area()
    assert len(app.areas) == 2 and (rect(app)[:2], app.areas[1].mode) == ((30, 40), "pixelate")
    app.delete_area()
    assert len(app.areas) == 1 and app.cur == 0
    app.new_area()
    app.new_area()  # area 2 still empty: stays selected, nothing added
    assert len(app.areas) == 2 and "not drawn yet" in app.status.get()
    app.full.set(True)  # a whole-frame area needs no drawing
    app.new_area()
    assert len(app.areas) == 3 and app.cur == 2
    app.areas = [bb.Area(0, 0, 10, 10, "blur", 3) for _ in range(30)]
    app._refresh_areas()
    pump(app)
    bars = [w for w in app.area_list.master.winfo_children()
            if w.winfo_class() == "TScrollbar"]
    assert len(bars) == 1 and bars[0].get()[1] < 1  # tied to the list, part of it shown


def test_whole_frame(app, dialogs):
    app.new_area()
    app.set_rect(100, 60, 80, 60)
    app.full.set(True)
    a = app.areas[0]
    assert a.clipped(320, 240) == (0, 0, 320, 240) and "whole frame" in app.area_list.get(0)
    assert all(str(b.cget("state")) == "disabled" for b in app.rect_boxes)
    pump(app)
    # no resize handles, and clicks go through it: a drag draws a new area
    assert hover(app.canvas, *to_canvas(app, 180, 120)) == "crosshair"
    drag(app, (20, 20), (60, 50))
    assert len(app.areas) == 2 and app.cur == 1 and not app.full.get()
    app.select_area(0)
    assert app.full.get()
    app.full.set(False)  # the rectangle comes back
    assert rect(app, 0) == (100, 60, 80, 60)
    app.full.set(True)
    app.delete_area()  # leaves the drawn area 2
    app.new_area()
    app.full.set(True)  # never drawn, yet renderable
    app.render().destroy()  # the Export window opens
    assert dialogs["errors"] == []


# Time ranges ----------------------------------------------------------------

def test_mark_keys_and_enter_add_a_range(app, dialogs):
    app.new_area()
    app.seek(0.5)
    wait_frame(app)
    key(app, "Key-i")
    app.seek(2.0)
    wait_frame(app)
    key(app, "Key-o")
    key(app, "Return")
    assert app.areas[0].ranges == [(0.5, 2.0)] and app.start_text.get() == ""
    for start, end in [("2", "1"), ("abc", "1")]:  # refused
        app.start_text.set(start)
        app.end_text.set(end)
        app.add_range()
    assert len(dialogs["errors"]) == 2
    app.start_text.set("2.5")
    app.end_text.set("500")  # clamped to the video's end
    app.add_range()
    assert app.areas[0].ranges == [(0.5, 2.0), (2.5, app.info.duration)]


def test_range_edit_update_and_cancel(ranged):
    assert not ranged.cancel_edit_btn.winfo_ismapped()
    ranged.edit_range(0)
    pump(ranged)
    assert ranged.add_btn.cget("text") == "Update range" and ranged.cancel_edit_btn.winfo_ismapped()
    ranged.end_text.set("2.2")
    ranged.cancel_edit_btn.invoke()  # discards, and clears the fields
    pump(ranged)
    assert ranged.areas[0].ranges == SAVED and ranged.start_text.get() == ""
    assert not ranged.cancel_edit_btn.winfo_ismapped()
    ranged.edit_range(1)
    key(ranged, "Escape")  # Esc cancels too
    assert ranged.editing is None
    ranged.edit_range(0)
    ranged.end_text.set("2.2")
    ranged.add_btn.invoke()  # Update range
    assert ranged.areas[0].ranges == [(1.0, 2.2), (2.5, 2.8)] and ranged.editing is None


def test_double_click_on_timeline_edits_the_range_and_a_drag_outside_edit_mode_seeks(ranged):
    tl = ranged.timeline
    for t, index in [(1.5, 0), (2.65, 1), (0.4, None)]:
        ranged.cancel_edit()
        x = int(round(tl.x_of(t)))
        for _ in range(2):  # a real double-click: Tk sees two quick presses
            tl.event_generate("<ButtonPress-1>", x=x, y=BAND_Y)
            tl.event_generate("<ButtonRelease-1>", x=x, y=BAND_Y)
        pump(ranged)
        assert ranged.editing == index, t
    assert ranged.areas[0].ranges == SAVED
    for t in (1.0, 1.5):  # an edge and a middle: normal cursor
        assert hover(tl, int(round(tl.x_of(t))), BAND_Y) == ""
    tl_drag(ranged, 1.5, 1.2)
    assert ranged.areas[0].ranges == SAVED and ranged.pos.get() == pytest.approx(1.2, abs=TOL)


def test_drag_in_edit_mode_changes_start_end_within_the_video(ranged):
    ranged.edit_range(0)
    pump(ranged)
    tl_drag(ranged, 1.5, -5)  # moved far left: stops at 0
    assert fields(ranged) == pytest.approx((0.0, 1.0), abs=1e-3)
    tl_drag(ranged, 1.0, -5)  # end edge past the start: one frame long
    s, e = fields(ranged)
    assert e - s == pytest.approx(1 / FPS, abs=1e-3)
    ranged.cancel_edit()  # discards the drags
    assert ranged.areas[0].ranges == SAVED
    ranged.edit_range(0)
    pump(ranged)
    tl = ranged.timeline
    assert hover(tl, int(round(tl.x_of(2.0))), BAND_Y) == "sb_h_double_arrow"
    assert hover(tl, int(round(tl.x_of(2.65))), BAND_Y) == ""  # not the edited range
    tl_drag(ranged, 2.0, 2.3)  # end edge
    s, e = fields(ranged)
    assert s == 1.0 and e == pytest.approx(2.3, abs=TOL)
    assert ranged.pos.get() == pytest.approx(e, abs=TOL)  # the video followed the edge
    assert ranged.areas[0].ranges == SAVED  # not applied yet
    tl_drag(ranged, 1.5, 1.2)  # middle: moves it keeping its length
    s2, e2 = fields(ranged)
    assert e2 - s2 == pytest.approx(e - s, abs=1e-3)
    tl_drag(ranged, 2.65, 2.2)  # the other range: just seeks
    assert fields(ranged) == (s2, e2)
    ranged.add_range()  # Update range applies it
    assert ranged.areas[0].ranges[0] == (s2, e2)


# Look -----------------------------------------------------------------------

def test_theme_switch_and_the_progress_of_a_job(app):
    for dark in (not app.dark.get(), app.dark.get()):
        app.dark.set(dark)  # the menu's "Dark theme" and the toolbar button
        pump(app)
        assert app.style.theme.name == bb.THEMES[dark]
        # the hand-drawn canvases follow; the video's surround stays dark
        assert app.timeline.cget("background") == app.style.colors.bg
        assert app.canvas.cget("background") == bb.VIDEO_BG
    assert not app.progress.winfo_ismapped()  # progress and Cancel: only while a job runs
    app.status.set("Asking m about 239 frames…")
    app._set_busy(True)
    app._show_progress(10)
    assert app.status.get() == "Asking m about 239 frames…"  # too early to tell
    app.job_t0 -= 10  # 10 s spent for a quarter
    app._show_progress(25)
    assert app.status.get() == "Asking m about 239 frames… 25%, about 30 s left"
    assert app.progress["value"] == 25
    app.scan_cancel = bb.threading.Event()
    app.scan_cancel.set()
    app.status.set("Cancelling…")
    app._show_progress(50)
    assert app.status.get() == "Cancelling…"
    app.scan_cancel = None
    pump(app)
    assert app.progress.winfo_ismapped() and app.cancel_btn.winfo_ismapped()
    app._set_busy(False)
    pump(app)
    assert not app.progress.winfo_ismapped() and not app.cancel_btn.winfo_ismapped()


# ffmpeg window --------------------------------------------------------------

def test_ffmpeg_window(app):
    app.new_area()  # not drawn yet
    app.show_ffmpeg()
    win = app.ffmpeg_window
    assert "Not ready: Area 1 has not been drawn" in win.text.get("1.0", "end")
    assert str(win.copy_btn.cget("state")) == "disabled"
    app.set_rect(10, 10, 50, 50)
    app.show_ffmpeg()  # brings the same window forward, refreshed
    text = win.text.get("1.0", "end")
    assert bb.ffmpeg_version() in text
    cmd, _ = app.render_command(app.default_output(".mp4"))
    assert win.command == bb.shell_command(cmd) and win.command in text
    win.suffix.set(".webm")
    win.refresh()
    assert "libvpx-vp9" in win.command
    win.copy()
    assert app.root.clipboard_get() == win.command
    win.destroy()


# Projects -------------------------------------------------------------------

def test_project_roundtrip(app, dialogs, tmp_path, media, monkeypatch):
    seen = {}
    monkeypatch.setattr(bb.filedialog, "asksaveasfilename",
                        lambda **k: seen.update(k) or dialogs["save_as"])
    app.save_project(ask=True)  # cancelled
    assert seen["initialfile"] == f"{app.video.stem}.blurbox"
    assert seen["defaultextension"] == ".blurbox"
    app.new_area()
    app.set_rect(10, 20, 100, 50)
    app.mode.set("blur")
    app.start_text.set("0.5")
    app.end_text.set("1.5")
    app.add_range()
    app.full.set(False)
    app.new_area()
    app.full.set(True)
    app.crf.set("22")
    app.seek(1.0)
    wait_frame(app)
    assert app._dirty()
    project = tmp_path / "p.json"
    dialogs["save_as"] = str(project)
    assert app.save_project() and not app._dirty()
    data = json.loads(project.read_text(encoding="utf-8"))
    assert data["crf"] == 22 and data["position"] == 1.0
    app.open_video(str(media["mp4"]))  # start over, then reload
    app.open_project(str(project))
    wait_frame(app)
    assert [a.to_json() for a in app.areas] == data["areas"]
    assert app.crf.get() == "22" and app.pos.get() == pytest.approx(1.0) and not app._dirty()
    bad = tmp_path / "old.json"  # a file without areas
    bad.write_text(json.dumps({"app": "blurbox", "area": {"x": 1}}), encoding="utf-8")
    app.open_project(str(bad))
    assert dialogs["errors"] == ["Not a blurbox project file."]


def test_project_finds_the_video_next_to_it(app, dialogs, tmp_path, media):
    folder = tmp_path / "a"
    folder.mkdir()
    shutil.copy(media["mp4"], folder / "clip.mp4")
    app.open_video(str(folder / "clip.mp4"))
    app.new_area()
    app.set_rect(1, 2, 30, 40)
    dialogs["save_as"] = str(folder / "p.json")
    app.save_project()
    # A copy elsewhere (the app holds the original open, so Windows would
    # refuse a rename) must use the video next to it, not the original
    moved = tmp_path / "b"
    shutil.copytree(folder, moved)
    app.open_project(str(moved / "p.json"))
    wait_frame(app)
    assert app.video == moved / "clip.mp4" and not dialogs["errors"]


def test_unsaved_changes_are_asked_about_before_they_are_lost(app, dialogs, tmp_path, media):
    app.new_area()
    app.set_rect(1, 2, 30, 40)
    dialogs["discard"] = None  # Cancel
    assert not app._confirm_discard()
    app._drop(Drop(media["mkv"]))  # dropping a video asks too
    assert app.video == media["mp4"]
    dialogs["discard"] = True  # Save
    dialogs["save_as"] = str(tmp_path / "p.json")
    assert app._confirm_discard() and (tmp_path / "p.json").exists()
    app.set_rect(10, 10, 20, 20)  # unsaved again
    dialogs["discard"] = False  # Don't save
    assert app._confirm_discard()
    app._drop(Drop(media["mkv"]))
    assert app.video == media["mkv"]


def test_render_reports_what_stops_it(app, dialogs, monkeypatch, tmp_path):
    app.new_area()
    assert app.render() is None  # no Export window
    assert dialogs["errors"] == ["Area 1 has not been drawn: draw or delete it."]
    app.full.set(True)
    # A process that cannot start: the window must not stay "Exporting…"
    def cannot_start(*a, **k):
        raise OSError(206, "The filename or extension is too long")
    monkeypatch.setattr(bb, "run_ffmpeg", cannot_start)
    w = app.render()
    w.out.set(str(tmp_path / "out.mp4"))
    w._export()
    end = time.time() + 5
    while app.working and time.time() < end:
        pump(app)
    assert not app.working and str(app.render_btn.cget("state")) == "normal"
    assert any("too long" in e for e in dialogs["errors"])
    monkeypatch.setattr(bb, "ffmpeg_version", lambda: "ffmpeg version 6.1.1-3ubuntu5")
    assert app.render() is None
    assert not app.working and "ffmpeg 9" in dialogs["errors"][-1]


def test_export_opens_a_window_with_every_option_and_writes_the_video(app, dialogs, tmp_path):
    app.new_area()
    app.full.set(True)
    # The toolbar has Export… where GPU, Quality and Render… were
    texts = {c.cget("text") for c in app.render_btn.master.winfo_children() if "text" in c.configure()}
    assert "Export…" in texts and not texts & {"GPU", "Quality", "Render…"}
    w = app.render()
    assert isinstance(w, bb.ExportWindow) and w.title() == "Export"
    assert w.out.get() == str(app.default_output())
    assert w.crf_box.cget("textvariable") == str(app.crf)
    assert w.gpu_box.cget("variable") == str(app.gpu)
    # What the file chosen converts or leaves out shows as it changes
    w.out.set(str(tmp_path / "out.webm"))
    pump(app)
    assert "VP9" in w.notes.cget("text")
    # Browse… asks where, starting from the file in the box
    dialogs["save_as"] = str(tmp_path / "chosen.mkv")
    w._browse()
    assert w.out.get() == str(tmp_path / "chosen.mkv")
    # Never over the input video, nor with a quality that is not a number
    w.out.set(str(app.video))
    w._export()
    assert "other than the input" in dialogs["errors"][-1] and w.winfo_exists()
    w.out.set(str(tmp_path / "out.mp4"))
    app.crf.set("x")
    w._export()
    assert "whole number" in dialogs["errors"][-1] and not app.working
    # A file that exists is replaced only if you say so
    app.crf.set("30")
    (tmp_path / "out.mp4").write_bytes(b"old")
    dialogs["yes"] = False
    w._export()
    assert not app.working and (tmp_path / "out.mp4").read_bytes() == b"old"
    dialogs["yes"] = True
    w._export()
    assert app.working and not w.winfo_exists() and "Exporting" in app.status.get()
    end = time.time() + 30
    while app.working and time.time() < end:
        pump(app)
    assert not app.working and (tmp_path / "out.mp4").stat().st_size > 1000


def test_a_project_dropped_or_given_at_start_opens_as_a_project(app, dialogs, tk_root,
                                                                tmp_path, media):
    app.new_area()
    app.full.set(True)
    dialogs["save_as"] = str(tmp_path / "p.blurbox")
    assert app.save_project(ask=True)
    app.open_video(str(media["mkv"]))
    app._drop(Drop(tmp_path / "p.blurbox"))
    assert app.project == tmp_path / "p.blurbox" and len(app.areas) == 1
    # Given at start: what a double click on a .blurbox file does
    window = tk.Toplevel(tk_root)
    window.geometry("1100x850+-20000+-20000")
    other = bb.App(window, str(tmp_path / "p.blurbox"))
    try:
        assert other.project == tmp_path / "p.blurbox" and len(other.areas) == 1
    finally:
        other.saved = other._snapshot()
        other.close()


def test_the_gpu_switch_is_remembered_and_used(app, monkeypatch, tmp_path):
    monkeypatch.setattr(bb, "gpu_encoder", lambda family, pix: "h264_nvenc")
    app.new_area()
    app.full.set(True)
    app.gpu.set(True)
    cmd, _ = app.render_command(tmp_path / "out.mp4")
    assert cmd[cmd.index("-c:v") + 1] == "h264_nvenc"
    assert bb.load_settings()["gpu"] is True
    app.gpu.set(False)
    assert bb.load_settings()["gpu"] is False


def drawn(app) -> tuple[list[str], int, int]:
    """The labels on the frame, and how many yellow and red outlines."""
    items = app.canvas.find_withtag("rect")
    texts = sorted(app.canvas.itemcget(i, "text") for i in items if app.canvas.type(i) == "text")
    rects = [app.canvas.itemcget(i, "outline") for i in items if app.canvas.type(i) == "rectangle"]
    return texts, rects.count("#ffd000"), rects.count("#ff3030")


def test_numbers_off_and_outlines_off_keep_the_selected_area_shown(app):
    for x, ranges in [(10, []), (100, [(2.5, 2.9)]), (200, [(2.5, 2.9)])]:
        app.new_area()
        app.set_rect(x, 100, 40, 40)
        app.areas[-1].ranges = ranges  # the last two are off at the start
    app.select_area(2)
    app.draw_areas()
    assert drawn(app) == (["1", "2 off", "3 off"], 2, 1)
    assert app._area_at(110, 110) == 1
    app.numbers.set(False)
    # Only the areas on now, without numbers; the selected area stays, off
    # or not: it is the one being edited
    assert drawn(app) == ([], 1, 1)
    assert app._area_at(110, 110) is None  # hidden: a click there is a click on the frame
    assert app._area_at(210, 110) == 2
    assert bb.load_settings()["numbers"] is False
    app.numbers.set(True)
    assert drawn(app) == (["1", "2 off", "3 off"], 2, 1)
    assert bb.load_settings()["numbers"] is True
    for a in app.areas:
        a.ranges = []  # all on
    app.draw_areas()
    assert drawn(app) == (["1", "2", "3"], 2, 1)
    key(app, "Key-l")
    assert app.outlines.get() is False
    # Only the effect, and the selected area's red outline and number
    assert drawn(app) == (["3"], 0, 1)
    assert app._area_at(110, 110) == 1  # still there to click on
    assert bb.load_settings()["outlines"] is False
    app.outlines.set(True)
    assert drawn(app) == (["1", "2", "3"], 2, 1)
    assert bb.load_settings()["outlines"] is True


def test_a_moving_area_is_shown_and_edited_where_it_is_now(app):
    app.areas.append(bb.Area(mode="black", ranges=[(0.0, 3.0)],
                             keys=[(0.0, 10, 10, 40, 40), (2.0, 210, 110, 40, 40)]))
    app._refresh_areas()
    app.select_area(0)
    app.seek(1.0)
    wait_frame(app)
    assert app._area_at(120, 70) == 0 and app._area_at(20, 20) is None
    assert [app.rect_vars[k].get() for k in "xywh"] == ["110", "60", "40", "40"]
    drag(app, (120, 70), (140, 70))
    assert [k[0] for k in app.areas[0].keys] == [0.0, pytest.approx(1.0, abs=0.05), 2.0]
    assert app.areas[0].rect_at(1.0) == (130, 60, 40, 40)
    assert app.areas[0].rect_at(2.0) == (210, 110, 40, 40)  # the other keys stay
    app.mode.set("blur")  # not a move: no new key
    assert len(app.areas[0].keys) == 3
    app.seek(2.0)
    wait_frame(app)
    assert [app.rect_vars[k].get() for k in "xywh"] == ["210", "110", "40", "40"]


def test_each_time_range_of_an_area_is_placed_on_its_own(app):
    app.areas.append(bb.Area(10, 10, 40, 40, "blur", ranges=[(0.0, 1.0), (2.0, 2.9)]))
    app._refresh_areas()
    app.select_area(0)

    def pick(j):  # click range j in the list: the frame goes to its start
        app.range_list.selection_clear(0, "end")
        app.range_list.selection_set(j)
        app._range_selected(None)
        wait_frame(app)
        return [int(app.rect_vars[k].get()) for k in "xywh"]

    pick(1)
    drag(app, (30, 30), (130, 80))  # moves the range shown, only
    a = app.areas[0]
    assert a.rect_at(2.5) == (110, 60, 40, 40) and a.rect_at(0.5) == (10, 10, 40, 40)
    # Each range says where it is, and stays selected as it moves
    assert app.range_list.get(1).endswith("40×40 at 110,60")
    assert app.range_list.curselection() == (1,)
    assert pick(0) == [10, 10, 40, 40] and pick(1) == [110, 60, 40, 40]
    app.start_text.set("1.2")
    app.end_text.set("1.5")
    app.add_range()  # a new range starts where the nearest one is
    assert a.rect_at(1.3) == (10, 10, 40, 40)
    assert app.range_list.get(1).endswith("40×40 at 10,10")
    bars = [w for w in app.range_list.master.winfo_children() if w.winfo_class() == "TScrollbar"]
    assert bars and app.range_list.cget("yscrollcommand")
    # Time ranges come before the position and effect they hold
    side = app.range_list
    while "Time ranges" not in (titles := [w.cget("text") for w in side.pack_slaves()
                                           if w.winfo_class() == "TLabel"]):
        side = side.master
    assert titles.index("Time ranges") < titles.index("Selected area")


# Zoom and pan ---------------------------------------------------------------

def under(app, x, y):
    """The video point under canvas point x, y."""
    return (x - app.offx) / app.scale, (y - app.offy) / app.scale


def wheel(app, x, y, notches):
    app.canvas.event_generate("<MouseWheel>", x=x, y=y, delta=120 * notches)
    pump(app)


def pan(app, button, start, end):
    (a, b), (c, d) = start, end
    app.canvas.event_generate(f"<ButtonPress-{button}>", x=a, y=b)
    app.canvas.event_generate(f"<B{button}-Motion>", x=c, y=d)
    app.canvas.event_generate(f"<ButtonRelease-{button}>", x=c, y=d)
    pump(app)


def test_zoom_around_the_pointer(app):
    fit = app.scale
    assert app.zoom is None and app.zoom_text.get() == f"{fit * 100:.0f}%"
    x, y = to_canvas(app, 80, 60)
    # Far enough that the frame overflows a window of any shape: one narrowed by a
    # small screen has bands above and below, and nearer the frame sticks to its edge
    wheel(app, x, y, 6)
    assert app.scale == pytest.approx(fit * bb.ZOOM_STEP ** 6)
    assert under(app, x, y) == pytest.approx((80, 60), abs=0.5)  # stayed under the pointer
    assert "right or middle button" in app.status.get()
    # Only the part in view is scaled, not the whole enlarged frame
    assert app.photo.width() <= app.canvas.winfo_width()
    assert app.photo.height() <= app.canvas.winfo_height()
    drag(app, (70, 50), (90, 70))  # areas are still drawn in video pixels
    assert rect(app) == pytest.approx((70, 50, 20, 20), abs=1)
    wheel(app, x, y, -20)  # the 320×240 video is smaller than the window: down to 100%
    assert app.scale == 1.0
    key(app, "Key-0")
    assert app.zoom is None and app.scale == pytest.approx(fit)
    key(app, "Key-1")
    assert app.scale == 1.0
    key(app, "Key-plus")
    assert app.scale == pytest.approx(bb.ZOOM_STEP)
    wheel(app, x, y, 40)
    assert app.scale == bb.MAX_ZOOM_PX


def test_pan_with_the_right_or_middle_button(app):
    app.zoom_to(4.0)  # 1280×960 px: bigger than the canvas both ways
    pump(app)
    x, y = app.canvas.winfo_width() // 2, app.canvas.winfo_height() // 2
    for button in (3, 2):
        point = under(app, x, y)
        pan(app, button, (x, y), (x + 40, y + 30))
        assert under(app, x + 40, y + 30) == pytest.approx(point)  # the frame followed
    assert app.areas == []  # panning draws nothing
    pan(app, 3, (x, y), (x + 5000, y + 5000))  # far past the top-left corner: stops there
    assert (app.offx, app.offy) == (0, 0)
    pan(app, 3, (x, y), (x - 10, y - 10))  # and moves back at once
    assert (app.offx, app.offy) == (-10, -10)
    key(app, "Key-0")
    pan(app, 3, (x, y), (x + 40, y + 30))  # the whole frame is in view: nothing to pan
    centre = app.canvas.winfo_width() / 2, app.canvas.winfo_height() / 2
    assert app.zoom is None and under(app, *centre) == pytest.approx((160, 120))


# AI prefill -----------------------------------------------------------------

def scan(app, monkeypatch, fake, step):
    """Run a scan with `fake` in place of the model and wait for its end."""
    monkeypatch.setattr(bb, "detect", fake)
    app.start_scan("faces", dict(bb.AI_DEFAULTS), step, "blur")
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert app.scan_cancel is None, "scan never ended"


def test_scan_adds_areas_with_ranges_or_always_on_for_the_current_frame(app, monkeypatch):
    calls = []

    def fake(img, prompt, s):
        calls.append(img.size)
        return [(10, 10, 40, 40)]
    scan(app, monkeypatch, fake, 1.0)
    assert calls == [(app.info.width, app.info.height)] * 3  # samples at 0, 1, 2 s
    a = app.areas[-1]
    assert a.mode == "blur" and a.ranges == [(0.0, 3.0)]  # seen in the last frame: to the end
    assert a.x <= 10 and a.y <= 10 and a.w >= 40 and a.h >= 40
    assert app.cur == 0 and "1 area" in app.status.get()
    scan(app, monkeypatch, lambda img, p, s: [(10, 10, 40, 40), (200, 100, 30, 30)], None)
    assert len(app.areas) == 3 and all(a.ranges == [] for a in app.areas[1:])


def test_a_scan_that_ends_leaves_the_area_being_edited_selected(app, monkeypatch):
    add_areas(app, [10, 40])
    app.select_area(0)  # its Start and End being typed while the scan runs
    scan(app, monkeypatch, lambda img, p, s: [(200, 100, 30, 30)], None)
    assert len(app.areas) == 3 and app.cur == 0 and app.area_list.curselection() == (0,)
    assert app.area_list.size() == 3


def test_scan_error_and_cancel_add_nothing(app, dialogs, monkeypatch):
    def boom(img, p, s):
        raise RuntimeError("bad key")
    scan(app, monkeypatch, boom, 1.0)
    assert app.areas == [] and "bad key" in dialogs["errors"][-1]

    def slow(img, p, s):
        time.sleep(0.3)
        return [(10, 10, 40, 40)]
    monkeypatch.setattr(bb, "detect", slow)
    app.start_scan("faces", dict(bb.AI_DEFAULTS), 0.5, "blur")
    pump(app, 0.2)
    app.cancel()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert app.areas == [] and "Cancelled" in app.status.get()


def test_scan_shows_each_frames_boxes_as_they_come(app, monkeypatch):
    import threading
    release, calls = threading.Event(), []

    def fake(img, prompt, s):  # the first frame answers, the next waits
        calls.append(1)
        if len(calls) > 1:
            release.wait(20)
        return [(10, 10, 40, 40)]
    monkeypatch.setattr(bb, "detect", fake)
    app.seek(0.0)
    wait_frame(app)
    app.start_scan("faces", {**bb.AI_DEFAULTS, "workers": "1"}, 1.0, "pixelate")
    end = time.time() + 10
    while not app.canvas.find_withtag("scanbox") and time.time() < end:
        pump(app)
    assert app.canvas.find_withtag("scanbox")  # on the frame, before the scan ends
    assert [(a.mode, r) for a, r in app._active_items(0.0)] == [("pixelate", (10, 10, 40, 40))]
    assert app._active_items(2.0) == [] and app.areas == []  # only near its frame
    release.set()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    pump(app)
    assert not app.canvas.find_withtag("scanbox") and len(app.areas) == 1


def test_a_long_scan_redraws_the_frame_only_for_the_boxes_found_near_it(app, monkeypatch):
    # An hour of video with two faces a frame: 216,000 boxes by the end
    app.scan_step, app.scan_mode = 1 / 30, "blur"
    app.scan_boxes = [(k / 30, (10, 10, 40, 40)) for k in range(216_000)]
    start = time.perf_counter()
    assert 0 < len(app._scan_items(0.0)) <= 2  # within half a step of the frame
    assert time.perf_counter() - start < 0.15
    drawn = []
    monkeypatch.setattr(app, "render_canvas", lambda: drawn.append(1))
    for k in range(50):  # the scan goes on far from the frame shown
        app.events.put(("ai_boxes", 100 + k / 30, [(10, 10, 40, 40)]))
    pump(app)
    assert drawn == [] and len(app.scan_boxes) == 216_050
    app.events.put(("ai_boxes", app._now(), [(20, 20, 40, 40)]))  # one on it
    pump(app)
    assert drawn


def test_face_detection_finds_faces_with_the_detector_chosen(app, dialogs, monkeypatch):
    names = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        names.append((name, score, gpu))
        return lambda bgr: [(10, 20, 40, 40)]
    monkeypatch.setattr(bb, "face_finder", finder)
    bar = app.root.nametowidget(app.root["menu"])
    ai = app.root.nametowidget(bar.entrycget(
        next(i for i in range(bar.index("end") + 1) if bar.entrycget(i, "label") == "AI"),
        "menu"))
    item = next(i for i in range(ai.index("end") + 1)
                if ai.type(i) == "command" and ai.entrycget(i, "label") == "Face detection…")

    def window():
        ai.invoke(item)
        return next(c for c in app.root.winfo_children() if isinstance(c, bb.FaceWindow))
    monkeypatch.setattr(bb, "gpu_runtime", lambda: None)  # blurbox[gpu] not installed
    w = window()
    assert not w.gpu.get() and str(w.gpu_box["state"]) == "disabled"
    assert ("Mac" if sys.platform == "darwin" else "blurbox[gpu]") in w.gpu_box["text"]
    w.destroy()
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    w = window()
    assert not w.gpu.get() and str(w.gpu_box["state"]) != "disabled"
    w.gpu.set(True)
    assert w.detector.get() == "YuNet-n" and "recommended" in w.choice_texts["YuNet-n"]
    assert list(w.choice_texts) == list(bb.FACE_MODELS)
    assert (w.scale.get(), w.score.get(), w.mode.get()) == ("1.2", "0.65", bb.MODES["blur"])
    w.detector.set("YOLOv9t-face")
    assert w.score.get() == "0.5"  # each model has its own
    w.score.set("0.4")
    w.detector.set("YuNet")  # OpenCV's
    assert w.score.get() == "0.6"
    w.detector.set("YuNet-n")
    assert w.score.get() == "0.65"
    w.detector.set("YOLOv9t-face")
    assert w.score.get() == "0.4"
    w.mode.set(bb.MODES["pixelate"])
    for scale, score in (("0.5", "0.4"), ("big", "0.4"), ("1.5", "1"), ("1.5", "none")):
        w.scale.set(scale)
        w.score.set(score)
        w._find()
    assert len(dialogs["errors"]) == 4 and "from 1 to 3" in dialogs["errors"][0]
    assert "between 0 and 1" in dialogs["errors"][2]
    assert names == [] and w.winfo_exists()  # nothing started
    w.scale.set("1,5")  # a decimal comma will do too
    w.score.set("0,4")
    w._find()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert names == [("YOLOv9t-face", 0.4, True)] and not w.winfo_exists()
    a, = app.areas
    assert a.mode == "pixelate" and a.ranges == [pytest.approx((0.0, 3.0), abs=0.02)]
    assert a.rect_at(1.0) == (0, 10, 60, 60)  # the face times 1.5, all along
    assert "1 area" in app.status.get()
    w = window()  # starts from the choices of the last search
    assert (w.detector.get(), w.mode.get(), w.scale.get(), w.score.get(), w.gpu.get()) == (
        "YOLOv9t-face", bb.MODES["pixelate"], "1.5", "0.4", True)
    w.detector.set("YuNet-n")
    assert w.score.get() == "0.65"
    w.destroy()


def test_find_in_this_frame_shows_the_boxes_to_try_the_settings_without_adding_areas(
        app, dialogs, monkeypatch):
    calls = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        calls.append((name, score, kinds))
        return lambda bgr: calls.append(bgr.shape) or ([(10, 20, 40, 40)] if score < 0.5 else [])
    monkeypatch.setattr(bb, "face_finder", finder)
    monkeypatch.setattr(bb, "gpu_runtime", lambda: None)
    app.seek(1.0)
    wait_frame(app)
    w = bb.FaceWindow(app, "objects")
    assert w.find_btn.cget("text") == "Find in the whole video"
    assert w.try_btn.cget("text") == "Find in this frame"

    def tried(score):
        w.score.set(score)
        w.try_btn.invoke()
        end = time.time() + 10
        while "Looking" in w.tried.cget("text") and time.time() < end:
            pump(app)
        pump(app)

    tried("0.3")
    assert calls == [(bb.OBJECT_MODEL, 0.3, ("person",)), (app.info.height, app.info.width, 3)]
    assert [box for _, box in app.scan_boxes] == [(6, 16, 48, 48)]  # 1.2 times, around it
    assert app.scan_mode == "blur" and app.canvas.find_withtag("scanbox")
    said = w.tried.cget("text")
    assert "1 object in this frame" in said and "with a cyan outline" in said
    assert app.areas == [] and w.winfo_exists()  # nothing added; try again at will
    # The message says what shows, and follows the switches
    app.outlines.set(False)
    pump(app)
    said = w.tried.cget("text")
    assert not app.canvas.find_withtag("scanbox")
    assert "1 object in this frame" in said and "Outlines (L) is off" in said
    app.show_effect.set(False)
    pump(app)
    assert "not shown" in w.tried.cget("text")
    app.show_effect.set(True)
    app.outlines.set(True)
    pump(app)
    assert "with a cyan outline" in w.tried.cget("text") and app.canvas.find_withtag("scanbox")
    assert bb.load_settings()["object_score"] == 0.3  # the window starts from it next time
    tried("0.6")
    assert app.scan_boxes == [] and not app.canvas.find_withtag("scanbox")
    assert "No object in this frame" in w.tried.cget("text")
    tried("0.3")
    w.destroy()  # the boxes tried go with the window
    pump(app)
    assert app.scan_boxes == [] and not app.canvas.find_withtag("scanbox") and app.areas == []


def test_the_window_leaves_out_areas_and_people_in_this_frame_and_in_the_video(
        app, dialogs, monkeypatch, tmp_path):
    import numpy as np
    from PIL import Image
    monkeypatch.setattr(bb, "face_finder", lambda *a, **k: lambda bgr: [(10, 20, 40, 40)])
    monkeypatch.setattr(bb, "gpu_runtime", lambda: None)
    (tmp_path / "them").mkdir()
    Image.new("RGB", (200, 200), "white").save(tmp_path / "them" / "a.png")
    app.areas.append(bb.Area(0, 10, 60, 60, "none"))
    app._refresh_areas()

    def tried(numbers, folder):
        w.exclude_ids.set(numbers)
        w.ref_dir.set(folder)
        w.try_btn.invoke()
        end = time.time() + 10
        while "Looking" in w.tried.cget("text") and time.time() < end:
            pump(app)
        pump(app)
        return len(app.scan_boxes), w.tried.cget("text")
    w = bb.FaceWindow(app)
    assert tried("", "")[0] == 1
    assert tried("1", "")[0] == 0
    assert tried("2", "")[0] == 1  # no such area
    # Every face is the same to this embedding: the one in the photo
    monkeypatch.setattr(bb, "face_embedder", lambda: lambda bgr, b: np.array([1.0, 0.0]))
    k, said = tried("", str(tmp_path / "them"))
    assert k == 0 and "1 reference photo used" in said

    def found():
        before = len(app.areas)
        w._find()
        end = time.time() + 20
        while app.scan_cancel is not None and time.time() < end:
            pump(app)
        return len(app.areas) - before
    assert found() == 0 and "1 reference photo used" in app.status.get()
    w = bb.FaceWindow(app)  # the folder is remembered, the numbers are not
    assert w.ref_dir.get() == str(tmp_path / "them") and w.exclude_ids.get() == ""
    w.ref_dir.set("")
    w.exclude_ids.set("1")
    assert found() == 0
    w = bb.FaceWindow(app)
    assert w.ref_dir.get() == ""
    assert found() == 1


def test_text_detection_covers_the_writing_with_its_own_choices(app, dialogs, monkeypatch):
    names = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        names.append((name, score, gpu))
        return lambda bgr: [(10, 20, 40, 10)]
    monkeypatch.setattr(bb, "face_finder", finder)
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    bar = app.root.nametowidget(app.root["menu"])
    ai = app.root.nametowidget(bar.entrycget(
        next(i for i in range(bar.index("end") + 1) if bar.entrycget(i, "label") == "AI"),
        "menu"))
    item = next(i for i in range(ai.index("end") + 1)
                if ai.type(i) == "command" and ai.entrycget(i, "label") == "Text detection…")

    def window():
        ai.invoke(item)
        return next(c for c in app.root.winfo_children() if isinstance(c, bb.FaceWindow))
    w = window()
    assert w.title() == "Text detection" and w.detector.get() == "PP-OCRv3"
    assert (w.scale.get(), w.score.get(), w.mode.get(), w.gpu.get()) == (
        "1.2", "0.6", bb.MODES["blur"], False)
    w.mode.set(bb.MODES["black"])
    w.scale.set("1.5")
    w.score.set("0.4")
    w.gpu.set(True)
    w._find()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert names == [("PP-OCRv3", 0.4, True)] and not w.winfo_exists()
    a, = app.areas
    assert a.mode == "black" and a.rect_at(1.0) == (0, 18, 60, 15)  # the text times 1.5
    w = window()  # starts from the choices of the last search for text
    assert (w.mode.get(), w.scale.get(), w.score.get(), w.gpu.get()) == (
        bb.MODES["black"], "1.5", "0.4", True)
    w.destroy()
    s = bb.load_settings()  # Face detection's are its own
    assert (s["face_effect"], s["face_box_size"], s["face_gpu"]) == ("blur", 1.2, False)


def test_object_detection_covers_the_kinds_ticked_with_its_own_choices(app, dialogs,
                                                                       monkeypatch):
    names = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        names.append((name, score, gpu, kinds))
        return lambda bgr: [(10, 20, 40, 10)]
    monkeypatch.setattr(bb, "face_finder", finder)
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    bar = app.root.nametowidget(app.root["menu"])
    ai = app.root.nametowidget(bar.entrycget(
        next(i for i in range(bar.index("end") + 1) if bar.entrycget(i, "label") == "AI"),
        "menu"))
    item = next(i for i in range(ai.index("end") + 1)
                if ai.type(i) == "command" and ai.entrycget(i, "label") == "Object detection…")

    def window():
        ai.invoke(item)
        return next(c for c in app.root.winfo_children() if isinstance(c, bb.FaceWindow))

    def choose(w, *kinds):
        """Click each of `kinds` in the list, on if off, off if on. Each click
        lands elsewhere along its row: generated events all have the same
        time, so two at one spot would make a double click."""
        for n, k in enumerate(kinds):
            i = bb.OBJECT_CLASSES.index(k)
            w.kinds.see(i)
            pump(app)
            x, y, _, h = w.kinds.bbox(i)
            x += 5 + 12 * (n % 2)
            w.kinds.event_generate("<Button-1>", x=x, y=y + h // 2)
            w.kinds.event_generate("<ButtonRelease-1>", x=x, y=y + h // 2)
            pump(app)
    w = window()
    assert w.title() == "Object detection" and w.detector.get() == "YOLOX"
    assert w.kinds.size() == 80 and w._chosen_kinds() == ("person",)
    assert "Covers 1: person" in w.chosen.cget("text")
    assert (w.scale.get(), w.score.get(), w.mode.get(), w.gpu.get()) == (
        "1.2", "0.35", bb.MODES["blur"], False)
    choose(w, "person")
    assert w._chosen_kinds() == () and "None chosen" in w.chosen.cget("text")
    w._find()
    assert "at least one" in dialogs["errors"][-1]
    assert names == [] and w.winfo_exists()  # nothing started
    choose(w, "car", "cell phone", "dog", "toothbrush", "toothbrush")
    assert "Covers 3: car, dog, cell phone" in w.chosen.cget("text")
    w.mode.set(bb.MODES["pixelate"])
    w.scale.set("1.5")
    w.score.set("0.5")
    w.gpu.set(True)
    w._find()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert names == [("YOLOX", 0.5, True, ("car", "dog", "cell phone"))] and not w.winfo_exists()
    a, = app.areas
    assert a.mode == "pixelate" and a.rect_at(1.0) == (0, 18, 60, 15)  # the object times 1.5
    w = window()  # starts from the choices of the last search for objects
    assert w._chosen_kinds() == ("car", "dog", "cell phone")
    assert (w.mode.get(), w.scale.get(), w.score.get(), w.gpu.get()) == (
        bb.MODES["pixelate"], "1.5", "0.5", True)
    w.destroy()
    s = bb.load_settings()  # Face and Text detection's are their own
    assert (s["face_effect"], s["text_effect"], s["text_gpu"]) == ("blur", "blur", False)


def test_plate_detection_covers_the_plates_on_the_cpu_with_its_own_choices(app, dialogs,
                                                                           monkeypatch):
    names = []

    def finder(name, score, gpu=False, say=None, kinds=()):
        names.append((name, score, gpu))
        return lambda bgr: [(10, 20, 40, 10)]
    monkeypatch.setattr(bb, "face_finder", finder)
    monkeypatch.setattr(bb, "gpu_runtime", lambda: "DmlExecutionProvider")
    bar = app.root.nametowidget(app.root["menu"])
    ai = app.root.nametowidget(bar.entrycget(
        next(i for i in range(bar.index("end") + 1) if bar.entrycget(i, "label") == "AI"),
        "menu"))
    item = next(i for i in range(ai.index("end") + 1)
                if ai.type(i) == "command" and ai.entrycget(i, "label") == "Plate detection…")

    def window():
        ai.invoke(item)
        return next(c for c in app.root.winfo_children() if isinstance(c, bb.FaceWindow))
    w = window()
    assert w.title() == "Plate detection" and w.detector.get() == "tinylens"
    assert (w.scale.get(), w.score.get(), w.mode.get()) == ("1.2", "0.4", bb.MODES["blur"])
    assert w.gpu_box is None  # no Graphics card switch: it runs on the CPU only
    w.mode.set(bb.MODES["black"])
    w.scale.set("1.5")
    w.score.set("0.3")
    w._find()
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert names == [("tinylens", 0.3, False)] and not w.winfo_exists()
    a, = app.areas
    assert a.mode == "black" and a.rect_at(1.0) == (0, 18, 60, 15)  # the plate times 1.5
    w = window()  # starts from the choices of the last search for plates
    assert (w.mode.get(), w.scale.get(), w.score.get()) == (bb.MODES["black"], "1.5", "0.3")
    w.destroy()
    s = bb.load_settings()  # Text detection's are its own
    assert (s["text_effect"], s["text_box_size"], s["text_score"]) == ("blur", 1.2, 0.6)


def tooltip_of(app, widget) -> str:
    """Hover `widget` and return the text of the tooltip that shows."""
    widget.event_generate("<Enter>")
    pump(app, 0.5)
    texts = [label.cget("text") for top in widget.winfo_children()  # the tip's window
             if isinstance(top, tk.Toplevel) for label in top.winfo_children()]
    widget.event_generate("<Leave>")
    pump(app)
    return " ".join(texts)


def test_find_areas_starts_from_the_ai_settings_and_changes_none(app, monkeypatch):
    bb.save_ai_settings({**bb.load_ai_settings(), "look_for": "Number plates",
                         "frames": "frame", "step": "2", "effect": "pixelate", "follow": "off",
                         "provider": "OpenAI", "url": "https://api.openai.com/v1",
                         "model": "gpt-x", "key": "sk-o"})
    before = bb.ai_settings_path().read_bytes()
    w = bb.AiWindow(app)
    assert w.preset.get() == "Number plates" and "plate" in w.prompt.get("1.0", "end").lower()
    assert (w.whole.get(), w.step.get(), w.mode.get()) == (False, "2", bb.MODES["pixelate"])
    assert w.follow.get() is False and w.moving.get() is False and w.track.get() is True
    assert "disabled" in w.track_box.state()  # it follows moving areas only
    w.moving.set(True)
    assert "disabled" not in w.track_box.state()
    # Each switch has a question mark with its tooltip
    for box, words in ((w.follow_box, "two box sizes"), (w.moving_box, "moves with it"),
                       (w.track_box, "by how it looks")):
        mark = next(c for c in box.master.winfo_children() if c is not box)
        assert words in tooltip_of(app, mark)
    w.preset.set("Faces")
    w._preset_chosen()
    assert "face" in w.prompt.get("1.0", "end").lower()
    # Find areas asks the saved model, with the choices made here for this scan only
    seen = []
    monkeypatch.setattr(app, "start_scan", lambda *a: seen.append(a))
    w.preset.set("Number plates")
    w._preset_chosen()
    w.mode.set(bb.MODES["black"])
    w.whole.set(True)
    w.follow.set(True)
    w._find()
    prompt, s, step, mode = seen[0]
    assert "plate" in prompt.lower()
    assert (s["model"], s["key"], step, mode) == ("gpt-x", "sk-o", 2.0, "black")
    assert s["follow"] == "on"  # for this scan only
    assert bb.ai_settings_path().read_bytes() == before


def test_ai_settings_window_saves_the_defaults_and_refuses_what_cannot_work(app, dialogs):
    for field, value in [("workers", "0"), ("workers", "x"), ("step", "-1"), ("model", " ")]:
        w = bb.AiSettingsWindow(app)
        getattr(w, field).set(value)
        w._save()
        assert w.winfo_exists() and dialogs["errors"], (field, value)
        assert not bb.ai_settings_path().exists()
        w.destroy()
        dialogs["errors"].clear()
    w = bb.AiSettingsWindow(app)
    w.model.set("qwen3-vl:8b-instruct")
    w.preset.set("Screens and documents")
    w._preset_chosen()
    w.whole.set(False)
    w.step.set("3")
    w.mode.set(bb.MODES["black"])
    w.workers.set("2")
    w.follow.set(False)
    w.moving.set(True)
    w.track.set(False)
    w._save()
    s = bb.load_ai_settings()
    assert ([s[k] for k in ("model", "look_for", "prompt", "frames", "step", "effect", "workers",
                            "follow", "moving", "track")]
            == ["qwen3-vl:8b-instruct", "Screens and documents", "", "frame", "3", "black", "2",
                "off", "on", "off"])
    assert not w.winfo_exists() and dialogs["errors"] == []
    # A prompt of one's own is kept, and Find areas starts from it
    w = bb.AiSettingsWindow(app)
    w.prompt.delete("1.0", "end")
    w.prompt.insert("1.0", "Every cat")
    w._save()
    assert bb.ai_prompt(bb.load_ai_settings()) == "Every cat"
    assert "Every cat" in bb.AiWindow(app).prompt.get("1.0", "end")


def test_ai_settings_window_swaps_url_model_and_key_with_the_provider(app):
    other, ollama = "Other (OpenAI-compatible)", "Ollama (local)"
    w = bb.AiSettingsWindow(app)
    w.provider.set("OpenRouter")
    w._provider_chosen()
    assert w.url.get() == "https://openrouter.ai/api/v1"
    w.provider.set(other)
    w._provider_chosen()
    assert w.url.get() == ""  # for the user to type: never the provider's before
    w.destroy()
    # Each provider's URL and model as last saved or typed
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": other,
                         "url": "http://127.0.0.1:3456/v1", "model": "claude-haiku-5-5"})
    w = bb.AiSettingsWindow(app)

    def choose(name):
        w.provider.set(name)
        w._provider_chosen()
        return w.url.get(), w.model.get()

    assert choose(ollama) == ("http://localhost:11434/v1", "qwen3-vl:4b-instruct")
    w.model.set("qwen3-vl:8b-instruct")
    assert choose(other) == ("http://127.0.0.1:3456/v1", "claude-haiku-5-5")
    assert choose("Mistral") == ("https://api.mistral.ai/v1", "")
    assert choose(ollama) == ("http://localhost:11434/v1", "qwen3-vl:8b-instruct")
    w._save()
    s = bb.load_ai_settings()
    assert (s["provider"], s["model"]) == (ollama, "qwen3-vl:8b-instruct")
    assert bb.ai_server(s["servers"], other) == {"url": "http://127.0.0.1:3456/v1",
                                                 "model": "claude-haiku-5-5"}
    # Each provider's key, as saved or typed
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "OpenAI", "key": "sk-o"})
    w = bb.AiSettingsWindow(app)
    assert w.key.get() == "sk-o"
    for provider, key in (("Mistral", ""), ("OpenAI", "sk-o"), ("Mistral", "sk-m")):
        if provider == "OpenAI":
            w.key.set("sk-m")  # typed for Mistral, kept for it
        w.provider.set(provider)
        w._provider_chosen()
        assert w.key.get() == key
    w.destroy()


def test_ai_settings_window_lists_the_models_of_the_server(app, fake_api):
    fake_api.models = ["qwen3-vl:8b-instruct", "claude-opus-5-5"]
    bb.save_ai_settings({**bb.AI_DEFAULTS, "provider": "Other (OpenAI-compatible)",
                         "url": fake_api.url + "/v1"})
    w = bb.AiSettingsWindow(app)

    def wait_note(text):
        end = time.time() + 10  # a refused connection takes about 2 s on Windows
        while text not in w.models_note.cget("text") and time.time() < end:
            pump(app, 0.05)
        return w.models_note.cget("text")

    assert "2 models" in wait_note("2 models")
    assert w.model_box.cget("values") == ("claude-opus-5-5", "qwen3-vl:8b-instruct")
    w.model.set("a name of one's own")  # typing still works
    w.url.set("http://127.0.0.1:9/v1")  # nothing listens there
    assert "Could not list" in wait_note("Could not list")
    assert w.model.get() == "a name of one's own"
    w.destroy()


def test_ai_settings_window_tests_the_speed_on_the_open_video(app, monkeypatch):
    seen = []

    def fake(img, prompt, s):
        seen.append(s["model"])
        time.sleep(0.2)
        return []
    monkeypatch.setattr(bb, "detect", fake)
    w = bb.AiSettingsWindow(app)
    w.model.set("typed-model")  # filled in, not saved
    w.step.set("0.5")

    def wait_note(text):
        end = time.time() + 20
        while text not in w.speed_note.cget("text") and time.time() < end:
            pump(app, 0.05)
        return w.speed_note.cget("text")

    w._test_speed()
    note = wait_note("this video")
    assert seen == ["typed-model"] * 4  # one batch of "Requests at a time"
    assert "for the 6 frames of this video, one every 0.5 s" in note  # 3 s video
    assert float(note.split()[0]) >= 0.05  # 0.2 s for 4 frames asked at once
    assert "disabled" not in w.speed_button.state()

    def boom(img, prompt, s):
        raise RuntimeError("bad key")
    monkeypatch.setattr(bb, "detect", boom)
    w._test_speed()
    assert "bad key" in wait_note("failed")
    w.destroy()


def test_a_scan_and_a_render_never_run_together(app, dialogs, media, monkeypatch, tmp_path):
    monkeypatch.setattr(bb.messagebox, "askokcancel", lambda *a: True)
    monkeypatch.setattr(bb.messagebox, "askyesno", lambda *a: True)  # quit stops a job left running
    app.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        app.start_scan("faces", dict(bb.AI_DEFAULTS), 1.0, "blur")  # while a render runs
        assert app.scan_cancel is None
    finally:
        app.proc.kill()
        app.proc.wait()
        app.proc = None

    def slow(img, p, s):
        time.sleep(0.5)
        return [(10, 10, 40, 40)]
    monkeypatch.setattr(bb, "detect", slow)
    app.new_area()
    app.set_rect(10, 10, 50, 50)
    app.start_scan("faces", dict(bb.AI_DEFAULTS), 1.0, "blur")
    assert app.render() is None and "Exporting" not in app.status.get()  # not while it scans
    assert app.open_video(str(media["mkv"])) is False  # nor another video
    app.open_project(str(tmp_path / "missing.json"))
    assert app.video == media["mp4"]
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)
    assert all(a.clipped(app.info.width, app.info.height) for a in app.areas)


def test_quitting_while_exporting_still_asks_to_save_and_removes_the_half_written_video(
        dialogs, tk_root, media, monkeypatch, tmp_path):
    out = tmp_path / "out.mp4"

    def slow_ffmpeg(cmd, duration, progress, started):
        out.write_bytes(b"half a video")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        started(proc)
        proc.wait()
        return proc.returncode, ""
    monkeypatch.setattr(bb, "run_ffmpeg", slow_ffmpeg)
    window = tk.Toplevel(tk_root)
    window.geometry("1100x850+-20000+-20000")
    a = bb.App(window, str(media["mp4"]))
    a.new_area()
    a.full.set(True)  # unsaved
    assert a.start_render(out)
    end = time.time() + 10
    while not (a.proc and out.exists()) and time.time() < end:
        a.root.update()
    proc = a.proc
    try:
        dialogs["yes"], dialogs["discard"] = True, None  # stop the export, then Cancel on Save?
        a.close()
        assert window.winfo_exists() and proc.poll() is None  # nothing lost, the export goes on
        dialogs["discard"] = False  # quit without saving
        a.close()
        assert not window.winfo_exists() and proc.poll() is not None
        assert not out.exists()  # no half-written video left with the final name
    finally:
        proc.kill()
        proc.wait()
        if window.winfo_exists():
            a.saved = a._snapshot()
            a.close()


def test_one_event_that_fails_never_stops_the_ones_after_it(app, tmp_path):
    def in_use():
        raise OSError("The file is in use")
    app.events.put(("call", in_use))
    pump(app)
    done = []
    app.events.put(("call", lambda: done.append(1)))  # frames, progress, the end of jobs
    pump(app)
    assert done == [1]
    # A cancelled export whose half-written video a player holds open
    held = tmp_path / "held"
    held.mkdir()  # cannot be unlinked, as a file open elsewhere on Windows
    app.cancelled = True
    app._finished(1, "", held)
    assert app.status.get() == "Cancelled."


# Merging areas --------------------------------------------------------------

def add_areas(app, xs):
    for x in xs:
        app.new_area()
        app.set_rect(x, 10, 10, 10)


class Click:
    """A click on the frame at the video pixel (vx, vy)."""
    def __init__(self, app, vx, vy):
        self.x, self.y = app.offx + vx * app.scale, app.offy + vy * app.scale


def red_outlines(app):
    return sum(1 for i in app.canvas.find_withtag("rect")
               if app.canvas.type(i) == "rectangle"
               and app.canvas.itemcget(i, "outline") == "#ff3030")


def test_shift_click_selects_areas_delete_removes_them_and_ctrl_z_brings_them_back(app, dialogs):
    add_areas(app, [10, 40, 70])
    app.select_area(0)
    app._toggle_press(Click(app, 75, 15))  # area 3
    assert app.area_list.curselection() == (0, 2) and app.cur == 0
    app.draw_areas()
    assert red_outlines(app) == 2
    app._toggle_press(Click(app, 15, 15))  # area 1 again: out of the selection
    assert app.area_list.curselection() == (2,) and app.cur == 2
    app._toggle_press(Click(app, 300, 300))  # no area there: nothing changes
    assert app.area_list.curselection() == (2,)
    assert app.canvas.bind("<Shift-ButtonPress-1>") and app.canvas.bind("<Control-ButtonPress-1>")
    app.select_area(0)
    app._toggle_press(Click(app, 75, 15))
    app.delete_area()  # every selected area
    assert [a.x for a in app.areas] == [40] and app.cur == 0
    app.undo_last()
    assert [a.x for a in app.areas] == [10, 40, 70]
    # Delete all asks first
    dialogs["yes"] = False
    app.delete_all()
    assert len(app.areas) == 3
    dialogs["yes"] = True
    app.delete_all()
    assert app.areas == [] and app.cur is None and app.area_list.size() == 0
    app.undo_last()
    assert len(app.areas) == 3


def test_undo_never_brings_the_areas_of_one_video_onto_another(app, dialogs, media):
    add_areas(app, [10, 40])
    app.delete_all()
    dialogs["discard"] = False  # open the next video without saving
    assert app.open_video(str(media["mkv"]))
    app.undo_last()
    assert app.areas == []


@pytest.mark.parametrize("open_window", [
    lambda app: bb.MergeWindow(app), lambda app: bb.AiSettingsWindow(app),
    lambda app: bb.FaceWindow(app, "objects"), lambda app: bb.ExportWindow(app)],
    ids=["merge", "llm_settings", "objects", "export"])
def test_a_window_opens_over_the_middle_of_the_main_window(app, open_window):
    # Not in the top left corner of the screen, where Windows puts a new window
    app.root.geometry("900x700+150+100")
    pump(app)
    w = open_window(app)
    pump(app, 0.2)
    middle = (w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2)
    main = (app.root.winfo_rootx() + app.root.winfo_width() // 2,
            app.root.winfo_rooty() + app.root.winfo_height() // 2)
    assert w.winfo_ismapped() and all(abs(a - b) <= 40 for a, b in zip(middle, main)), (
        middle, main)
    w.destroy()


def test_merge_nearby_areas_shows_the_count_and_undoes(app, dialogs):
    add_areas(app, [10, 25, 200])
    w = bb.MergeWindow(app)
    w.dist.set("20")
    assert "3 areas become 2" in w.count.cget("text")
    w.dist.set("2")
    assert "Nothing to merge" in w.count.cget("text")
    w.dist.set("20")
    w._merge()
    assert not w.winfo_exists()
    assert [(a.x, a.w) for a in app.areas] == [(10, 25), (200, 10)]
    assert app.area_list.size() == 2 and "Ctrl+Z" in app.status.get()
    app.undo_last()
    assert [a.x for a in app.areas] == [10, 25, 200] and app.area_list.size() == 3
    app.undo_last()
    assert len(app.areas) == 3 and "Nothing to undo" in app.status.get()
    # Undo leaves the areas alone once they changed
    app._merge([[0, 1]], "merge")
    app.select_area(0)
    app.set_rect(50, 50, 10, 10)  # an edit after the merge
    app.undo_last()
    assert [(a.x, a.y) for a in app.areas] == [(50, 50), (200, 10)] and "changed" in app.status.get()


def test_merge_nearby_switches_change_what_merges_and_are_remembered(app, dialogs):
    add_areas(app, [10, 25])
    app.areas[0].ranges, app.areas[1].ranges = [(0.0, 1.0)], [(2.0, 3.0)]
    w = bb.MergeWindow(app)
    assert w.same_time.get() and w.limit.get()  # both on at first
    assert "Nothing to merge" in w.count.cget("text")  # only areas on together
    w.same_time.set(False)
    assert "2 areas become 1" in w.count.cget("text")
    app.areas[1].x, app.areas[1].w = 300, 10  # a long way right, same row
    w.dist.set("300")
    assert "Nothing to merge" in w.count.cget("text")  # small areas stay small
    w.limit.set(False)
    assert "2 areas become 1" in w.count.cget("text")
    w._merge()
    assert len(app.areas) == 1
    assert bb.load_settings()["merge_same_time"] is False
    w = bb.MergeWindow(app)
    assert not w.same_time.get() and not w.limit.get()
    w.destroy()


def test_merge_selected_areas(app, dialogs):
    add_areas(app, [10, 100, 200])
    app.area_list.selection_clear(0, "end")
    for i in (0, 2):  # Ctrl+click on two areas
        app.area_list.selection_set(i)
        app._area_selected(None)
    assert app.area_list.curselection() == (0, 2) and app.cur in (0, 2)
    assert app.area_list.cget("selectmode") == "extended"  # what lets Ctrl/Shift+click add
    app.merge_selected()
    assert [(a.x, a.w) for a in app.areas] == [(10, 200), (100, 10)] and app.cur == 0
    app.area_list.selection_clear(0, "end")
    app.area_list.selection_set(1)
    app._area_selected(None)
    app.merge_selected()
    assert len(app.areas) == 2 and "two or more" in app.status.get()


def test_select_all_then_a_new_effect_or_strength_changes_every_selected_area(app, dialogs):
    add_areas(app, [10, 40, 70])
    app.areas[0].strength = 35  # area 1's own strength: not the one in the box
    app.select_all_btn.invoke()
    assert app.area_list.curselection() == (0, 1, 2)
    app.draw_areas()
    assert red_outlines(app) == 3
    app.mode.set("pixelate")
    assert [a.mode for a in app.areas] == ["pixelate"] * 3
    assert app.areas[0].strength == 35  # only the effect changed
    assert all("Pixelate" in app.area_list.get(i) for i in range(3))
    assert app.area_list.curselection() == (0, 1, 2)  # still all selected
    app.strength.set("12")
    assert [a.strength for a in app.areas] == [12] * 3
    # One area selected: the others keep theirs
    app.select_area(1)
    app.mode.set("black")
    assert [a.mode for a in app.areas] == ["pixelate", "black", "pixelate"]
    # With no area selected, Select all picks every one too
    app.cur = None
    app.area_list.selection_clear(0, "end")
    app.select_all_btn.invoke()
    assert app.area_list.curselection() == (0, 1, 2) and app.cur == 0


def test_the_effect_the_panel_already_shows_still_goes_to_every_selected_area(app, dialogs):
    add_areas(app, [10, 40, 70])
    app.areas[0].mode = app.areas[1].mode = "pixelate"
    app.areas[2].mode = "blur"
    app.areas[1].strength = 9
    app._sync_widgets()
    app.select_all_btn.invoke()
    assert app.cur == 2 and app.mode.get() == "blur"  # the panel shows area 3: Blur
    app.mode.set("blur")  # the effect clicked again, for all
    assert [a.mode for a in app.areas] == ["blur"] * 3
    assert app.areas[1].strength == 9  # only the effect changed
    strengths = [a.strength for a in app.areas]
    app.strength.set("")  # half typed: nothing changes yet
    assert [a.strength for a in app.areas] == strengths


# Playback -------------------------------------------------------------------

def test_play_moves_the_playhead_in_real_time_until_a_pause_or_the_end(app):
    def play(seconds):
        # One event at a time: on a Mac, update() can last as long as the video
        # plays, since each frame brings the event of the next
        end = time.time() + seconds
        while time.time() < end:
            app.root.tk.dooneevent(_tkinter.DONT_WAIT) or time.sleep(0.002)

    app.seek(0.5)
    wait_frame(app)
    app.toggle_play()
    assert app.playing
    play(0.6)
    assert 0.3 < app.pos.get() - 0.5 < 0.8  # about 0.6 s, a frame or two behind
    end = time.time() + 2
    while app.play_after is None and time.time() < end:  # pause between two frames
        app.root.update()
    assert app.play_after is not None
    app.toggle_play()
    assert not app.playing and app.play_after is None  # the next frame is not asked for
    wait_frame(app)
    t = app.pos.get()
    pump(app, 0.3)
    assert app.pos.get() == pytest.approx(t, abs=TOL)
    # At the end it stops, and starts over from there
    app.seek(app.info.duration - 0.2)
    wait_frame(app)
    app.toggle_play()
    play(0.8)
    assert not app.playing and app.pos.get() > app.info.duration - 2 * TOL
    app.toggle_play()
    assert app.playing and app.pos.get() < 0.2
    app.toggle_play()


def test_space_a_seek_and_home_control_playback(app):
    class Event:
        def __init__(self, widget):
            self.widget = widget
    app._space(Event(app.canvas))
    assert app.playing
    app._space(Event(app.play_btn))  # the button acts on Space itself
    assert app.playing
    app._space(Event(app.rect_boxes[0]))  # typing
    assert app.playing
    app._space(Event(app.canvas))
    assert not app.playing
    app.toggle_play()
    pump(app, 0.1)
    app.step(1)  # a seek pauses
    assert not app.playing
    app.seek(1.0)
    wait_frame(app)
    app.toggle_play()
    app.start_btn.invoke()  # back to the start
    assert app.pos.get() == 0 and not app.playing
    assert "<Key-Home>" in app.root.bind()
    assert ("Home", "Back to the start") in bb.SHORTCUTS


# Drag and drop --------------------------------------------------------------

class Drop:
    """A <<Drop>> event: tkdnd hands the paths over as a Tcl list."""
    def __init__(self, *paths):
        self.data = " ".join("{%s}" % p for p in paths)


def test_dropped_videos_open_the_first_and_say_so(app, dialogs, media, tmp_path):
    assert app.root.bind("<<Drop>>")
    video = tmp_path / "a clip with spaces.mkv"
    shutil.copy(media["mkv"], video)
    app._drop(Drop(video))
    assert app.video == video
    app._drop(Drop(media["mkv"], media["ts"]))
    assert app.video == media["mkv"] and "2 files" in app.status.get()


def test_a_plain_tk_root_takes_dropped_files_too():
    # main() opens the app on a tk.Tk, to which tkinterdnd2 gives no methods;
    # the other tests use a Toplevel, which has them. In a process of its own:
    # a second Tk in this one fails now and then on Windows
    code = ("import tkinter as tk, blurbox as bb; r = tk.Tk(); r.withdraw(); "
            "a = bb.App(r, None); print(bool(r.bind('<<Drop>>'))); a.close()")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=60, cwd=Path(bb.__file__).parent)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "True"
