"""Time AI > Face, Text, Object and Plate detection on some videos, on this
PC's processor and then on the graphics card.

For each video and each detection given to --detect, `blurbox find` runs on
the CPU and then with --gpu (if blurbox[gpu] is installed and finds a
card; plates on the CPU only); the table gives the seconds each took, the speed-up and the areas
found. The models are downloaded before the clock starts, and the clock
leaves out the program's start (a few seconds, which the README's timings
include), since the runs share one Python process. The other choices
(box size, least score, the face model and the kinds of object when not
given) are those the AI windows keep, as for `blurbox find`. The projects go
to --out, named VIDEO_DETECTION_cpu.blurbox and _gpu.blurbox, for
face_stats.py to compare.

Usage:
    uv run python tools/bench_detection.py video.mp4 other.mov
        --detect faces:yunet-n text objects:people,screens
    uv run python tools/face_stats.py bench_detection/video_faces_yunet-n_cpu.blurbox
        bench_detection/video_faces_yunet-n_gpu.blurbox
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blurbox as bb

HEAD = ("video", "detection", "CPU s", "card s", "speed-up", "areas CPU", "areas card")


def detection(text: str) -> tuple[str, list[str], str]:
    """--detect's WHAT[:VALUE]: its label, `blurbox find`'s options, the model."""
    what, _, value = text.partition(":")
    if what == "objects":
        kinds = ",".join(k.replace(" ", "_") for k in bb._object_kinds(value)) if value else ""
        return (f"objects:{kinds}" if kinds else "objects", ["--objects", *[kinds] * bool(kinds)],
                bb.OBJECT_MODEL)
    if what in ("text", "plates") and not value:
        return what, [f"--{what}"], bb.TEXT_MODEL if what == "text" else bb.PLATE_MODEL
    if what == "faces" and value in ("", *bb.FACES):
        return (text, ["--faces", *[value] * bool(value)],
                bb.FACES[value] if value else bb.face_choices()[0])
    raise argparse.ArgumentTypeError(
        f"give faces, faces:MODEL ({', '.join(bb.FACES)}), text, objects, objects:KINDS or "
        "plates")


def run(video: Path, label: str, options: list[str], where: str, out: Path):
    """The seconds `blurbox find` took and the areas it found, (None, None)
    if it failed; its project goes to `out`, if it found any."""
    project = out / f"{video.stem}_{label.replace(':', '_').replace(',', '_')}_{where}.blurbox"
    print(f"{video.name}, {label}, {where}:", file=sys.stderr, flush=True)
    t0 = time.perf_counter()
    rc = bb.cli(["find", str(video), *options, *["--gpu"] * (where == "gpu"), "--force",
                 "-o", str(project)])
    seconds = time.perf_counter() - t0
    if rc == 3:  # found nothing: no project, so drop one of an earlier run
        project.unlink(missing_ok=True)
        return seconds, 0
    return (seconds, len(bb.read_project(project)[1])) if rc == 0 else (None, None)


def table(rows) -> list[str]:
    """Lines of HEAD and `rows`: (video, detection, CPU s, card s, areas on
    the CPU, areas on the card), None where not run."""
    def num(x, f="{:.1f}"):
        return "-" if x is None else f.format(x)
    cells = [HEAD] + [(v, d, num(cpu), num(gpu), f"{cpu / gpu:.1f}x" if cpu and gpu else "-",
                       num(a, "{}"), num(b, "{}")) for v, d, cpu, gpu, a, b in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(HEAD))]
    return ["  ".join(c.ljust(w) if i < 2 else c.rjust(w)
                      for i, (c, w) in enumerate(zip(r, widths))).rstrip() for r in cells]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog=__doc__[__doc__.index("Usage:"):])
    p.add_argument("videos", type=Path, nargs="+")
    p.add_argument("--detect", type=detection, nargs="+", required=True, metavar="WHAT",
                   help="faces, faces:MODEL, text, objects, objects:KINDS or plates, as "
                        "blurbox find's --faces, --text, --objects and --plates take them")
    p.add_argument("--out", type=Path, default=Path("bench_detection"),
                   help="folder for the projects (default: bench_detection)")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    for _, _, name in a.detect:
        bb.face_model(name)
    places = ["cpu", "gpu"] if bb.gpu_runtime() else ["cpu"]
    if len(places) == 1:
        print("blurbox[gpu] is not installed or finds no graphics card: the CPU only.",
              file=sys.stderr)
    rows = []
    for video in a.videos:
        for label, options, _ in a.detect:
            where = places if label != "plates" else ["cpu"]  # plates: on the CPU only
            (cpu, n_cpu), (gpu, n_gpu) = [run(video, label, options, w, a.out)
                                          for w in where] + [(None, None)] * (2 - len(where))
            rows.append((video.name, label, cpu, gpu, n_cpu, n_gpu))
    print("\n".join(table(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
