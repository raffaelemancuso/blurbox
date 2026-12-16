# <img src="https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/logo.png" alt="" width="48" height="48"> blurbox

A small desktop tool to hide parts of a video, such as faces, number plates
or personal data. Let a face detector on your PC find every face
([Face detection](#face-detection)), a text detector every piece of writing
([Text detection](#text-detection)), an object detector every person,
vehicle or screen ([Object detection](#object-detection)), a plate detector
every number plate ([Plate detection](#plate-detection)), let an AI model find anything you
describe ([Finding areas with AI](#finding-areas-with-ai)), or draw the
rectangles yourself. Then cover each area with a black box, a blur or pixelation, all
the time or only during chosen time ranges. It is a GUI around ffmpeg and
runs on Windows and Linux, as a [ready-made program](#download) or a Python
package, in its window or from the [command line](#command-line).

![blurbox with three areas on a frame of Big Buck Bunny: a face pixelated, a head blurred, eyes covered by a black bar](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/screenshot.png)

*Three areas, each with its own effect and time ranges; the selected one (red,
with resize handles) blurs during the two ranges shown in red on the timeline.
Frame from [Big Buck Bunny](https://peach.blender.org/), © 2008 Blender
Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

## Requirements

- Python 3.11 or newer, except for the [ready-made programs](#download)
- ffmpeg and ffprobe 9 or later on `PATH`, except for the
  [ready-made programs](#download), which include them (they are separate
  programs, not installed with the Python package; see
  [ffmpeg versions](#ffmpeg-versions)). A full
  build is recommended, so the encoders used to keep the source codec
  (libx265, libsvtav1, libvpx-vp9, libopus) are available. On Windows, e.g.
  the "full" build from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/); on
  Linux, your distribution's `ffmpeg` package if it is version 9 or later,
  otherwise a static build from
  [BtbN](https://github.com/BtbN/FFmpeg-Builds/releases) (Ubuntu 24.04's
  package is 6.1)
- Tk: included with Python on Windows and in the ready-made programs; on
  Linux `pacman -S tk` (Arch) or `apt install python3-tk` (Debian/Ubuntu)
- For [Finding areas with AI](#finding-areas-with-ai) only: a vision model,
  run on this PC by Ollama or LM Studio, or a cloud provider's API

### ffmpeg versions

blurbox follows the latest ffmpeg release only (9.1 when this was written)
and refuses to render with an ffmpeg older than 9, which is not tested: the
error names the ffmpeg it found. Git builds, whose version has no release
number (`N-121000-g...`, `2026-11-01-git-...`), are accepted. The tests run
on the latest release, on Windows (Chocolatey's package) and Linux (BtbN's
static build).

## Installing

### Download

Every [release](https://github.com/raffaelemancuso/blurbox/releases/latest)
has a ready-made program for Windows and one for Linux (64-bit), which need
no Python: `blurbox-<version>-windows-x64.zip` and
`blurbox-<version>-linux-x64.zip`. Download one, unzip it anywhere and start
`blurbox.exe` (on Linux, `blurbox`) in its folder; keep the folder whole, as
the program uses the files beside it. They include ffmpeg and
ffprobe, so nothing else needs installing: the latest ffmpeg release, from
[BtbN's builds](https://github.com/BtbN/FFmpeg-Builds) (GPL 3.0; its source
is at [ffmpeg.org](https://ffmpeg.org/download.html)), used even if another
ffmpeg is on `PATH`. The Windows one is about 225 MB to download (525 MB
unzipped) and starts in 2 to 3 s on a laptop (the very first start can take
longer, while Windows checks the new files). The face models of
[Face detection](#face-detection) are downloaded the first time they are
used. For the [command line](#command-line) on Windows, use
`blurbox-cli.exe`, in the same folder.

Windows may warn that the program comes from an unknown publisher, since it
is not signed: choose "More info", then "Run anyway".

### With Python

With [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/), which
put the `blurbox` command on your `PATH` in an environment of its own:

```sh
uv tool install blurbox
# or
pipx install blurbox
```

Then start it, optionally with a video or a project file to open:

```sh
blurbox [video | project.blurbox]
```

On Windows the command starts without a console window.

## Running from a source checkout

```sh
uv run --script blurbox.py [video | project.blurbox]
```

On Windows, `blurbox_shortcut.ps1` creates `blurbox.lnk`,
a shortcut that starts the tool without a console window; add `-Desktop` for
a copy on the Desktop, `-StartMenu` for one in the Start menu, `-FileType`
to open `.blurbox` projects with a double click (for your Windows user only,
no administrator rights needed). Drop a video or a project onto the shortcut
to open it. Rerun the script after reinstalling uv or moving this folder,
since a shortcut and the file type store absolute paths.

## Using it

- **Opening**: File → Open video… or Open project…, or drop a video or a
  `.blurbox` project onto the window. With unsaved changes, blurbox first
  asks whether to save them; with several files dropped, it opens the first.
- **Layout**: the frame and its timeline on the left, the areas and the
  selected one's settings in the sidebar on the right (drag the divider to
  resize it), files, zoom, quality, GPU and Render in the toolbar, messages in the
  status bar. While Find areas or a render runs, the status bar shows how
  far it is and about how long is left, from the time spent so far, with
  a Cancel button. Meanwhile the boxes of the frames answered so far show
  on the frame, with the effect chosen and a cyan outline, each from half a
  step before its frame to half a step after: play or move along the video
  to look at them. When the scan ends, its areas take their place. The theme is light or dark as the system is; the moon
  button or View → Dark theme switches it. Help → Keyboard shortcuts lists
  the keys.
- **Areas**: drag on the frame to draw the selected area, drag inside any
  area to select and move it, drag an edge or corner of the selected area
  (it shows white handles) to resize it, "New area" to add another. The
  mouse cursor shows which of these a drag will do. Each area has its own
  effect, strength and time ranges; with no ranges it is on all the time
  (listed as "always").
- **Selecting and deleting**: Shift+click or Ctrl+click an area on the
  frame to add it to the selection, or to take it out; in the list,
  Ctrl+click does the same and Shift+click selects a run of areas. The
  selected areas are outlined in red; the panel and the resize handles
  stay on one of them. Delete deletes every selected area; Delete all
  (also Area → Delete all areas…) asks first, then deletes them all.
  Ctrl+Z (Area → Undo) brings back the areas of the last deletion or merge.
- **Moving areas** (made by Find areas with Moving areas on) are listed as
  "moving", with their keys: the box at given times, and in a straight line
  between them. The timeline marks the selected one's keys. Drag or resize
  it, or type its position, and it changes at the frame shown: the key at
  that frame moves, or a new key is added there. Merging moving areas gives
  one still area around their ways. An older blurbox opens a project with
  moving areas as still areas around their ways, which cover more but
  nothing less.
- **Merging**: Area → Merge nearby areas… merges every group of areas whose
  rectangles overlap or come within a distance (20 px by default), and
  shows how many areas remain before it does. Area → Merge selected merges
  the areas selected in the list (Ctrl+click, Shift+click). A merged area
  covers the rectangle around its pieces, during all their time ranges,
  with the first one's effect. "Only areas on at the same time", ticked by
  default, merges only areas whose time ranges overlap or touch (an area
  always on is on with every other). Untick it to merge by space alone:
  areas on at different times then merge too, so a merged area can cover
  much more of the frame than its pieces did, for longer. "Keep merged
  areas small", also ticked by default, merges a group only if its
  rectangle is at most 4 times what its pieces cover at every moment it is
  on, so faces spread over the frame or over time never become one large
  rectangle: on a 23 s clip with 227 faces found by AI, 20 px leaves 134
  areas, the largest under 1% of the frame, where without it 27 were left
  and the largest covered a fifth of the frame. Both switches are
  remembered. Merge selected merges whatever you selected. Ctrl+Z undoes
  the last merge, as long as the areas have not changed since.
- **Whole frame**: tick it to make the selected area cover the entire
  picture (e.g. blur everything from 0:12 to 0:15); untick it to get its
  rectangle back.
- **Zoom**: the mouse wheel zooms in and out around the pointer; + and −
  (or the toolbar's magnifiers) zoom around the centre, 0 fits the frame to
  the window and 1 shows it at actual size (100 %). Drag with the right or
  middle mouse button to move around the zoomed frame. From 200 % up the
  video's pixels show as sharp squares, so an edge can be placed on the
  exact pixel.
- **Seeking**: click or drag the timeline, use the step buttons (hold them
  to repeat), or the keys ←/→ (1 s) and Shift+←/→ (one frame). The ⏮
  button or Home goes back to the start.
- **Play** (the ▶ button or Space) plays the video in the window, without
  sound, with the areas and, with Show effect on, their effects. It keeps
  real time by skipping the frames the PC cannot show in time: a 1080p
  60 fps HEVC video with 227 areas showed about 10 frames a second with
  Show effect on, 18 with it off. Space again, or any seek, pauses.
- **Time ranges**: I and O put the current time in Start and End, Enter adds
  the range, a double-click on a range (in the list or on the timeline) edits
  it, and Cancel or Esc discards the edit. The timeline shows the selected
  area's ranges in red, the others' in grey. While a range is being edited,
  drag its edges on the timeline to change them, with the video following
  the edge so you can place it on the exact frame, or drag its middle to
  move it; Update range applies the edit. Outside edit mode the timeline
  only seeks. Each range has its own position: click a range in the list to
  go to its start, then drag, resize or type the position, and only that
  range changes (a still area; a moving area changes at the frame shown, as
  above). A new range starts at the position of the range nearest to it, and
  a range with no position yet takes the first one drawn. The list shows
  "2 places within …" for an area whose ranges are in different places; an
  older blurbox covers the rectangle around them all. The Time ranges
  section comes before the position and effect in the sidebar.
- **Show effect** (E) draws every active area's effect on the frame, using
  the same ffmpeg filters as the render.
- **Numbers** (N) shows each area's number on its outline, and "off" on the
  areas not covering the frame shown. Off, the frame shows only the areas
  covering it, without numbers, and the selected one; a click where a
  hidden area lies is a click on the frame. The switch is remembered.
- **Outlines** (L) draws a yellow outline around every area. Off, the frame
  shows the effect alone, as the render will look; the selected area keeps
  its red outline, and a click on an area still selects it. The switch is
  remembered.
- **Projects**: Ctrl+S saves the areas, quality and position in a
  `.blurbox` file, JSON inside (Ctrl+Shift+S under a new name), Ctrl+O opens
  a project; the `.json` projects of blurbox 0.4.1 and older open too. The
  video is found relative to the project file first, so a folder with both
  can be moved to another PC.

## Finding areas with AI

**Find with AI** in the toolbar (or AI → Find areas…) asks a vision model
what to hide, and adds an area for each thing it finds:

- **Look for**: faces; personal data (names, addresses, phone numbers,
  e-mail addresses, ID and card numbers, signatures); number plates; or
  screens and documents. The choice fills in the prompt, which can be
  edited to ask for anything else, e.g. "the logo on the T-shirt".
- **Frames**: the frame on screen, or the whole video at one frame every
  N seconds (0.5 s by default). An object seen in consecutive frames becomes
  one area, on from half a step before it is first seen to half a step after
  it is last seen; a single frame where the model misses it does not split
  the area. One that moves a lot is split into several areas. With
  the frame on screen only, the areas are on all the time.
- **Follow moving objects** (on by default): a box found within about two
  box sizes of where an object was in the frame before, and of about its
  size, continues that object's area, so a player who runs stays one area
  instead of a new one every frame. When the area would grow too large,
  the next one starts where it ends, so the object stays covered on its way
  between the frames asked about. Off, only boxes that overlap join.
- **Moving areas** (off by default): an object seen in several frames gets
  one area that moves with it, in the preview and the render alike, so it
  covers little more than the object, where a still area covers its whole
  way.
- **Follow them at every frame** (on by default, with Moving areas): between
  the frames asked about, each moving area follows its object frame by
  frame by how it looks, and meets the model's box at each frame asked
  about, so it keeps covering a face that turns or speeds up; it also
  follows it half a step before the first frame and after the last. Off,
  the area goes in a straight line from one frame asked about to the next,
  and a face that turns quickly can slip partly out of it. Following takes
  about 3 s per minute of video for each object on screen at once, on top
  of the model's time.
- **Effect**: blur by default, and each area can be changed afterwards.

The window starts from the defaults set in **AI → Settings…**, which also
holds the model (below) and how many frames go to it at once; its
**Settings…** button opens them too. What you change in Find areas holds
for that scan only.

The areas are a first draft. Check them with Show effect, then move,
resize or delete them as usual. A small model can miss an object or draw a
loose box. Something that moves fast between two sampled frames can slip
out of its area, so use a shorter step, or Follow moving objects, for fast
movement.

### Models and privacy

Any service with an OpenAI-compatible chat API that accepts images works.
Pick it in Provider, in AI → Settings…, which fills in the API URL:

| Provider | Where the frames go |
|---|---|
| Ollama (local), LM Studio (local) | nowhere: the model runs on this PC |
| Google Gemini, OpenAI, Anthropic Claude, OpenRouter, Mistral, Groq | that provider's servers |
| Other (OpenAI-compatible) | the server at the URL you type (vLLM, llama.cpp, DeepSeek…) |

The Model box lists the models the server offers: blurbox asks for them
(the API's `GET /models`) when the settings open and whenever the URL or
the key changes, and says how many it found or why it could not list
them. Pick one, or type a name the server does not list.

With a cloud provider, every sampled frame is sent to its servers, under
its terms. To keep the frames on your PC, install
[Ollama](https://ollama.com/) and download a vision model:

```sh
ollama pull qwen3-vl:4b-instruct   # about 3 GB; qwen3-vl:8b-instruct draws tighter boxes
```

blurbox sends four frames at a time (Requests at a time, in the settings),
and Ollama answers them together: on a
laptop GPU (RTX 4050) `qwen3-vl:4b-instruct` takes about 1.1 s a frame so,
against 3 s one at a time, or about 20 seconds for a 30-second video at one
frame every 2 s. Use the `-instruct` models. Ollama's plain `qwen3-vl` tags
reason before they answer, and take about ten times longer.

To compare models or providers on your own video, press **Test speed** in
AI → Settings: it asks the model, as filled in and not yet saved, about four
frames of the open video (or as many as Requests at a time), and says how
long a frame took and about how long Find areas would take on the whole
video at the step set below, for example "0.54 s a frame: about 2 min 10 s
for the 240 frames of this video, one every 0.5 s". Following moving areas
at every frame adds a little to that. The first request to Ollama also loads
the model, which can take a minute or two: press it again for the real speed.

The AI settings are kept in `%APPDATA%\blurbox\ai.json` on Windows and
`~/.config/blurbox/ai.json` on Linux (readable only by you), never in
project files. So are the API URL, model and API key of each provider:
choosing a provider brings back the ones last used with it (a provider never
used gets its own URL, and "Other" an empty one to type, never the URL of the
provider before), and a key is never sent to another provider. `--provider`
on the command line does the same. With the key field empty, the provider's usual
environment variable is used, and only with the provider's own URL:
`GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`OPENROUTER_API_KEY`, `MISTRAL_API_KEY` or `GROQ_API_KEY`.

## Face detection

![blurbox finding the faces of two actors on a bridge with AI → Face detection, then playing the clip with both faces blurred as they move](https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/face_detection.gif)

*AI → Face detection with YuNet, then the clip played with Show effect on:
each face is an area that moves with it. Clip from
[Tears of Steel](https://mango.blender.org/), © 2012 Blender Foundation,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).*

**AI → Face detection…** finds every face with a face detector that runs on
this PC, with no vision model or server, and adds an area that moves with
each face:

- **Model**: **YuNet-n** (recommended) is fast: about 0.05 to 0.08 s a frame
  at 1080p on a laptop CPU. It finds faces from about 10 pixels wide to
  close-ups, and now and then takes the back of a head for a face.
  **YuNet**, the one OpenCV ships, is a little faster and misses more small
  faces (on a basketball video, YuNet-n found about 5% more), with fewer
  boxes on what is not a face. **YOLOv9t-face** is about 8 times slower,
  since it also looks at the frame in 640-pixel tiles so as not to miss
  small faces, and takes fewer backs of heads for faces.
- **Effect**: blur by default.
- **Box size**: how many times as large as the face found each area is,
  around its center, from 1 to 3: 1.2 by default, 20% larger, so the edges
  of the face stay covered as it moves.
- **Least score**: how sure the model must be that a box is a face, between
  0 and 1, kept for each model: 0.75 for YuNet-n, 0.6 for YuNet and 0.5 for
  YOLOv9t-face by default. Higher, fewer boxes on what is not a face (a
  window, a shirt) and more faces missed; lower, the other way round. On the
  basketball video below, YuNet-n at 0.6 added boxes on windows and shirts,
  and at 0.85 missed faces.
- **Graphics card**: on, the model runs on the graphics card (off by
  default). The Windows program has it for any card (DirectML); installed
  with uv or pipx it needs `blurbox[gpu]` (`uv tool install "blurbox[gpu]"`),
  DirectML on Windows, CUDA on Linux with an NVIDIA card (about 860 MB with
  CUDA's libraries); the Linux program does not have it. Without it the switch
  is greyed out. If the card cannot be used, the CPU looks for the faces and
  the status bar says why. On a laptop with an RTX 4050, YOLOv9t-face was
  about 3 times as fast on the card: 129 s instead of 408 s for the
  basketball video below. YuNet-n gained little (84 s instead of 98 s),
  since reading the video and following the faces stay on the CPU, and on a
  20-second 1280×534 clip it was a little slower (18 s instead of 16 s), for the
  time the card takes to start. The faces found were the same, to a pixel.

The window remembers its choices, in `settings.json`.

It looks at every frame, up to 30 a second (every second frame of a 60 fps
video), with frames larger than 1080p scaled down to it (a 4K frame is
looked at as 1920×1080), and the YuNets also at a third of that size, for faces
close to the camera. Each face becomes a moving area, on from the frame it
is first seen to the last. A face unseen for up to a second (a turn, a hand
in front) stays the same area if it is found again near where it was, and is
followed across the gap by how it looks, as Find areas follows moving areas
(in a straight line if that loses it). The faces show on the frame as they
are found, as in Find areas, and the status bar says how long is left. On a
24-second basketball video at 60 fps, YuNet took about a minute and a half
and covered every face in view, the 30-pixel faces on the bench too. A face
lost for more than a second starts a new area, so there can be many short
areas.

Compared with [Finding areas with AI](#finding-areas-with-ai), it finds
only faces, but looks at every frame instead of one every 0.5 s, so a face
that moves fast stays covered, and no frame leaves the PC.

The first time, blurbox downloads the model into the settings folder
(`%APPDATA%\blurbox\models` on Windows, `~/.config/blurbox/models` on Linux)
and checks it against its SHA-256. YuNet-n and YuNet, 0.3 MB each, are from
[ShiqiYu/libfacedetection.train](https://github.com/ShiqiYu/libfacedetection.train)
(BSD-3-Clause): YuNet is the network of the file OpenCV ships, in a form
that takes frames of any size, and finds the same faces to the pixel.
YOLOv9t-face, 7 MB, is from
[lindevs/yolov9-face](https://github.com/lindevs/yolov9-face) (MIT).

## Text detection

**AI → Text detection…** does for writing what Face detection does for
faces, with a text detector on this PC: every piece of text it finds, at
every frame, becomes an area that moves with it. It has the same Effect,
Box size, Least score (0.6 by default) and Graphics card choices, kept apart
from Face detection's.

It finds text of any kind and cannot tell a name from a shop sign, so it
covers both: use it for documents, screens and signs, then delete the areas
you want to keep (the [Finding areas with AI](#finding-areas-with-ai)
searches "Personal data (text)" and "Screens and documents" ask a vision model
instead, which can tell them apart). In a test it boxed every word of a
program's window and each line of a document down to 10-pixel print, and
followed them as the camera panned: 110 pieces of text in a 10-second 720p
clip, in 49 s on the CPU and 32 s on the graphics card. A sports video is
harder: on the 24-second 1080p basketball video above it covered the
numbers on the shirts only now and then, put boxes on a bench and on the
wall's lettering, and half of its 336 areas lasted less than half a second.
That took 259 s on the CPU and 159 s on the graphics card, with the same
areas.

The model, 2.4 MB, is PaddleOCR's PP-OCRv3 text detector, as
[OpenCV's model zoo](https://huggingface.co/opencv/text_detection_ppocr)
publishes it (Apache-2.0); blurbox downloads it the first time, as the face
models.

## Object detection

**AI → Object detection…** does the same for whole objects, with an object
detector on this PC: tick what to cover, and every one it finds, at every
frame, becomes an area that moves with it.

- **People**, whole: the body of a child, not only the face.
- **Vehicles**: cars, motorbikes, buses and trucks, number plates included.
- **Screens**: TVs and monitors, laptops and phones.

It has the same Effect, Box size, Least score (0.35 by default) and Graphics
card choices, kept apart from the others'. On the 24-second 1080p basketball
video above it covered almost every person, on the court and on the bench,
in 51 areas; someone half out of the frame or blurred by a quick move can be
missed for a moment. That took 135 s on the CPU and 67 s on the graphics
card, with the same areas. On two short laptop videos it followed the
laptop the whole time, closed or open, seen from the front or from behind:
the graphics card was 2.5 and 3.7 times as fast. It can take what looks
like one of its kinds for one: on the Big Buck Bunny frame at the top, it
scored the cartoon squirrel 0.45 as a person. So check the areas.

The model, 36 MB, is Megvii's YOLOX, trained on the 80 kinds of object of
the COCO dataset, as
[OpenCV's model zoo](https://huggingface.co/opencv/object_detection_yolox)
publishes it (Apache-2.0); blurbox downloads it the first time.

## Plate detection

**AI → Plate detection…** does the same for number plates, with a plate
detector on this PC: every plate it finds, at every frame, becomes an area
that moves with it. It has the same Effect, Box size and Least score (0.4 by
default) choices, kept apart from the others', and runs on the CPU only: the
graphics card's DirectML cannot load the model.

It was trained on plates from all over the world, and finds European ones
well. On 11 photos of cars with a readable Italian, French, Belgian,
German, Danish or Dutch plate it found the plate in front in every one,
most at a score of 0.77 to 0.88, and plates a few cars away too, with
almost no boxes on signs or stickers. A small plate seen from the side
scored 0.45, and one a few metres away on a Paris street only 0.23, so it
was missed. On a 28-second 1080p video of a bus at night it covered the
plate whenever the bus faced the camera, in about 70 s on the CPU. It looks
at the whole frame at once, so a plate only a few pixels wide, far down a
street, can be missed. Check the areas.

The model, 18 MB, is
[tinylens' license plate detector](https://huggingface.co/tinylens/license-plate-detector-small)
(small), a D-FINE nano (Apache-2.0) trained on the plates in
[Open Images](https://storage.googleapis.com/openimages/web/index.html)
(annotations CC BY 4.0, photos CC BY 2.0); blurbox downloads it the first
time.

## Command line

The same work without the window, for scripts or a folder of videos:

```sh
blurbox find video.mp4 --look-for faces       # asks the AI, writes video.blurbox
blurbox render video.blurbox                  # writes video_covered.mp4
blurbox render video.mp4 --look-for number-plates -o out.mp4   # both in one go
blurbox render video.mp4 --faces              # Face detection on this PC, no AI model
blurbox render video.mp4 --text               # Text detection on this PC, no AI model
blurbox render video.mp4 --objects people,screens   # Object detection on this PC
blurbox render video.mp4 --plates             # Plate detection on this PC
```

`find` writes a project, which `render` renders and the window opens: open it
there to check the areas before rendering. Each option left out takes its
value from AI → Settings in the window:

- `--look-for faces|personal-data|number-plates|screens`, or `--prompt "..."`
  in your own words; at first, faces.
- `--every S` (one frame every S seconds; at first 0.5) or `--at TIME` (that
  frame only, as `75.5` or `1:15.5`; its areas stay on all the time).
- `--effect blur|pixelate|black`; at first, blur.
- `--provider ollama|lmstudio|gemini|openai|anthropic|openrouter|mistral|groq|other`,
  `--url`, `--model` and `--key`. Another provider brings its own URL and
  saved key, and needs `--model` (Ollama has a default one).

`--faces` finds the faces as [Face detection](#face-detection) does instead
of asking an AI model, and takes the options left out from AI → Face
detection: `--faces yunet-n`, `--faces yunet` or `--faces yolo` (at first,
yunet-n; put it
after the video, since `--faces video.mp4` takes the video for a model),
`--box-size X` from 1 to 3 (at first 1.2), `--least-score S` between 0 and 1
(at first 0.75 for yunet-n, 0.6 for yunet, 0.5 for yolo) and `--effect`. It looks at every
frame, so it takes no `--every`, `--at` or AI model options. With `--gpu`,
the model runs on the graphics card (it needs `blurbox[gpu]`, see Face
detection), whatever the window was left with.

`--text` finds the text as [Text detection](#text-detection) does, with the
same `--box-size`, `--least-score` (at first 0.6), `--effect` and `--gpu`,
taking the options left out from AI → Text detection.

`--objects` finds the objects as [Object detection](#object-detection) does:
`--objects people`, `vehicles` or `screens`, or several joined by commas
(`--objects people,screens`); without a value, those ticked in AI → Object
detection (at first, people). It takes the same `--box-size`,
`--least-score` (at first 0.35), `--effect` and `--gpu`.

`--plates` finds the number plates as [Plate detection](#plate-detection)
does, with the same `--box-size`, `--least-score` (at first 0.4) and
`--effect`, on the CPU: `find` refuses `--gpu` with it.

`render` writes next to the video unless `-o` says where, `--quality`
sets the CRF, and `--gpu` encodes on the graphics card (see Output), and
with `--faces`, `--text` or `--objects` finds them on it too (`--plates`
are still found on the CPU). A
video given to `render` takes the same options as `find`, but needs
`--look-for`, `--prompt`, `--faces`, `--text`, `--objects` or `--plates`.
Neither command replaces an existing file without `--force`. Progress goes to
the error output; `blurbox find --help` and `blurbox render --help` list
every option.

Exit codes: 0 done, 1 error, 2 wrong arguments, 3 nothing found to cover (no
file written). Ctrl+C stops the job and removes a half-written video.

On Windows, type `blurbox-cli` instead of `blurbox` (installed with the Python
package), or `blurbox-cli.exe` in the folder of the ready-made program: the
plain `blurbox` opens without a console, so it would show nothing. On
Linux, `blurbox` does both.

## Output

The render keeps the source's codec family (H.264, HEVC, VP9, AV1), bit depth
and colour metadata (HDR included), every audio track, subtitles and chapters.
Anything the chosen container cannot hold is converted (losslessly where
possible) or left out, and a dialog lists it before rendering starts.

The quality setting is x264/x265-style CRF: lower means better and larger.
The same number looks better with HEVC than with H.264, so 22–24 is usually
enough for HEVC sources.

The GPU switch next to Quality (`--gpu` on the command line) encodes the
video on the graphics card: NVIDIA (NVENC) first, then Intel (Quick Sync).
It is many times faster than the CPU, but at the same Quality the file comes
out larger (about twice, in a test with HEVC). blurbox uses a graphics card
only if it keeps the video's bit depth and colour sampling; otherwise, as
with H.264 10-bit on most cards, or without a graphics card that can, the
CPU encodes and the dialog says so. AMD cards and Linux VAAPI are not
supported yet.

## Development

```sh
uv sync            # creates .venv with the dependencies and pytest
uv run pytest      # the test suite, about a minute
```

`pyproject.toml` repeats the dependencies of the script's inline metadata
(which `uv run --script` and the shortcut use); keep the two in sync.

`tools/build_binary.py` builds the ready-made program for the system it
runs on, as a zipped folder in `dist/`
(`uv run --with pyinstaller python tools/build_binary.py`); the publish
workflow runs it on Windows and Linux for every release.

`tools/face_stats.py` measures the areas of a project, to tune Face
detection on a real video: how many, how many are on for less than 0.5 s,
and the jumps (a box handed from one face to another). Given the project
written before a change and the one written after, it pairs their areas,
says how far apart each pair gets, and with `--png` draws the frames where
they differ most:

```sh
uv run blurbox find video.mp4 --faces -o before.blurbox
uv run blurbox find video.mp4 --faces -o after.blurbox   # after the change
uv run python tools/face_stats.py before.blurbox after.blurbox --png differ.png
```

`tools/bench_detection.py` times Face, Text, Object and Plate detection: for
each video and detection, `blurbox find` on the CPU and then on the graphics
card (plates on the CPU only), with a table of seconds, speed-up and areas found. Its clock leaves
out the program's start, which the timings above include, so its speed-ups
come out higher (on a laptop video, 5.0 times for screens instead of 2.5).
Run it after updating onnxruntime or the card's driver, or on another PC.
It writes the projects to `bench_detection/`, for `face_stats.py` to
compare the two runs:

```sh
uv run python tools/bench_detection.py video.mp4 --detect faces:yunet-n text objects:people,screens
```

`tools/make_screenshot.py` retakes `docs/screenshot.png` after a change to
the interface, on a hidden desktop, so no window shows while it runs;
`--dialogs DIR` also saves the AI settings, Find areas and Merge nearby
areas windows. Its docstring says how to make the clip it needs.

The tests are in four files:

- `tests/test_logic.py`: time parsing, areas, filtergraphs, the stream
  plan, and the AI prefill (reading model replies, merging detections into
  areas, the settings file, the request against a local stand-in server),
  with no ffmpeg run
- `tests/test_media.py`: builds small videos with ffmpeg once per session,
  then checks probing, frame reading against a plain sequential decode, the
  live preview against the real render frame by frame, 10-bit and HDR
  preservation, and the streams in rendered files
- `tests/test_app.py`: drives the GUI through real Tk events (areas, ranges,
  keys, seeking, projects, the AI dialog and scan with a stand-in model);
  needs a display
- `tests/test_cli.py`: `blurbox find` and `blurbox render` with a stand-in
  model, from the arguments to the rendered file and the exit codes,
  `tools/face_stats.py` and `tools/bench_detection.py`

Tests that need ffmpeg or a display are skipped when these are missing;
`-m "not gui"` or `-m "not media"` deselects them explicitly.
