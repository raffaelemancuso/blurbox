"""Face detection that leaves some faces uncovered: the people in a folder of
photos (SFace), or the faces in areas given by number."""

import threading
from pathlib import Path

import av
import numpy as np
import pytest
from PIL import Image
from test_logic import tos_frame

import blurbox as bb


def _write_video(path: Path, values: list[int], fps: float = 10.0):
    """`values` gray levels, one frame each, 320x240, lossless (qp=0, yuv444p
    so pixel values survive the codec exactly)."""
    with av.open(str(path), "w") as c:
        s = c.add_stream("libx264", rate=round(fps))
        cc = s.codec_context
        cc.width, cc.height, cc.pix_fmt, cc.options = 320, 240, "yuv444p", {"qp": "0"}
        for v in values:
            img = np.full((240, 320, 3), v, dtype=np.uint8)
            for p in s.encode(av.VideoFrame.from_ndarray(img, format="rgb24").reformat(
                    format="yuv444p")):
                c.mux(p)
        for p in s.encode():
            c.mux(p)


def photo(path: Path, pixels):
    """Save a BGR array as a photo, in a folder made for it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(pixels[:, :, ::-1]).save(path)


def fake_faces(monkeypatch, box=(100, 100, 40, 40)):
    """A detector that finds one face at `box`, and an embedding that tells
    dark pictures from light ones."""
    monkeypatch.setattr(bb, "face_finder", lambda *a, **k: lambda bgr: [box])
    monkeypatch.setattr(bb, "face_embedder", lambda: lambda bgr, b: np.array(
        [1.0, 0.0] if bgr.mean() < 100 else [0.0, 1.0]))


def test_only_the_person_in_the_photos_is_left_uncovered(face_models, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(face_models))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(face_models))
    frame = tos_frame()
    detect = bb.face_finder("YuNet-n")
    faces = sorted(bb.detected_boxes(detect, frame, 1.2, frame.shape[1], frame.shape[0]))
    assert len(faces) == 2
    for i, (x, y, w, h) in enumerate(faces):
        # Their photo: darker than in the video and turned by 35 degrees, which
        # SFace gets wrong (a cosine of 0.15) unless the face is put upright
        # first (0.90); in a path with accents
        folder = tmp_path / f"città {i}"
        m = w // 2
        crop = frame[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
        turned = Image.fromarray(crop).rotate(-35, Image.Resampling.BICUBIC, fillcolor=(90,) * 3)
        photo(folder / "Nicolò.png", np.asarray(turned.point(lambda v: round(v * 0.8))))
        notes = []
        to_cover = bb.face_filter(detect, ref_dir=str(folder), say=notes.append)
        assert to_cover(frame, 0.0, faces) == [faces[1 - i]]
        assert notes == ["1 reference photo used: the faces that match are not covered."]


def test_photos_that_cannot_be_used_are_named_and_every_face_is_covered(tmp_path, monkeypatch):
    fake_faces(monkeypatch)
    box = [(100, 100, 40, 40)]
    frame = np.zeros((240, 320, 3), np.uint8)
    (tmp_path / "broken.jpg").write_bytes(b"not a photo")
    (tmp_path / "empty.png").write_bytes(b"")
    (tmp_path / "notes.txt").write_bytes(b"not a photo either")
    notes = []
    detect = bb.face_finder("YuNet-n")
    assert bb.face_filter(detect, ref_dir=str(tmp_path), say=notes.append)(frame, 0, box) == box
    assert notes == ["No face found in the reference photo broken.jpg.",
                     "No face found in the reference photo empty.png.",
                     "0 reference photos used: every face is covered."]
    notes.clear()
    gone = str(tmp_path / "gone")
    assert bb.face_filter(detect, ref_dir=gone, say=notes.append)(frame, 0, box) == box
    assert "not found, so every face is covered" in notes[0]


def test_an_area_leaves_out_only_the_face_in_it_at_that_time():
    frame = np.zeros((240, 320, 3), np.uint8)
    moving = bb.Area(ranges=[(0.0, 2.0)], keys=[(0.0, 0, 50, 40, 40), (2.0, 200, 50, 40, 40)])
    to_cover = bb.face_filter(None, (moving,))
    there, later = (102, 52, 36, 36), (2, 52, 36, 36)
    assert to_cover(frame, 1.0, [there, later]) == [later]  # the area is at x 100 then
    assert to_cover(frame, 0.0, [there, later]) == [there]
    assert to_cover(frame, 2.5, [(202, 52, 36, 36)]) == [(202, 52, 36, 36)]  # its time is over
    # A face that only touches the area is someone else's
    assert to_cover(frame, 1.0, [(130, 50, 40, 40)]) == [(130, 50, 40, 40)]
    # A still area: all the time with no ranges, else each range in its place
    assert bb.face_filter(None, (bb.Area(100, 50, 40, 40),))(frame, 9.0, [there]) == []
    still = bb.Area(ranges=[(0, 1), (2, 3)], places=[(0, 50, 40, 40), (100, 50, 40, 40)])
    to_cover = bb.face_filter(None, (still,))
    assert to_cover(frame, 0.5, [there, later]) == [there]
    assert to_cover(frame, 2.5, [there, later]) == [later]
    assert bb.face_filter(None, (bb.Area(full=True),))(frame, 0.0, [there, later]) == []


def test_find_faces_covers_the_frames_where_nobody_known_is_seen(tmp_path, monkeypatch):
    fake_faces(monkeypatch)
    video = tmp_path / "vid.mp4"
    _write_video(video, [0] * 30 + [255] * 3 + [0] * 30)  # someone else from 3.0 to 3.2 s
    photo(tmp_path / "refs" / "dark.png", np.zeros((200, 200, 3), np.uint8))
    info = bb.probe(video)

    def find(**k):
        return bb.find_faces(video, info, "YuNet-n", threading.Event(), lambda p: None, **k)
    (_, rng, _), = find(ref_dir=str(tmp_path / "refs"))
    assert rng == pytest.approx((3.0, 3.25), abs=0.11)
    (_, rng, _), = find()
    assert rng == pytest.approx((0.0, info.duration), abs=0.02)
    # The person in an area from 0 to 2 s: covered again once it ends
    (_, rng, _), = find(excluded=(bb.Area(90, 90, 60, 60, ranges=[(0.0, 2.0)]),))
    assert rng[0] == pytest.approx(2.1, abs=0.11) and rng[1] > 6
