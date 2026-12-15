# Command-line interface: design

Approved by the user on 2026-12-15 as proposals P8a and P9a.

## Intent

Let people run blurbox without the window: in scripts, on many videos, on a
server. The AI finds the areas and ffmpeg covers them, with the same results as
the GUI. A project written by the command line opens in the GUI for checking.

## Commands

- `blurbox [video | project]`: opens the GUI, as today.
- `blurbox find VIDEO [-o PROJECT] [--look-for faces|personal-data|number-plates|screens | --prompt TEXT] [--every S | --at T] [--effect blur|pixelate|black] [--provider NAME] [--url URL] [--model M] [--key K] [--force]`
  asks the AI and writes a project (default `<video>_blurbox.json` next to the video).
- `blurbox render PROJECT [-o OUT] [--quality CRF] [--force]` renders a project
  (default output `<video>_covered.<ext>`, as in the GUI).
- `blurbox render VIDEO (--look-for … | --prompt …) [find options] [-o OUT]`: find and render in one go; no project is written.

## Rules

- Default prompt: `--look-for faces`. Default frames: one every 1 s.
  `--at T` asks about the one frame at T, and its areas are always on (as "Current frame" in the GUI).
- Provider names on the command line: ollama, lmstudio, gemini, openai, anthropic,
  openrouter, mistral, groq, other. Unset fields come from the saved AI settings
  (`ai.json`, which the CLI reads and never writes). A provider other than the saved one
  takes its own URL, its own saved key, and needs `--model` (Ollama has a default model).
- Exit codes: 0 done; 1 error (no ffmpeg, video not found, AI or ffmpeg failure);
  2 bad arguments; 3 the AI found nothing to cover, and no file is written.
- Status and progress go to stderr, with a percentage and the time left.
- An existing output is never overwritten without `--force`; an output equal to the input video is refused.
- ffmpeg's notes on converted or dropped streams are printed; the CLI does not ask.
- Ctrl+C stops the job (exit 130) and removes a half-written render.

## Shared with the GUI

The project format, the scan (`scan_video`), the render command and the ffmpeg run
(`run_ffmpeg`) become module functions used by both, so the two cannot drift apart.

## Packaging

- `[project.scripts] blurbox-cli = "blurbox:main"`: on Windows the `blurbox`
  launcher is a GUI one, which shows no output.
- A second Windows executable, `blurbox-cli-<version>-windows-x64.exe`, built with a
  console. On Linux the one executable serves both.

## Non-goals

Drawing areas by coordinates on the command line; editing an existing project;
saving AI settings from the command line.
