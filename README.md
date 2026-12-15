# <img src="https://raw.githubusercontent.com/raffaelemancuso/blurbox/master/docs/logo.png" alt="" width="48" height="48"> blurbox

A small desktop tool to hide parts of a video, such as faces, number plates
or personal data. Let an AI model find them for you
([Finding areas with AI](#finding-areas-with-ai)), or draw the rectangles
yourself. Then cover each area with a black box, a blur or pixelation, all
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
- ffmpeg and ffprobe on `PATH` (they are separate programs, not installed
  with blurbox): the latest release is recommended, 5.1 is the minimum (see
  [ffmpeg versions](#ffmpeg-versions)). A full build is recommended, so the
  encoders used to keep the source codec (libx265, libsvtav1, libvpx-vp9,
  libopus) are available. On Windows, e.g. the "full" build from
  [gyan.dev](https://www.gyan.dev/ffmpeg/builds/); on Linux, your
  distribution's `ffmpeg` package
- Tk: included with Python on Windows and in the ready-made programs; on
  Linux `pacman -S tk` (Arch) or `apt install python3-tk` (Debian/Ubuntu)
- For [Finding areas with AI](#finding-areas-with-ai) only: a vision model,
  run on this PC by Ollama or LM Studio, or a cloud provider's API

### ffmpeg versions

- **Recommended: the latest release** (9.0 when this was written). The
  tests run on 9.0 (Windows) and 6.1 (Ubuntu 24.04's package).
- **Minimum: 5.1.** The render passes `-fps_mode passthrough`, an option
  ffmpeg 5.1 introduced; older versions (e.g. 4.4 in Ubuntu 22.04) refuse
  the render command.
- **5.1 to 7.0.x work, with blurbox 0.1.3 or newer.** Without that option,
  these versions repeat the first frame of a video whose audio starts
  before it (common in MPEG-TS recordings), so the whole rendered video
  lands one frame late against the audio and the preview. Measured on the
  gyan.dev builds: 6.1.1, 7.0 and 7.0.2 repeat the frame; 7.1, 8.0 and 9.0
  do not. blurbox 0.1.3 passes the option to every version, so the frames
  keep their source times whatever the ffmpeg.

## Installing

### Download

Every [release](https://github.com/raffaelemancuso/blurbox/releases/latest)
has a ready-made program for Windows and one for Linux (64-bit), which need
no Python: `blurbox-<version>-windows-x64.exe` and
`blurbox-<version>-linux-x64`. Download one and start it. On Linux, make it
executable first (`chmod +x blurbox-*-linux-x64`). ffmpeg and ffprobe must
still be on `PATH`. For the [command line](#command-line) on Windows there is
also `blurbox-cli-<version>-windows-x64.exe`.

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
blurbox [video | project.json]
```

On Windows the command starts without a console window.

## Running from a source checkout

```sh
uv run --script blurbox.py [video | project.json]
```

On Windows, `blurbox_shortcut.ps1` creates `blurbox.lnk`,
a shortcut that starts the tool without a console window; add `-Desktop` for
a copy on the Desktop, `-StartMenu` for one in the Start menu. Drop a video or a project onto the shortcut to open
it. Rerun the script after reinstalling uv or moving this folder, since a
shortcut stores absolute paths.

## Using it

- **Layout**: the frame and its timeline on the left, the areas and the
  selected one's settings in the sidebar on the right (drag the divider to
  resize it), files, zoom, quality and Render in the toolbar, messages in the
  status bar. The theme is light or dark as the system is; the moon
  button or View → Dark theme switches it. Help → Keyboard shortcuts lists
  the keys.
- **Areas**: drag on the frame to draw the selected area, drag inside any
  area to select and move it, drag an edge or corner of the selected area
  (it shows white handles) to resize it, "New area" to add another. The
  mouse cursor shows which of these a drag will do. Each area has its own
  effect, strength and time ranges; with no ranges it is on all the time
  (listed as "always").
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
  to repeat), or the keys ←/→ (1 s) and Shift+←/→ (one frame).
- **Time ranges**: I and O put the current time in Start and End, Enter adds
  the range, a double-click on a range (in the list or on the timeline) edits
  it, and Cancel or Esc discards the edit. The timeline shows the selected
  area's ranges in red, the others' in grey. While a range is being edited,
  drag its edges on the timeline to change them, with the video following
  the edge so you can place it on the exact frame, or drag its middle to
  move it; Update range applies the edit. Outside edit mode the timeline
  only seeks.
- **Show effect** (E) draws every active area's effect on the frame, using
  the same ffmpeg filters as the render.
- **Projects**: Ctrl+S saves the areas, quality and position as JSON
  (Ctrl+Shift+S under a new name), Ctrl+O opens a project. The video is found relative to the project file
  first, so a folder with both can be moved to another PC.

## Finding areas with AI

**Find with AI** in the toolbar (or AI → Find areas…) asks a vision model
what to hide, and adds an area for each thing it finds:

- **Look for**: faces; personal data (names, addresses, phone numbers,
  e-mail addresses, ID and card numbers, signatures); number plates; or
  screens and documents. The choice fills in the prompt, which can be
  edited to ask for anything else, e.g. "the logo on the T-shirt".
- **Frames**: the frame on screen, or the whole video at one frame every
  N seconds (1 s by default). An object seen in consecutive frames becomes
  one area, on from half a step before it is first seen to half a step after
  it is last seen; a single frame where the model misses it does not split
  the area. One that moves a lot is split into several areas. With
  the frame on screen only, the areas are on all the time.
- **Effect**: blur by default, and each area can be changed afterwards.

The areas are a first draft. Check them with Show effect, then move,
resize or delete them as usual. A small model can miss an object or draw a
loose box. Something that moves fast between two sampled frames can slip
out of its area, so use a shorter step for fast movement.

### Models and privacy

Any service with an OpenAI-compatible chat API that accepts images works.
Pick it in Provider, which fills in the API URL:

| Provider | Where the frames go |
|---|---|
| Ollama (local), LM Studio (local) | nowhere: the model runs on this PC |
| Google Gemini, OpenAI, Anthropic Claude, OpenRouter, Mistral, Groq | that provider's servers |
| Other (OpenAI-compatible) | the server at the URL you type (vLLM, llama.cpp, DeepSeek…) |

With a cloud provider, every sampled frame is sent to its servers, under
its terms. To keep the frames on your PC, install
[Ollama](https://ollama.com/) and download a vision model:

```sh
ollama pull qwen3-vl:4b-instruct   # about 3 GB; qwen3-vl:8b-instruct draws tighter boxes
```

On a laptop GPU (RTX 4050) `qwen3-vl:4b-instruct` takes about 4 s a frame:
a minute for a 30-second video at one frame every 2 s. Use the `-instruct`
models. Ollama's plain `qwen3-vl` tags reason before they answer, and take
about ten times longer. Cloud providers get four frames at a time.

Provider, URL and model are remembered for the next time in
`%APPDATA%\blurbox\ai.json` on Windows and `~/.config/blurbox/ai.json` on
Linux (readable only by you), never in project files. So is the API key of
each provider: choosing a provider brings back its own key, and a key is never
sent to another provider. With the key field empty, the provider's usual
environment variable is used, and only with the provider's own URL:
`GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`OPENROUTER_API_KEY`, `MISTRAL_API_KEY` or `GROQ_API_KEY`.

## Command line

The same work without the window, for scripts or a folder of videos:

```sh
blurbox find video.mp4 --look-for faces       # asks the AI, writes video_blurbox.json
blurbox render video_blurbox.json             # writes video_covered.mp4
blurbox render video.mp4 --look-for number-plates -o out.mp4   # both in one go
```

`find` writes a project, which `render` renders and the window opens: open it
there to check the areas before rendering. It takes:

- `--look-for faces|personal-data|number-plates|screens`, or `--prompt "..."`
  in your own words; faces by default.
- `--every S` (one frame every S seconds; 1 by default) or `--at TIME` (that
  frame only, as `75.5` or `1:15.5`; its areas stay on all the time).
- `--effect blur|pixelate|black`; blur by default.
- `--provider ollama|lmstudio|gemini|openai|anthropic|openrouter|mistral|groq|other`,
  `--url`, `--model` and `--key`; by default, the ones last used in the
  window. Another provider brings its own URL and saved key, and needs
  `--model` (Ollama has a default one).

`render` writes next to the video unless `-o` says where, and `--quality`
sets the CRF. A video given to `render` takes the same options as `find`.
Neither command replaces an existing file without `--force`. Progress goes to
the error output; `blurbox find --help` and `blurbox render --help` list
every option.

Exit codes: 0 done, 1 error, 2 wrong arguments, 3 nothing found to cover (no
file written). Ctrl+C stops the job and removes a half-written video.

On Windows, type `blurbox-cli` instead of `blurbox` (installed with the Python
package), or use `blurbox-cli-<version>-windows-x64.exe` from the release: the
plain `blurbox` there opens without a console, so it would show nothing. On
Linux, `blurbox` does both.

## Output

The render keeps the source's codec family (H.264, HEVC, VP9, AV1), bit depth
and colour metadata (HDR included), every audio track, subtitles and chapters.
Anything the chosen container cannot hold is converted (losslessly where
possible) or left out, and a dialog lists it before rendering starts.

The quality setting is x264/x265-style CRF: lower means better and larger.
The same number looks better with HEVC than with H.264, so 22–24 is usually
enough for HEVC sources.

## Development

```sh
uv sync            # creates .venv with the dependencies and pytest
uv run pytest      # the test suite, about 30 s
```

`pyproject.toml` repeats the dependencies of the script's inline metadata
(which `uv run --script` and the shortcut use); keep the two in sync.

`tools/build_binary.py` builds the single-file program for the system it
runs on (`uv run --with pyinstaller python tools/build_binary.py`; add
`--console` for `blurbox-cli`); the publish workflow runs it on Windows and
Linux for every release.

`tools/make_screenshot.py` retakes `docs/screenshot.png` after a change to
the interface; its docstring says how to make the clip it needs.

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
  model, from the arguments to the rendered file and the exit codes

Tests that need ffmpeg or a display are skipped when these are missing;
`-m "not gui"` or `-m "not media"` deselects them explicitly.
