# AI prefill and native binaries: design

Approved 2026-12-15 (choices P1a, P2, P3a, P4 dropped, P5a, P6).

## Intent

Drawing every area by hand is slow when a video shows many faces, number
plates or bits of personal data. A vision language model can find them and
pre-fill the areas, which the user then checks and adjusts. The user also
wants downloadable programs for Windows and Linux, for people who do not
use Python.

## Goals

- "AI → Find areas…" sends frames and a prompt to a vision model and adds
  one ordinary area per object found.
- Ready-made prompts (faces, personal data, number plates, screens and
  documents), editable before the scan.
- Many models: any provider with an OpenAI-compatible chat API, cloud or
  local (Ollama, LM Studio).
- Single-file executables for Windows and Linux, attached to each GitHub
  release.

## Non-goals

- Areas that move. Areas stay fixed rectangles: a moving object becomes one
  or more fixed areas with time ranges.
- Bundling ffmpeg in the executables (P4 dropped): it stays a separate
  requirement on PATH.
- Bundling a model. The model runs at the provider, or in Ollama or LM
  Studio on the user's PC.

## Anti-goals

- Frames sent to a cloud service without the user knowing it. The dialog
  and the README say where the frames go, and point to the local options.
- An API key written into a project file, which people share with the
  video.

## Approaches considered

- **OpenAI-compatible chat API, through the standard library (chosen,
  P1a).** It needs no new dependency. It covers OpenAI, Gemini, Claude,
  Mistral, Groq and OpenRouter in the cloud, and Ollama, LM Studio and
  llama.cpp locally.
- **litellm (P1b, not chosen).** It would add about 60 packages and about
  100 MB to each executable, and slow the start. Its PyPI releases 1.82.7
  and 1.82.8 carried malware on 2026-03-24.
- **A local detector (YOLO-World, OWLv2 on onnxruntime): dropped.** Its
  boxes are accurate, but it cannot follow a prompt such as "personal data",
  and it is heavy to ship.

## Design

- **Dialog.** It has these fields:
  - a preset prompt, which fills an editable text field;
  - the scope: the current frame, or the whole video at one frame every
    N s (1 s by default);
  - the provider: a list that fills the API URL, editable;
  - the model and the API key;
  - the effect of the new areas: blur by default.
- **Settings (P5a).** Provider, URL, model and key are kept in
  `%APPDATA%\blurbox\ai.json` on Windows and
  `$XDG_CONFIG_HOME/blurbox/ai.json` (or `~/.config/blurbox/ai.json`) on
  Linux, with mode 0600. They are never kept in the project. With the key
  field empty, the provider's usual environment variable is used.
- **Request.** One chat completion per frame:
  - the frame is scaled to at most 1024 px on its long side and sent as a
    base64 JPEG;
  - the prompt asks for a JSON list of
    `{"label", "box_2d": [ymin, xmin, ymax, xmax]}`, scaled 0–1000;
  - the first JSON list in the reply is parsed;
  - 4 requests run at a time.
- **From detections to areas.**
  - The detections are linked from sample to sample: a box joins the open
    track whose last box it overlaps most (IoU ≥ 0.3). A track that misses a
    sample is closed.
  - Each track becomes one area. Its rectangle is the union of the track's
    boxes plus a 10 % margin. Its range runs from the first sample minus
    half the step to the last sample plus half the step, clipped to the
    video.
  - A track whose union would grow past 4 times its mean box area is split
    into a new area.
  - With the current frame as the scope, the areas have no ranges, so they
    are always on.
- **While it runs.** The progress bar and Cancel in the status bar, as for
  the render. The areas are added when the scan ends.
- **Executables (P3a).** One file per system, built with PyInstaller by
  GitHub Actions on each `v*` tag (Windows, and Ubuntu 22.04 for an older
  glibc) and attached to the GitHub release. They are tried locally first:
  on Windows, and on Linux in Docker.
- **Publishing (P6).** Once everything is tested: push blurbox, tag v0.4.0
  (PyPI and the GitHub release with the executables), and push the website
  with the updated blurbox page.

## Left to the builder

The preset prompt texts, the layout of the dialog, and the exact PyInstaller
options.
