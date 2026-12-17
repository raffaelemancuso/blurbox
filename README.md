# <img src="https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/logo.png" alt="" width="48" height="48"> blurbox

A small desktop tool to hide parts of a video, such as faces, number plates
or personal data. You draw the rectangles yourself
([Drawing areas by hand](#drawing-areas-by-hand)), or detectors that run on
your PC find faces, text, objects or number plates
([Local autodetection](#local-autodetection)): they are fast and free, and
no frame leaves your PC. A vision model finds anything you describe
([LLM search](#llm-search)). Each area gets a black box, a blur or pixelation,
all the time or only during chosen time ranges. blurbox is a GUI around
ffmpeg for Windows and Linux, as a [ready-made program](#download) or a
Python package, with a [command line](#command-line) too.

![blurbox with three areas on a frame of Big Buck Bunny: a face pixelated, a head blurred, eyes covered by a black bar](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/screenshot.png)

*Three areas, each with its own effect and time ranges; the selected one (red,
with resize handles) blurs during the two ranges shown in red on the timeline.
Frame from [Big Buck Bunny](https://peach.blender.org/), © 2008 Blender
Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

## Requirements

- Python 3.12 or newer, except for the [ready-made programs](#download).
- ffmpeg and ffprobe 9 or later on `PATH`, except for the ready-made
  programs, which include them. A full build is recommended, so the encoders
  that keep the source codec (libx265, libsvtav1, libvpx-vp9, libopus) are
  there: on Windows the "full" build from
  [gyan.dev](https://www.gyan.dev/ffmpeg/builds/); on Linux your
  distribution's package if it is 9 or later, otherwise a static build from
  [BtbN](https://github.com/BtbN/FFmpeg-Builds/releases). blurbox follows
  the latest ffmpeg release and refuses to render with one older than 9.
- Tk: included with Python on Windows; on Linux `pacman -S tk` (Arch) or
  `apt install python3-tk` (Debian/Ubuntu).
- For [LLM search](#llm-search) only: a vision model, run on this PC by
  Ollama or LM Studio, or a cloud provider's API.

## Installing

### Download

Every [release](https://github.com/raffaelemancuso/blurbox/releases/latest)
has a ready-made program for Windows and for Linux (64-bit), which needs no
Python: `blurbox-<version>-windows-x64.zip` and
`blurbox-<version>-linux-x64.zip`. Unzip it anywhere and start `blurbox.exe`
(on Linux, `blurbox`); keep the folder whole. It includes the latest ffmpeg
release, from [BtbN's builds](https://github.com/BtbN/FFmpeg-Builds) (GPL
3.0; its source is at [ffmpeg.org](https://ffmpeg.org/download.html)). On
Windows, `blurbox-cli.exe` in the same folder is the
[command line](#command-line).

Windows may warn that the program comes from an unknown publisher, since it
is not signed: choose "More info", then "Run anyway".

### With Python

```sh
uv tool install blurbox          # or: pipx install blurbox
uv tool install "blurbox[gpu]"   # the same, with detection on the graphics card
blurbox [video | project.blurbox]
```

On Windows the `blurbox` command starts without a console window.

### From source

```sh
uv run --script blurbox.py [video | project.blurbox]
```

On Windows, `blurbox_shortcut.ps1` creates `blurbox.lnk`, a shortcut that
starts blurbox without a console window; drop a video or a project onto it
to open it. Add `-Desktop` or `-StartMenu` for a copy there, `-FileType` to
open `.blurbox` projects with a double click, and `-Gpu` to run blurbox with
onnxruntime-directml, so detection can use the graphics card. Rerun it after
reinstalling uv or moving the folder.

## Using it

- **Open** a video or a `.blurbox` project with File → Open, or drop it onto
  the window.
- **Areas**: drag on the frame to draw the selected area, drag inside an
  area to move it, drag its edges or corners to resize it; "New area" adds
  another. Shift+click or Ctrl+click selects several, "Select all" selects
  every one; a new effect or strength then changes all the selected areas,
  and Delete deletes them.
- **Effect and time ranges**: each area has its own effect (blur, pixelate
  or black box), strength and time ranges. I and O put the current time in
  Start and End, and Enter adds the range. An area with no ranges is on all
  the time. **Whole frame** makes it cover the entire picture.
- **Checking**: Show effect (E) draws the effects on the frame with the same
  ffmpeg filters as the export, and Play (Space) plays the video with them.
  Seek with the timeline, ←/→ (1 s) or Shift+←/→ (one frame).
- **Zoom**: the mouse wheel zooms around the pointer, 0 fits the frame to
  the window and 1 shows it at actual size; drag with the right or middle
  button to move around.
- **Merging**: Area → Merge nearby areas… joins the areas that overlap or
  come close; Area → Merge selected joins the selected ones. Ctrl+Z undoes
  the last deletion or merge.
- **Projects**: Ctrl+S saves the areas in a `.blurbox` file (JSON). The video
  is looked for next to the project first, so a folder with both can move to
  another PC.
- **Export…**, in the toolbar or the File menu, opens the Export window: the
  file to write, its Quality, encoding on the graphics card, and what the
  file keeps or leaves out; Export writes it (see [Output](#output)).

Help → Keyboard shortcuts lists every key.

## Drawing areas by hand

![blurbox with the mouse drawing three areas on a train departure board, a black box on a phone number, a pixelated face on a poster and the blurred train numbers, then playing the clip with them](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/drawing_areas.gif)

*Three areas drawn with the mouse: for each, pick the effect and drag on the
frame; "New area" starts the next one. With no time ranges, each area covers
its place for the whole clip, and the camera does not move, so the letters
flip under the blur. Clip from
[Trenton Transit Center Solari board video July 2026](https://commons.wikimedia.org/wiki/File:Trenton_Transit_Center_Solari_board_video_July_2026.webm)
by 4300streetcar, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).*

## Local autodetection

![blurbox finding the faces of two actors on a bridge with AI → Face detection, then playing the clip with both faces blurred as they move](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/face_detection.gif)

*AI → Face detection with YuNet, then the clip played with Show effect on:
each face is an area that moves with it. Clip from
[Tears of Steel](https://mango.blender.org/), © 2012 Blender Foundation,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

The AI menu has four detectors that run on this PC, with no server and no
vision model. Each looks at every frame (up to 30 a second) and turns each
thing it finds into an area that moves with it. They are fast (YuNet-n
looks at a 1080p frame in about 0.05 to 0.08 s on the CPU) and free: no account,
no API key, nothing to pay per frame, and no frame leaves your PC.

| Menu item | Finds | Model (licence) | Size | Graphics card |
|---|---|---|---|---|
| AI → Face detection… | faces, from about 10 pixels wide to close-ups | YuNet-n (default) or YuNet, from [ShiqiYu/libfacedetection.train](https://github.com/ShiqiYu/libfacedetection.train) (BSD-3-Clause); YOLOv9t-face, from [lindevs/yolov9-face](https://github.com/lindevs/yolov9-face) (MIT) | 0.3 MB; 7 MB | yes |
| AI → Text detection… | any writing, a name as much as a shop sign | PaddleOCR's PP-OCRv3, from [OpenCV's model zoo](https://huggingface.co/opencv/text_detection_ppocr) (Apache-2.0) | 2.4 MB | yes |
| AI → Object detection… | any of COCO's 80 kinds of object: people, vehicles, screens, animals… | Megvii's YOLOX, from [OpenCV's model zoo](https://huggingface.co/opencv/object_detection_yolox) (Apache-2.0) | 36 MB | yes |
| AI → Plate detection… | number plates of any country | [tinylens' license plate detector](https://huggingface.co/tinylens/license-plate-detector-small) (small), a D-FINE nano (Apache-2.0) trained on [Open Images](https://storage.googleapis.com/openimages/web/index.html) (annotations CC BY 4.0, photos CC BY 2.0) | 18 MB | no |

Each window has:

- **Effect**: blur by default.
- **Box size**: how many times as large as the thing found each area is,
  from 1 to 3 (1.2 by default), so its edges stay covered as it moves.
- **Least score**: how sure the model must be, from 0 to 1: higher, fewer
  wrong boxes and more things missed.
- **Graphics card**: runs the model on the graphics card. The Windows
  program has it (DirectML); installed with Python it needs `blurbox[gpu]`
  (DirectML on Windows, CUDA on Linux with an NVIDIA card); from source, the
  shortcut made with `-Gpu`. Without it the switch is greyed out. Plate
  detection always runs on the CPU.

To try the settings, **Find in this frame** looks in the frame on screen
only and shows what it finds there with the effect and, with Outlines on,
a cyan outline, without adding areas; the window stays open, so you can change the settings
and try again. **Find in the whole video** adds the areas.

Face detection also lets you pick the model: YuNet-n finds the smallest
faces, YuNet misses more of them, and YOLOv9t-face is about 8 times slower
but takes fewer backs of heads for faces. Object detection lists COCO's 80
kinds of object: click a kind to choose it, and again to leave it out; every
kind chosen is covered (person by default).

The models are downloaded the first time they are used, into
`%APPDATA%\blurbox\models` on Windows or `~/.config/blurbox/models` on
Linux, and checked against their SHA-256. Each window remembers its choices.
Detectors make mistakes, such as a shirt taken for a face or a sign for a
name: check the areas with Show effect before exporting.

![blurbox finding the writing on a train departure board with AI → Text detection, then playing the clip with every line blurred as the letters flip](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/text_detection.gif)

*AI → Text detection on a departure board: each line of writing, the poster
and the sticker above it become areas that stay blurred as the letters flip.
Clip from
[Trenton Transit Center Solari board video July 2026](https://commons.wikimedia.org/wiki/File:Trenton_Transit_Center_Solari_board_video_July_2026.webm)
by 4300streetcar, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).*

![blurbox finding the people and cars at a street crossing with AI → Object detection, then playing the clip with each of them blurred as they move](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/object_detection.gif)

*AI → Object detection with people and vehicles at a crossing in Toronto:
each walker and each car is an area that moves with it. Clip from
[DiagonalCrosswalkYongeDundas](https://commons.wikimedia.org/wiki/File:DiagonalCrosswalkYongeDundas.webm)
by Raysonho @ Open Grid Scheduler / Grid Engine,
[CC0](https://creativecommons.org/publicdomain/zero/1.0/).*

![blurbox finding the number plate of a bus at night with AI → Plate detection, then playing the clip with the plate blurred as the bus comes closer](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/plate_detection.gif)

*AI → Plate detection on a bus at night: the plate stays blurred as the bus
comes closer. The box on the bus company's name is a mistake to delete.
Clip from
[92A Kaisermühlen-VIC](https://commons.wikimedia.org/wiki/File:92A_Kaiserm%C3%BChlen-VIC.webm)
by Tokfo, [CC0](https://creativecommons.org/publicdomain/zero/1.0/), cropped
around the bus.*

## LLM search

**LLM search** in the toolbar (or AI → LLM search…) asks a vision model
what to hide, and adds an area for each thing it finds:

- **Look for**: faces; personal data (names, addresses, phone numbers,
  e-mail addresses, ID and card numbers, signatures); number plates; or
  screens and documents. The choice fills in the prompt, which you can edit
  to ask for anything else, e.g. "the logo on the T-shirt".
- **Frames**: the frame on screen, or the whole video at one frame every N
  seconds (0.5 s by default). Something seen in consecutive frames becomes
  one area.
- **Follow moving objects** (on by default): a box near where an object was
  in the frame before continues its area, so a person who moves stays one
  area.
- **Moving areas** (off by default): each object gets one area that moves
  with it, instead of a still area that covers its whole way.
- **Effect**: blur by default.

The window starts from the defaults in **AI → LLM settings…**, which also
holds the provider and the model. The areas are a first draft: a small model
can miss an object or draw a loose box, and something that moves fast
between two sampled frames can slip out of its area, so use a shorter step
for fast movement.

### Models and privacy

Any service with an OpenAI-compatible chat API that accepts images works.
Pick it in Provider, in AI → LLM settings…, which fills in the API URL and
lists the models the server offers:

| Provider | Where the frames go |
|---|---|
| Ollama (local), LM Studio (local) | nowhere: the model runs on this PC |
| Google Gemini, OpenAI, Anthropic Claude, OpenRouter, Mistral, Groq | that provider's servers |
| Other (OpenAI-compatible) | the server at the URL you type (vLLM, llama.cpp, DeepSeek…) |

With a cloud provider, every sampled frame is sent to its servers, under its
terms. To keep the frames on your PC, install [Ollama](https://ollama.com/)
and a vision model:

```sh
ollama pull qwen3-vl:4b-instruct   # about 3 GB
```

Use the `-instruct` models: Ollama's plain `qwen3-vl` tags reason before
they answer, and take about ten times longer. **Test speed**, in AI → LLM
settings…, asks the model about a few frames of the open video and says how
long LLM search would take on the whole video.

The LLM settings, API keys included, are kept in `%APPDATA%\blurbox\ai.json`
on Windows and `~/.config/blurbox/ai.json` on Linux (readable only by you),
never in project files. Each provider keeps its own URL, model and key, and
a key is never sent to another provider. With the key field empty, the
provider's usual environment variable is used: `GEMINI_API_KEY`,
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`,
`MISTRAL_API_KEY` or `GROQ_API_KEY`.

## Command line

The same work without the window, for scripts or a folder of videos:

```sh
blurbox find video.mp4 --look-for faces       # LLM search, writes video.blurbox
blurbox render video.blurbox                  # writes video_covered.mp4
blurbox render video.mp4 --look-for number-plates -o out.mp4   # both in one go
blurbox render video.mp4 --faces              # Face detection (local autodetection)
blurbox render video.mp4 --text               # Text detection (local autodetection)
blurbox render video.mp4 --objects person,car,cell_phone   # Object detection (local autodetection)
blurbox render video.mp4 --plates             # Plate detection (local autodetection)
```

`find` writes a project, which `render` renders and the window opens, so
you can check the areas before rendering. Each option left out takes its
value from the window's settings.

- `--look-for faces|personal-data|number-plates|screens` or
  `--prompt "..."`: LLM search, at one frame every S seconds (`--every S`)
  or at one frame only (`--at TIME`, as `75.5` or `1:15.5`), with the model
  of `--provider`, `--url`, `--model` and `--key`.
- `--faces [yunet-n|yunet|yolo]`, `--text`, `--objects KINDS` or
  `--plates`: [local autodetection](#local-autodetection), at every frame. `--objects` takes COCO
  names joined by commas, with `_` or a space inside a name (`cell_phone`,
  `"cell phone"`), and the groups `people`, `vehicles` and `screens`. Put
  `--faces` after the video, since `--faces video.mp4` takes the video for
  a model.
- `--box-size X` (1 to 3) and `--least-score S` (0 to 1), as in the windows.
- `--gpu`: the model on the graphics card (`find` refuses it with
  `--plates`, which runs on the CPU); with `render`, the video is also
  encoded on the graphics card.
- `--effect blur|pixelate|black`, `-o FILE`, `--quality CRF`, and `--force`
  to replace an existing file.

`blurbox find --help` and `blurbox render --help` list every option.
Progress goes to the error output. Exit codes: 0 done, 1 error, 2 wrong
arguments, 3 nothing found to cover (no file written). Ctrl+C stops the job
and removes a half-written video.

On Windows, type `blurbox-cli` instead of `blurbox` (or `blurbox-cli.exe` in
the ready-made program's folder): the plain `blurbox` starts without a
console, so it would show nothing.

## Output

The exported video keeps the source's codec family (H.264, HEVC, VP9, AV1),
bit depth and colour metadata (HDR included), every audio track, subtitles
and chapters. What the chosen container cannot hold is converted (losslessly
where possible) or left out, and the Export window lists it as you choose
the file.

Quality is an x264/x265-style CRF: lower means better and larger; 22 to 24
is usually enough for HEVC sources.

Graphics card, in the Export window (`--gpu` on the command line), encodes
on the graphics card, NVIDIA (NVENC) first, then Intel (Quick Sync): many
times faster, but the file comes out larger at the same Quality. If the card
cannot keep the video's bit depth and colour sampling, the CPU encodes and
the Export window says so. AMD cards and Linux VAAPI are not supported yet.

## Development

```sh
uv sync            # creates .venv with the dependencies and pytest
uv run pytest      # the test suite, about a minute and a half
```

`pyproject.toml` repeats the dependencies of the script's inline metadata
(which `uv run --script` and the shortcut use): keep the two in sync.

- `tools/build_binary.py` builds the ready-made program for the system it
  runs on, as a zip in `dist/`
  (`uv run --with pyinstaller python tools/build_binary.py`); the publish
  workflow runs it for every release.
- `tools/face_stats.py` measures the areas of a project, and compares two
  projects of the same video, e.g. before and after a change to Face
  detection.
- `tools/bench_detection.py` times Face, Text, Object and Plate detection on
  the CPU and on the graphics card.
- `tools/make_screenshot.py` retakes `docs/screenshot.png` on a hidden
  desktop, and with `--dialogs DIR` the main windows; retake it whenever the
  interface changes.
- `tools/make_drawing_gif.py` remakes `docs/drawing_areas.gif`, the areas
  drawn by hand, and `tools/make_detection_gif.py
  --detect faces|text|objects:KINDS|plates` the four GIFs of local
  autodetection, from their clips (the docstring of make_detection_gif.py
  says how to cut them).
- `tools/remake_docs.py` runs them all for the screenshot and the five GIFs,
  in about 9 minutes, and says which files changed (`--only` for some of
  them).

The tests are in `tests/`: `test_logic.py` (no ffmpeg), `test_media.py`
(small videos made with ffmpeg), `test_app.py` (the window, through real Tk
events) and `test_cli.py` (the command line). Tests that need ffmpeg or a
display are skipped when these are missing; `-m "not gui"` or
`-m "not media"` leaves them out.
