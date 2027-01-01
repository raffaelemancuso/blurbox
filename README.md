# <img src="https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/logo.png" alt="" width="48" height="48"> blurbox

blurbox hides parts of a video, such as faces, number plates or personal
data, under a blur, pixelation or a black box. It runs on Windows, on Linux and
on Macs with an Apple chip, with a window or from the
[command line](#command-line), and uses ffmpeg to write the video.

You say what to hide by creating areas, in any of three ways:

- [by hand](#drawing-areas-by-hand): you draw rectangles on the frame;
- [with a detector on your PC](#local-autodetection), which finds faces,
  text, objects or number plates: fast and free, and no frame leaves your PC;
- [with a vision model](#llm-search), which looks for anything you describe.

An area can stay still or move with what it covers, for the whole video or
only part of it.

![blurbox with three areas on a frame of Big Buck Bunny: a face pixelated, a head blurred, eyes covered by a black bar](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/screenshot.png)

*Three areas, each with its own effect and time ranges. The selected one, in
red, blurs during the two ranges shown in red on the timeline.
Frame from [Big Buck Bunny](https://peach.blender.org/), © 2008 Blender
Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

## Contents

- [Installing](#installing)
  - [Download](#download)
  - [With Python](#with-python)
  - [On a Mac](#on-a-mac)
  - [From source](#from-source)
  - [Requirements](#requirements)
- [Using it](#using-it)
- [Creating areas](#creating-areas)
  - [Drawing areas by hand](#drawing-areas-by-hand)
  - [Local autodetection](#local-autodetection)
    - [Leaving some faces uncovered](#leaving-some-faces-uncovered)
    - [Models and graphics card](#models-and-graphics-card)
  - [LLM search](#llm-search)
    - [Models and privacy](#models-and-privacy)
- [Output](#output)
- [Command line](#command-line)
- [Development](#development)

## Installing

### Download

The simplest way: a ready-made program for 64-bit Windows or Linux, which
needs neither Python nor ffmpeg. Take the file for your system from the
[latest release](https://github.com/raffaelemancuso/blurbox/releases/latest):

| System | File |
|:---|:---|
| Windows | `blurbox-<version>-windows-x64.zip` |
| Ubuntu 22.04 or later, Debian 12 or later | `blurbox-<version>-linux-x64.deb` |
| Fedora | `blurbox-<version>-linux-x64.rpm` |
| Other Linux distributions | `blurbox-<version>-linux-x64.zip` |

**On Windows**, unzip it anywhere, keep the folder whole, and start
`blurbox.exe`. Windows may warn that the program comes from an unknown
publisher, since it is not signed: choose "More info", then "Run anyway". For
the [command line](#command-line), the folder also holds `blurbox-cli.exe`.

**On Ubuntu, Debian and Fedora**, open the package with the software manager,
or install it from a terminal in the folder of the download:

```sh
sudo apt install ./blurbox-<version>-linux-x64.deb   # Ubuntu, Debian
sudo dnf install ./blurbox-<version>-linux-x64.rpm   # Fedora
```

blurbox is then in the applications menu, `.blurbox` projects open with it,
and the `blurbox` command is on `PATH`. To update it, install the package of
the new version in the same way; to remove it, `sudo apt remove blurbox` or
`sudo dnf remove blurbox`.

**On other distributions**, unzip it anywhere, keep the folder whole, and
start `blurbox`.

Every file includes the latest ffmpeg release, from
[BtbN's builds](https://github.com/BtbN/FFmpeg-Builds) (GPL 3.0; its source
is at [ffmpeg.org](https://ffmpeg.org/download.html)).

### With Python

```sh
uv tool install blurbox                  # or: pipx install blurbox
uv tool install -p 3.14 "blurbox[gpu]"   # the same, with detection on the graphics card
blurbox [video | project.blurbox]
```

For the graphics card, `-p 3.14` asks for Python 3.14: the libraries it needs do
not support 3.15 yet, and with Python 3.15 you would get the old blurbox 0.5.0.

See the [requirements](#requirements) first. On Windows the `blurbox` command
starts without a console window.

### On a Mac

There is no ready-made program for Macs, but two commands in the Terminal
install blurbox on one with an Apple chip (M1 or later) and macOS 15 or later.
They need [Homebrew](https://brew.sh):

```sh
brew install ffmpeg uv
uv tool install --managed-python blurbox
```

Then `blurbox` opens the window. If the Terminal does not find it, run
`uv tool update-shell` and open a new Terminal. Keyboard shortcuts use Ctrl,
not Cmd, and detection runs on the CPU, not on the graphics card.

Every change is tested on a Mac automatically, but not by hand: please
[report](https://github.com/raffaelemancuso/blurbox/issues) what does not work.

### From source

```sh
uv run --script blurbox.py [video | project.blurbox]
```

<details>
<summary>A Windows shortcut for the source version</summary>

`blurbox_shortcut.ps1` creates `blurbox.lnk`, a shortcut that starts blurbox
without a console window. Drop a video or a project onto it to open it. Its
options:

- `-Desktop` or `-StartMenu`: a copy of the shortcut there.
- `-FileType`: `.blurbox` projects open with a double click.
- `-Gpu`: blurbox runs with onnxruntime-directml, so detection can use the
  graphics card.

Run it again after reinstalling uv or moving the folder.

</details>

### Requirements

The ready-made programs need nothing else. With Python or from source, you
need:

- **Python** 3.12 or newer.
- **ffmpeg and ffprobe** 9 or later on `PATH`. blurbox follows the latest
  ffmpeg release, and refuses to render with one older than 9.
- **Tk**: included with Python on Windows, and with the Python that the
  commands for a [Mac](#on-a-mac) install; on Linux, `pacman -S tk` (Arch) or
  `apt install python3-tk` (Debian/Ubuntu).

Only [LLM search](#llm-search) also needs a vision model, run on your PC by
Ollama or LM Studio, or reached through a cloud provider's API: this holds
for the ready-made programs too.

<details>
<summary>Which ffmpeg build to choose</summary>

A full build is recommended, since it has the encoders that keep the source
codec (libx265, libsvtav1, libvpx-vp9, libopus):

- Windows: the "full" build from
  [gyan.dev](https://www.gyan.dev/ffmpeg/builds/).
- Linux: your distribution's package if it is 9 or later, otherwise a static
  build from [BtbN](https://github.com/BtbN/FFmpeg-Builds/releases).

</details>

## Using it

1. **Open** a video with File → Open, or drop it onto the window.
2. **Create the areas** to cover: [draw them](#drawing-areas-by-hand), or
   find them with the [AI menu](#creating-areas).
3. **Choose the effect** of each area (blur, pixelate, black box, or None,
   which covers nothing) and its strength.
4. **Check** the result: Show effect (E) draws the effects on the frame as
   they will be exported, and Play (Space) plays the video with them.
5. **Export…**, in the toolbar or the File menu, writes the new video (see
   [Output](#output)).

To cover something only part of the time, give its area one or more **time
ranges**: I and O put the current time in Start and End, and Enter adds the
range. An area with no ranges is on all the time.

Ctrl+S saves the areas in a **project**, a `.blurbox` file (JSON), to go on
later. The video is looked for next to the project first, so a folder with
both can move to another PC.

Some more things you can do:

- **Move in time**: the timeline, ←/→ (1 s) or Shift+←/→ (one frame).
- **Zoom**: the mouse wheel zooms around the pointer; 0 fits the frame to the
  window and 1 shows it at actual size. Drag with the right or middle button
  to move around.
- **Change many areas at once**: Shift+click or Ctrl+click selects several,
  "Select all" every one. A new effect or strength then changes them all, and
  Delete deletes them.
- **Merge areas**: Area → Merge nearby areas… joins those that overlap or
  come close; Area → Merge selected joins the selected ones.
- **Undo**: Ctrl+Z undoes the last deletion or merge.

Help → Keyboard shortcuts lists every key.

## Creating areas

The three ways can be mixed in one project: for example, let Face detection
find the faces, then draw an area on a number plate.

### Drawing areas by hand

Drag on the frame to draw the selected area. Then drag inside it to move it,
or drag its edges or corners to resize it. "New area" adds another, and
**Whole frame** makes an area cover the entire picture.

![blurbox with the mouse drawing three areas on a train departure board, a black box on a phone number, a pixelated face on a poster and the blurred train numbers, then playing the clip with them](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/drawing_areas.gif)

*Three areas drawn with the mouse, each with its own effect. With no time
ranges, each covers its place for the whole clip; the camera does not move,
so the letters flip under the blur. Clip from
[Trenton Transit Center Solari board video July 2026](https://commons.wikimedia.org/wiki/File:Trenton_Transit_Center_Solari_board_video_July_2026.webm)
by 4300streetcar, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).*

### Local autodetection

The AI menu has four detectors that run on your PC: no account, no API key,
nothing to pay, and no frame leaves your PC. Each looks at every frame (up to
30 a second) and turns each thing it finds into an area that moves with it.

![blurbox finding the faces of two actors on a bridge with AI → Face detection, then playing the clip with both faces blurred as they move](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/face_detection.gif)

*AI → Face detection, then the clip played with Show effect on: each face is
an area that moves with it. Clip from
[Tears of Steel](https://mango.blender.org/), © 2012 Blender Foundation,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

| Menu item | Finds |
|---|---|
| AI → Face detection… | faces, from about 10 pixels wide to close-ups |
| AI → Text detection… | any writing, a name as much as a shop sign |
| AI → Object detection… | any of 80 kinds of object: people, vehicles, screens, animals… |
| AI → Plate detection… | number plates of any country |

Each opens a window with these choices, which it remembers:

- **Effect**: blur by default.
- **Box size**: how many times as large as the thing found each area is, from
  1 to 3 (1.2 by default), so its edges stay covered as it moves.
- **Least score**: how sure the model must be, from 0 to 1. Higher means
  fewer wrong boxes, but more things missed.
- **Graphics card**: runs the model on the graphics card, where
  [there is support for it](#models-and-graphics-card).

**Find in this frame** tries the settings on the frame on screen: it shows
what it finds, with a cyan outline while Outlines (L) is on, without adding
areas. **Find in the whole video** adds the areas.

Detectors make mistakes, such as a shirt taken for a face or a sign for a
name: check the areas with Show effect before exporting.

<details>
<summary>See Text, Object and Plate detection at work</summary>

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

</details>

#### Leaving some faces uncovered

Face detection covers every face it finds. To leave someone uncovered:

- **After the search**: select that person's areas and delete them. This is
  the surest way when they have only a few.
- **By their photos**: in the Face detection window, put in **Leave out
  people** a folder of photos of them (JPEG, PNG, WebP or BMP). In each photo
  blurbox takes the largest face. Photos of several people can share a folder.
- **By area**: put in **Leave out areas** the numbers of areas already in the
  list. The face inside each area is not covered, only where the area is at
  that moment. These areas keep their own effect, so give them None.

Use several photos of each person, from the front and from the side: a face
that blurbox does not recognise is covered. In a test on a clip with two
actors, with photos taken from the clip itself, the one left out stayed
uncovered in 98% to 100% of the frames with three photos, and in 86% to 88%
with one. The other actor was always covered.

blurbox can still take someone else for the person in the photos, and leave
them uncovered: check the whole video before you publish it. The command line
has no such choice, and covers every face.

#### Models and graphics card

The models are downloaded the first time they are used, and checked against
their SHA-256.

<details>
<summary>Models, licences, sizes and graphics card support</summary>

| Detection | Model (licence) | Size | Graphics card |
|---|---|---|---|
| Face | YuNet-n (default) or YuNet, from [ShiqiYu/libfacedetection.train](https://github.com/ShiqiYu/libfacedetection.train) (BSD-3-Clause) | 0.3 MB | yes |
| Face | YOLOv9t-face, from [lindevs/yolov9-face](https://github.com/lindevs/yolov9-face) (MIT) | 7 MB | yes |
| Face, to leave out people | SFace, from [OpenCV's model zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) (Apache-2.0) | 39 MB | no |
| Text | PaddleOCR's PP-OCRv3, from [OpenCV's model zoo](https://huggingface.co/opencv/text_detection_ppocr) (Apache-2.0) | 2.4 MB | yes |
| Object | Megvii's YOLOX, from [OpenCV's model zoo](https://huggingface.co/opencv/object_detection_yolox) (Apache-2.0) | 36 MB | yes |
| Plate | [tinylens' license plate detector](https://huggingface.co/tinylens/license-plate-detector-small) (small), a D-FINE nano (Apache-2.0) trained on [Open Images](https://storage.googleapis.com/openimages/web/index.html) (annotations CC BY 4.0, photos CC BY 2.0) | 18 MB | no |

- **Faces**: YuNet-n finds the smallest faces, and looks at a 1080p frame in
  about 0.05 to 0.08 s on the CPU. YuNet misses more small faces. YOLOv9t-face
  is about 8 times slower, but takes fewer backs of heads for faces.
- **Objects**: the list has COCO's 80 kinds. Click a kind to choose it, and
  again to leave it out; every kind chosen is covered (person by default).
- **Graphics card**: the Windows program has it (DirectML). Installed with
  Python, it needs `blurbox[gpu]` (DirectML on Windows, CUDA on Linux with an
  NVIDIA card); from source, the shortcut made with `-Gpu`. Without it the
  switch is greyed out.
- **Where the models are kept**: `%APPDATA%\blurbox\models` on Windows,
  `~/.config/blurbox/models` on Linux and on a Mac.

</details>

### LLM search

**LLM search** in the toolbar (or AI → LLM search…) asks a vision model what
to hide, and adds an area for each thing it finds. Choose:

- **Look for**: faces; personal data (names, addresses, phone numbers, e-mail
  addresses, ID and card numbers, signatures); number plates; or screens and
  documents. The choice fills in the prompt, which you can edit to ask for
  anything else, e.g. "the logo on the T-shirt".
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
holds the provider and the model.

Take the areas as a first draft. A small model can miss an object or draw a
loose box, and something fast can slip out of its area between two sampled
frames: for fast movement, use a shorter step.

#### Models and privacy

Any service with an OpenAI-compatible chat API that accepts images works.
Pick it in **AI → LLM settings…**, which fills in the API URL and lists the
models the server offers:

| Provider | Where the frames go |
|---|---|
| Ollama (local), LM Studio (local) | nowhere: the model runs on your PC |
| Google Gemini, OpenAI, Anthropic Claude, OpenRouter, Mistral, Groq | that provider's servers |
| Other (OpenAI-compatible) | the server at the URL you type (vLLM, llama.cpp, DeepSeek…) |

With a cloud provider, every sampled frame is sent to its servers, under its
terms. To keep the frames on your PC, install [Ollama](https://ollama.com/)
and a vision model:

```sh
ollama pull qwen3-vl:4b-instruct   # about 3 GB
```

Use the `-instruct` models: Ollama's plain `qwen3-vl` tags reason before they
answer, and take about ten times longer. **Test speed**, in AI → LLM
settings…, asks the model about a few frames of the open video and says how
long LLM search would take on the whole video.

<details>
<summary>Where the settings and API keys are kept</summary>

The LLM settings, API keys included, are kept in `%APPDATA%\blurbox\ai.json`
on Windows and `~/.config/blurbox/ai.json` on Linux (readable only by you),
never in project files.

Each provider keeps its own URL, model and key, and a key is never sent to
another provider. With the key field empty, the provider's usual environment
variable is used: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`OPENROUTER_API_KEY`, `MISTRAL_API_KEY` or `GROQ_API_KEY`.

</details>

## Output

The exported video keeps the source's codec family (H.264, HEVC, VP9, AV1),
bit depth and colour metadata (HDR included), every audio track, subtitles
and chapters. What the chosen container cannot hold is converted (losslessly
where possible) or left out, and the Export window lists it as you choose the
file.

- **Quality** is an x264/x265-style CRF: lower means better and larger. For
  HEVC sources, 22 to 24 is usually enough.
- **Graphics card** (`--gpu` on the command line) encodes on the graphics
  card, NVIDIA (NVENC) first, then Intel (Quick Sync): many times faster, but
  the file comes out larger at the same Quality. If the card cannot keep the
  video's bit depth and colour sampling, the CPU encodes and the Export
  window says so. AMD cards and Linux VAAPI are not supported yet.

## Command line

The same work without the window, for scripts or a folder of videos:

```sh
blurbox render video.mp4 --faces              # Face detection, writes video_covered.mp4
blurbox render video.mp4 --text               # Text detection
blurbox render video.mp4 --objects person,car,cell_phone   # Object detection
blurbox render video.mp4 --plates             # Plate detection
blurbox render video.mp4 --look-for number-plates -o out.mp4   # LLM search
```

To check the areas before rendering, split the work in two: `find` writes a
project, which the window opens and `render` renders.

```sh
blurbox find video.mp4 --faces                # writes video.blurbox
blurbox render video.blurbox                  # writes video_covered.mp4
```

On Windows, type `blurbox-cli` instead of `blurbox` (or `blurbox-cli.exe` in
the ready-made program's folder): the plain `blurbox` starts without a
console, so it would show nothing.

Each option left out takes its value from the window's settings.
`blurbox find --help` and `blurbox render --help` list every option.

<details>
<summary>The main options, and the exit codes</summary>

- `--faces [yunet-n|yunet|yolo]`, `--text`, `--objects KINDS` or `--plates`:
  [local autodetection](#local-autodetection), at every frame.
  - Put `--faces` after the video, since `--faces video.mp4` takes the video
    for a model.
  - `--objects` takes COCO names joined by commas, with `_` or a space inside
    a name (`cell_phone`, `"cell phone"`), and the groups `people`,
    `vehicles` and `screens`.
- `--look-for faces|personal-data|number-plates|screens` or `--prompt "..."`:
  [LLM search](#llm-search), at one frame every S seconds (`--every S`) or at
  one frame only (`--at TIME`, as `75.5` or `1:15.5`), with the model of
  `--provider`, `--url`, `--model` and `--key`.
- `--box-size X` (1 to 3) and `--least-score S` (0 to 1), as in the windows.
- `--gpu`: the model on the graphics card (`find` refuses it with `--plates`,
  which runs on the CPU); with `render`, the video is also encoded on the
  graphics card.
- `--effect blur|pixelate|black`, `-o FILE`, `--quality CRF`, and `--force` to
  replace an existing file.

Progress goes to the error output. Exit codes: 0 done, 1 error, 2 wrong
arguments, 3 nothing found to cover (no file written). Ctrl+C stops the job
and removes a half-written video.

</details>

## Development

```sh
uv sync            # creates .venv with the dependencies and pytest
uv run pytest      # the test suite, about two minutes
```

`pyproject.toml` repeats the dependencies of the script's inline metadata
(which `uv run --script` and the shortcut use): keep the two in sync.

<details>
<summary>The tests and the tools</summary>

The tests are in `tests/`. Those that need ffmpeg or a display are skipped
when these are missing; `-m "not gui"` or `-m "not media"` leaves them out.

- `test_logic.py`: no ffmpeg needed.
- `test_sface.py`: the faces left uncovered.
- `test_media.py`: small videos made with ffmpeg.
- `test_app.py`: the window, through real Tk events.
- `test_cli.py`: the command line.

The tools are in `tools/`:

- `build_binary.py` builds the ready-made program for the system it runs on,
  as a zip in `dist/`
  (`uv run --with pyinstaller python tools/build_binary.py`). The publish
  workflow runs it for every release.
- `build_packages.py` then packs the Linux program as a `.deb` and a `.rpm`,
  and `check_package.sh` installs and tries each of them on a clean system,
  in a container (its first lines say how). The publish workflow runs both.
- `face_stats.py` measures the areas of a project, and compares two projects
  of the same video, e.g. before and after a change to Face detection.
- `bench_detection.py` times Face, Text, Object and Plate detection on the
  CPU and on the graphics card.
- `make_screenshot.py` retakes `docs/screenshot.png` on a hidden desktop, and
  with `--dialogs DIR` the main windows. Retake it whenever the interface
  changes.
- `make_drawing_gif.py` remakes `docs/drawing_areas.gif`, the areas drawn by
  hand.
- `make_detection_gif.py --detect faces|text|objects:KINDS|plates` remakes
  the four GIFs of local autodetection, from their clips (its docstring says
  how to cut them).
- `remake_docs.py` runs them all for the screenshot and the five GIFs, in
  about 9 minutes, and says which files changed (`--only` for some of them).

</details>
