"""Measure the areas of a blurbox project, to tune AI > Face detection (its
least score, patience, reach or the tracker) on a real video.

For a project, as `blurbox find VIDEO --faces` writes it: the areas, those
on for less than 0.5 s (--short), and the jumps: an area moving more than
200 px, and faster than 10 box sizes in 0.1 s (--jump), between two keys,
as when a box is handed from one face to another. Given a second project of
the same video, made say after a change: each area of the first paired with
the second's on for longest at the same time (then the nearest), and how
far apart the two are at most. With --png, the 5 frames around where the
pair that differs most (or area --area N of the first) differs most, the
first project's box red and the second's green.

Usage:
    uv run blurbox find video.mp4 --faces -o before.blurbox
    (change blurbox, then)
    uv run blurbox find video.mp4 --faces -o after.blurbox
    uv run python tools/face_stats.py before.blurbox after.blurbox --png differ.png
"""

import argparse
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blurbox as bb
from blurbox import Area


def center(box) -> tuple[float, float]:
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def spans(a: Area, duration: float) -> list[tuple[float, float]]:
    return a.ranges or [(0.0, duration)]


def stats(areas: list[Area], short: float = 0.5, jump: float = 10.0):
    """How many `areas` are on for less than `short` s, and their jumps:
    (area number from 1, time from, time to, px)."""
    jumps = []
    for i, a in enumerate(areas, 1):
        for (t0, *b0), (t1, *b1) in zip(a.keys, a.keys[1:]):
            d = math.dist(center(b0), center(b1))
            if d > 200 and d > jump * max(b0[2], b0[3]) * (t1 - t0) / 0.1:
                jumps.append((i, t0, t1, round(d)))
    return sum(a.ranges != [] and sum(e - s for s, e in a.ranges) < short for a in areas), jumps


def pairs(old: list[Area], new: list[Area], step: float, duration: float = 0.0):
    """Each area of `old` (numbered from 1) with the area of `new` on for
    longest at the same time, the nearest of those, and how far apart their
    centers are at most, looked at every `step` s: (i, j, px, share of the
    box, time); j is None if no area of `new` is on with it."""
    out = []
    for i, a in enumerate(old, 1):
        best = None
        for j, b in enumerate(new, 1):
            both = [(max(s, s2), min(e, e2)) for s, e in spans(a, duration)
                    for s2, e2 in spans(b, duration) if min(e, e2) > max(s, s2)]
            if both:
                mid = sum(both[0]) / 2
                key = (round(sum(e - s for s, e in both), 6),
                       -math.dist(center(a.rect_at(mid)), center(b.rect_at(mid))))
                if best is None or key > best[0]:
                    best = (key, j, b, both)
        if best is None:
            out.append((i, None, 0, 0.0, None))
            continue
        _, j, b, both = best
        worst = (0, 0.0, both[0][0])
        for s, e in both:
            for k in range(max(1, round((e - s) / step))):
                t = s + (k + 0.5) * step
                ra, rb = a.rect_at(t), b.rect_at(t)
                if (d := round(math.dist(center(ra), center(rb)))) > worst[0]:
                    worst = (d, d / max(ra[2], ra[3], 1), t)
        out.append((i, j, *worst))
    return out


def draw(video: Path, info, a: Area, b: Area, t: float, out: Path):
    """5 frames around `t`, `a` in red and `b` in green, side by side."""
    lo, hi = (min(s for s, _ in spans(x, info.duration)) for x in (a, b))
    first = max(lo, hi)
    last = min(max(e for _, e in spans(x, info.duration)) for x in (a, b))
    f = min(1.0, 640 / info.width)
    tiles = []
    reader = bb.FrameReader(video, info)
    try:
        for dt in (-0.5, -0.2, 0.0, 0.2, 0.5):
            at = min(max(t + dt, first), last)
            got = reader.bgr(at)
            if got is None:
                continue
            img = Image.fromarray(got[0][:, :, ::-1])
            d = ImageDraw.Draw(img)
            for area, colour in ((a, "red"), (b, "lime")):
                x, y, w, h = area.rect_at(at)
                d.rectangle([x, y, x + w, y + h], outline=colour, width=max(2, info.width // 250))
            d.text((8, 8), f"{at:.2f} s", fill="yellow")
            tiles.append(img.resize((round(img.width * f), round(img.height * f))))
    finally:
        reader.close()
    strip = Image.new("RGB", (sum(x.width for x in tiles), tiles[0].height))
    for k, tile in enumerate(tiles):
        strip.paste(tile, (k * tile.width, 0))
    strip.save(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__[__doc__.index("Usage:"):])
    p.add_argument("project", type=Path)
    p.add_argument("other", type=Path, nargs="?", help="a second project of the same video")
    p.add_argument("--short", type=float, default=0.5, metavar="S",
                   help="an area on for less than S s is short (default 0.5)")
    p.add_argument("--jump", type=float, default=10.0, metavar="N",
                   help="a move faster than N box sizes in 0.1 s is a jump (default 10)")
    p.add_argument("--png", type=Path, help="draw the pair that differs most into this PNG")
    p.add_argument("--area", type=int, metavar="N", help="with --png, draw area N instead")
    a = p.parse_args(argv)
    if (a.png or a.area) and not a.other:
        p.error("--png and --area compare two projects: give a second one")
    _, areas, candidates = bb.read_project(a.project)
    video = next((c for c in candidates if c.is_file()), None)
    info = bb.probe(video) if video else None
    projects = [(a.project, areas)] + ([(a.other, bb.read_project(a.other)[1])] if a.other else [])
    for path, found in projects:
        n_short, jumps = stats(found, a.short, a.jump)
        print(f"{path.name}: {len(found)} areas, {n_short} shorter than {a.short:g} s, "
              f"{len(jumps)} jump{'s' * (len(jumps) != 1)}")
        for i, t0, t1, d in jumps:
            print(f"  jump: area {i} at {t0:.2f}-{t1:.2f} s, {d} px")
    if not a.other:
        return 0
    new = projects[1][1]
    paired = pairs(areas, new, 1 / info.fps if info else 1 / 30, info.duration if info else 0.0)
    for i, j, d, share, t in paired:
        print(f"area {i} -> {j}: {d} px apart at most ({share:.0%} of the box) at {t:.2f} s"
              if j else f"area {i}: no area of {a.other.name} is on with it")
    if left := sorted(set(range(1, len(new) + 1)) - {j for _, j, *_ in paired}):
        print(f"areas of {a.other.name} paired with none: {', '.join(map(str, left))}")
    if a.png:
        if info is None:
            print(f"Cannot find the video of {a.project.name}: no PNG.", file=sys.stderr)
            return 1
        if a.area and not 1 <= a.area <= len(paired):
            p.error(f"--area: {a.project.name} has areas 1 to {len(paired)}")
        i, j, _, _, t = (paired[a.area - 1] if a.area else
                         max(paired, key=lambda x: (x[1] is not None, x[3])))
        if j is None:
            print(f"Area {i} has no pair: no PNG.", file=sys.stderr)
            return 1
        draw(video, info, areas[i - 1], new[j - 1], t, a.png)
        print(f"area {i} -> {j} drawn at {t:.2f} s: {a.png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
