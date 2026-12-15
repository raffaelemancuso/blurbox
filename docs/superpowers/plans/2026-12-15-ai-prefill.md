# AI prefill and native executables: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "AI → Find areas…" fills in areas from a vision model's
detections. Single-file executables for Windows and Linux are attached to
each release.

**Architecture:** Everything stays in `blurbox.py`, the project's
single-module layout:

- Pure functions parse the model's reply and merge detections into `Area`s.
- `detect()` makes one OpenAI-compatible chat request with `urllib`.
- An `AiWindow` dialog starts a scan thread. The thread reads frames with
  its own `FrameReader` and reports through the app's event queue, as the
  render does.
- PyInstaller builds the executables in a new release job of
  `publish.yml`.

**Tech Stack:** Python 3.11+, Tk/ttkbootstrap, PyAV, Pillow, `urllib`,
`concurrent.futures`, PyInstaller, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-15-ai-prefill-design.md`

## Global Constraints

- No new runtime dependency: HTTP through `urllib.request`, JSON through
  `json`.
- Image sent: at most 1024 px on its long side, JPEG, as a
  `data:image/jpeg;base64,...` URL.
- Box format asked for: `{"label": str, "box_2d": [ymin, xmin, ymax, xmax]}`,
  scaled 0–1000.
- Tracking: IoU ≥ 0.3 links a box to a track. A track that misses a sample
  closes. Margin: 10 % of the union's width and height on each side. A
  track splits when its union exceeds 4 × its mean box area.
- 4 requests at a time. Default step: 1 s. Default effect of new areas:
  blur.
- Settings: `%APPDATA%\blurbox\ai.json` on Windows, else
  `$XDG_CONFIG_HOME/blurbox/ai.json` or `~/.config/blurbox/ai.json`. Mode
  0600 on POSIX. Never written to the project file.
- Version 0.4.0. Keep the inline script metadata and `pyproject.toml` in
  sync (no new dependency, so nothing changes there).
- Executables: PyInstaller `--onefile --windowed`, icon `docs/logo.ico`,
  named `blurbox-<version>-windows-x64.exe` and
  `blurbox-<version>-linux-x64`. Linux is built on Ubuntu 22.04.

## Review Focus

- A model that wraps its JSON in ```json fences or prose, or answers `[]`
  or "none found": it must parse to the right boxes or to no boxes, never
  crash (Task 1 test).
- Boxes with swapped corners or outside 0–1000: they are clamped and
  ordered, and degenerate ones are dropped (Task 1 test).
- A provider error (401, wrong model, server down): the scan stops with
  the server's message in a dialog, adds no areas, and the app stays usable
  (Task 3 test).
- Cancel during a scan: no areas are added, and the status bar says it was
  cancelled (Task 3 test).
- A rotated video: boxes are found on the displayed (rotated) frame, so
  they map onto display pixels. `FrameReader.get` already rotates (its
  existing tests on the rotated clip cover it), so the scan must read
  frames through it.

---

### Task 1: Reply parsing and tracking (pure logic)

**Files:**
- Modify: `blurbox.py`, after `build_render_cmd`, in a new "AI prefill"
  section
- Test: `tests/test_logic.py`

**Interfaces:**
- Produces:
  - `parse_boxes(text: str, width: int, height: int) -> list[tuple[int, int, int, int]]`
    returns (x, y, w, h) in video pixels.
  - `merge_detections(samples: list[tuple[float, list[tuple[int, int, int, int]]]], step: float, duration: float, width: int, height: int) -> list[tuple[tuple[int, int, int, int], tuple[float, float]]]`
    returns (rect, (start, end)) per area. Each sample is (time, boxes).

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_boxes_reads_json_in_any_wrapping():
    reply = 'Found:\n```json\n[{"label": "face", "box_2d": [100, 200, 300, 400]}]\n```'
    assert bb.parse_boxes(reply, 1000, 500) == [(200, 50, 200, 100)]
    assert bb.parse_boxes("[]", 1000, 500) == []
    assert bb.parse_boxes("No faces here.", 1000, 500) == []

def test_parse_boxes_orders_clamps_and_drops():
    reply = '[{"box_2d": [400, 300, 100, -50]}, {"box_2d": [10, 10, 10, 900]}, {"label": "x"}]'
    assert bb.parse_boxes(reply, 1000, 1000) == [(0, 100, 300, 300)]

def test_merge_follows_a_box_across_samples():
    still = (100, 100, 50, 50)
    areas = bb.merge_detections([(0.0, [still]), (1.0, [(105, 100, 50, 50)]), (2.0, [])],
                                step=1.0, duration=10.0, width=640, height=360)
    assert len(areas) == 1
    (x, y, w, h), (s, e) = areas[0]
    assert (s, e) == (0.0, 1.5)
    assert x <= 100 and y <= 100 and x + w >= 155 and y + h >= 150  # union plus margin

def test_merge_splits_far_moves_and_separate_objects():
    left, right = (0, 0, 40, 40), (500, 300, 40, 40)
    areas = bb.merge_detections([(0.0, [left, right]), (1.0, [right]), (2.0, [left])],
                                step=1.0, duration=2.0, width=640, height=360)
    assert sorted(r for _, r in areas) == [(0.0, 0.5), (0.0, 1.5), (1.5, 2.0)]

def test_merge_splits_a_track_that_sweeps_the_frame():
    walk = [(float(t), [(t * 20, 0, 40, 40)]) for t in range(10)]  # overlaps step to step
    areas = bb.merge_detections(walk, 1.0, 10.0, 640, 360)
    assert len(areas) > 1 and all(w < 240 for (_, _, w, _), _ in areas)
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_logic.py -k "parse_boxes or merge" -q`
Expected: FAIL, `AttributeError: module 'blurbox' has no attribute 'parse_boxes'`.

- [ ] **Step 3: Implement both functions**

`parse_boxes`: take the text from the first `[` to the last `]`, and try
`json.loads`. On failure, or if the result is not a list, return `[]`.
Keep the items whose `box_2d` is 4 numbers. Order and clamp each to
0–1000, scale y by height/1000 and x by width/1000, and drop boxes under
2 px.

`merge_detections`:

```
tracks = []  # each: {"boxes": [...], "first": t, "last": t, "open": bool}
for t, boxes in samples (sorted by t):
    for each open track, find its best-IoU unused box in this sample;
    if IoU >= 0.3 and union(track + box) area <= 4 * mean box area: extend;
    elif IoU >= 0.3: close it, start a new track from the box;
    open tracks with no box this sample: close;
    unused boxes: new tracks
rect = union of track boxes, grown by 10 % of its w and h on each side, clipped to the frame
range = (max(0, first - step/2), min(duration, last + step/2))
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_logic.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "AI prefill: parse model replies and merge detections into areas" -- blurbox.py tests/test_logic.py`

### Task 2: Settings and the model request

**Files:**
- Modify: `blurbox.py`, "AI prefill" section
- Test: `tests/test_logic.py`, using a local `http.server` on a thread

**Interfaces:**
- Produces:
  - `AI_PROVIDERS: dict[str, tuple[str, str]]` maps a provider name to
    (base URL, key environment variable). Entries: OpenAI
    `https://api.openai.com/v1` `OPENAI_API_KEY`; Google Gemini
    `https://generativelanguage.googleapis.com/v1beta/openai`
    `GEMINI_API_KEY`; Anthropic Claude `https://api.anthropic.com/v1`
    `ANTHROPIC_API_KEY`; OpenRouter `https://openrouter.ai/api/v1`
    `OPENROUTER_API_KEY`; Mistral `https://api.mistral.ai/v1`
    `MISTRAL_API_KEY`; Groq `https://api.groq.com/openai/v1`
    `GROQ_API_KEY`; Ollama (local) `http://localhost:11434/v1` `""`;
    LM Studio (local) `http://localhost:1234/v1` `""`.
  - `AI_PRESETS: dict[str, str]` maps a name to a prompt. Entries: Faces,
    Personal data (text), Number plates, Screens and documents.
  - `AI_DEFAULTS = {"provider": "Ollama (local)", "url": "http://localhost:11434/v1", "model": "qwen2.5vl:7b", "key": ""}`
  - `ai_settings_path() -> Path`, `load_ai_settings() -> dict`,
    `save_ai_settings(s: dict) -> None`
  - `detect(img: Image.Image, prompt: str, s: dict, timeout: float = 120) -> list[tuple[int, int, int, int]]`
    sends the image, returns `parse_boxes(reply, *img.size)`, and raises
    `RuntimeError(server message)` on an HTTP or network error.

- [ ] **Step 1: Write the failing tests**

```python
def test_ai_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path)); monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert bb.load_ai_settings() == bb.AI_DEFAULTS
    bb.save_ai_settings({**bb.AI_DEFAULTS, "model": "m", "key": "k"})
    assert bb.load_ai_settings()["model"] == "m" and bb.ai_settings_path().is_relative_to(tmp_path)

def test_detect_sends_an_openai_request(fake_api):  # fixture: records the request, replies with `fake_api.reply`
    fake_api.reply = '[{"label": "face", "box_2d": [0, 0, 500, 500]}]'
    img = Image.new("RGB", (2000, 1000))
    s = {**bb.AI_DEFAULTS, "url": fake_api.url, "model": "m", "key": "sk-1"}
    assert bb.detect(img, "find faces", s) == [(0, 0, 1000, 500)]
    req = fake_api.requests[0]
    assert req["path"] == "/chat/completions" and req["auth"] == "Bearer sk-1"
    content = req["body"]["messages"][0]["content"]
    assert req["body"]["model"] == "m"
    assert any(c.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,") for c in content)
    assert "find faces" in json.dumps(content)

def test_detect_reports_the_server_error(fake_api):
    fake_api.status, fake_api.reply = 401, '{"error": {"message": "bad key"}}'
    with pytest.raises(RuntimeError, match="bad key"):
        bb.detect(Image.new("RGB", (10, 10)), "p", {**bb.AI_DEFAULTS, "url": fake_api.url})
```

The `fake_api` fixture goes in `tests/test_logic.py`. It runs
`http.server.ThreadingHTTPServer` on port 0. It answers every POST with
`{"choices": [{"message": {"content": reply}}]}`, or with the raw `reply`
when `status != 200`. It records the path, the `Authorization` header and
the JSON body.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_logic.py -k "ai_settings or detect" -q`
Expected: FAIL, no attribute `load_ai_settings`.

- [ ] **Step 3: Implement**

- The key falls back to the provider's environment variable when the field
  is empty.
- Send `Authorization` only when there is a key.
- Send `temperature: 0`.
- Downscale a copy of the image with `thumbnail((1024, 1024))`, and parse
  against the original size, because the boxes are relative.
- The prompt text sent is the user's prompt plus a fixed instruction:
  return only a JSON list of `{"label", "box_2d": [ymin, xmin, ymax, xmax]}`
  scaled 0–1000, or `[]`.
- On `HTTPError`, read the body and use `error.message` if it is there.
  On `URLError`, use its reason.
- `save_ai_settings` writes the file and calls `os.chmod(path, 0o600)`
  (POSIX only).

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_logic.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "AI prefill: settings file and the OpenAI-compatible request" -- blurbox.py tests/test_logic.py`

### Task 3: The dialog and the scan

**Files:**
- Modify: `blurbox.py`
  - `AiWindow(tk.Toplevel)` after `FfmpegWindow`
  - `App`: menu entry, `find_areas`, `_scan`, the `_poll` branches
    `ai_progress` and `ai_done`, `cancel` and `close` for a running scan
  - the module docstring
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `detect`, `merge_detections`, `load_ai_settings`,
  `save_ai_settings`, `AI_PROVIDERS`, `AI_PRESETS`
- Produces:
  - `App.find_areas()` opens `AiWindow`.
  - `App.start_scan(prompt: str, s: dict, step: float | None, mode: str)`
    starts the scan; `step=None` means the current frame.
  - The scan thread posts `("ai_progress", percent)` and then
    `("ai_done", result, cancelled)`. `result` is a list of
    `(rect, range | None)`, or an `Exception`.
  - `self.scan_cancel: threading.Event | None`

- [ ] **Step 1: Write the failing tests**

```python
def scan(app, monkeypatch, fake, step):
    monkeypatch.setattr(bb, "detect", fake)
    app.start_scan("faces", dict(bb.AI_DEFAULTS), step, "blur")
    end = time.time() + 20
    while app.scan_cancel is not None and time.time() < end:
        pump(app)

def test_scan_adds_areas_with_ranges(app, monkeypatch):
    calls = []
    def fake(img, prompt, s):
        calls.append(img.size)
        return [(10, 10, 40, 40)]
    scan(app, monkeypatch, fake, 1.0)
    assert len(calls) == 3 and calls[0] == (app.info.width, app.info.height)  # samples at 0, 1, 2 s
    a = app.areas[-1]
    assert a.mode == "blur" and a.ranges == [(0.0, 2.5)] and a.x <= 10 and a.w >= 40

def test_scan_of_the_current_frame_adds_always_on_areas(app, monkeypatch):
    scan(app, monkeypatch, lambda img, p, s: [(10, 10, 40, 40), (200, 100, 30, 30)], None)
    assert len(app.areas) == 2 and all(a.ranges == [] for a in app.areas)

def test_scan_error_and_cancel_add_nothing(app, dialogs, monkeypatch):
    def boom(img, p, s):
        raise RuntimeError("bad key")
    scan(app, monkeypatch, boom, 1.0)
    assert app.areas == [] and "bad key" in dialogs["errors"][-1]
    def slow(img, p, s):
        time.sleep(0.3); return [(10, 10, 40, 40)]
    monkeypatch.setattr(bb, "detect", slow)
    app.start_scan("faces", dict(bb.AI_DEFAULTS), 0.5, "blur")
    pump(app, 0.2); app.cancel()
    while app.scan_cancel is not None:
        pump(app)
    assert app.areas == [] and "Cancelled" in app.status.get()

def test_ai_window_fills_prompt_and_url(app, monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path)); monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    w = bb.AiWindow(app)
    w.preset.set("Number plates"); w._preset_chosen()
    assert "plate" in w.prompt.get("1.0", "end").lower()
    w.provider.set("OpenRouter"); w._provider_chosen()
    assert w.url.get() == "https://openrouter.ai/api/v1"
    w.destroy()
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_app.py -k "scan or ai_window" -q`
Expected: FAIL, no attribute `start_scan`.

- [ ] **Step 3: Implement**

`AiWindow` follows `FfmpegWindow`'s structure. It has:
- a preset combobox and a prompt `Text`;
- the scope as two radiobuttons ("Current frame", "Whole video, one frame
  every [1] s");
- a provider combobox, URL, model, and a key entry (`show="•"`);
- an effect combobox (`MODES`);
- a note saying where the frames go;
- Find and Close buttons.

Find saves the settings and calls `app.start_scan`.

`start_scan` sets the progress bar, shows Cancel through `_set_busy(True)`,
and starts a thread:
- It opens its own `FrameReader(self.video, self.info)` and collects the
  frames at `0, step, 2·step… < duration`, or the shown time for the
  current frame. It reads them one by one, checking `scan_cancel`.
- It runs `detect` through `ThreadPoolExecutor(4)`, and posts progress as
  the futures finish.
- It merges with `merge_detections`, using `ranges=None` for the current
  frame.

In `_poll`, `ai_done`:
- calls `_set_busy(False)` and sets `scan_cancel = None`;
- on cancel, says "Cancelled." and adds nothing;
- on an `Exception`, shows `messagebox.showerror("AI scan failed", str(e))`;
- otherwise appends `Area(x, y, w, h, mode, strength, ranges)` per result,
  selects the first new one, and says "AI found N areas.".

`cancel()` also sets `scan_cancel`. `close()` treats a running scan like a
running render. Add the menu "AI → Find areas…" between View and Tools.

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Try it on a real model**

```sh
ollama serve   # in the background
ollama pull qwen2.5vl:7b
```

Open `docs/bbb_clip.mp4` at 0:15 and run "Find areas" with "Faces" on the
current frame. Expected: areas on the rodents' faces. Save a screenshot as
evidence and look at it.

- [ ] **Step 6: Commit**

`git commit -m "AI → Find areas: dialog, scan thread, areas from the detections" -- blurbox.py tests/test_app.py`

### Task 4: Executables

**Files:**
- Modify: `.github/workflows/publish.yml`, adding a job `binaries`
  (a matrix of windows-latest and ubuntu-22.04) after `tests`
- Create: `tools/build_binary.py`, which runs PyInstaller with the options
  in Global Constraints and prints the output path

**Interfaces:**
- Produces: `dist/blurbox-<version>-<os>-x64[.exe]`.

- [ ] **Step 1: Build on Windows**

Run: `uv run --with pyinstaller python tools/build_binary.py`
Expected: `dist/blurbox-0.4.0-windows-x64.exe`. Start it, hidden off
screen, with the test video. It must open, show the frame and list the AI
menu. Capture the window with PrintWindow and look at it.

- [ ] **Step 2: Build on Linux in Docker**

Run the same script in `ubuntu:22.04` with uv, `python3-tk` from uv's
managed Python, and `xvfb`. Start the binary under `xvfb-run` with a
screenshot (`import -window root`). Expected: the window renders.

- [ ] **Step 3: The workflow job**

- `binaries` needs `tests`, and runs `uv run --with pyinstaller python tools/build_binary.py`.
- It uploads `dist/blurbox-*`.
- A final job `release`, with `permissions: contents: write`, runs
  `gh release create "$GITHUB_REF_NAME" --generate-notes dist/blurbox-*`.

Validate the YAML with `uvx check-jsonschema --builtin-schema vendor.github-workflows`.

- [ ] **Step 4: Commit**

`git commit -m "Single-file executables for Windows and Linux on each release" -- .github/workflows/publish.yml tools/build_binary.py .gitignore`

### Task 5: Docs, website, release

**Files:**
- Modify: `README.md`: an "AI prefill" section (presets, providers,
  privacy, the settings file), a "Download" section for the executables,
  and the test list
- Modify: `pyproject.toml`: version 0.4.0, keyword "ai"
- Modify: `C:\data\progetti_miei\raffaelemancuso.github.io\_software\blurbox.md`:
  the feature and a "Download" button to the latest release

- [ ] **Step 1: Write the docs.** Render the README with GitHub's API
  (`md_preview.py`), and the website page with the site's Jekyll build or
  the page's Markdown preview. Look at both.
- [ ] **Step 2: Commit** in each repository, by path.
- [ ] **Step 3: Publish (P6):**
  1. `git push` in blurbox and wait for the tests workflow to pass;
  2. `git tag v0.4.0 && git push origin v0.4.0`, and watch publish.yml: the
     tests, PyPI, the binaries and the release;
  3. download the two release assets and check their size;
  4. push the website and watch its deploy.
