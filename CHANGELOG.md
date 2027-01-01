# Changelog

What changed in each version. On a release, the version's section becomes the notes of its GitHub release (`.github/workflows/publish.yml`): add the changes under "Unreleased" as they are made, and rename that heading to `## X.Y.Z (YYYY-MM-DD)` before tagging. One line per paragraph or bullet, since GitHub shows every line break of a release's notes. Versions before 0.4.0 are described in their [GitHub releases](https://github.com/raffaelemancuso/blurbox/releases).

## 0.7.2 (2027-01-01)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Instructions for Macs with an Apple chip, and commands that install the right version for detection on the graphics card.

**New**
- Instructions to install blurbox [on a Mac](https://github.com/raffaelemancuso/blurbox#on-a-mac) with an Apple chip, where its tests now run too
- On a Mac, blurbox says that detection runs on the CPU, instead of asking you to install `blurbox[gpu]`, which has nothing for Macs

**Fixed**
- The commands for detection on the graphics card, `uv tool install -p 3.14 "blurbox[gpu]"` and the shortcut made with `-Gpu`, ask for Python 3.14: the libraries they need do not support 3.15 yet, and uv chose the old blurbox 0.5.0 instead

## 0.7.1 (2027-01-01)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Packages for Linux, which put blurbox in the applications menu, and a sidebar that is no longer cut off there.

**New**
- A `.deb` for Ubuntu (22.04 or later) and Debian (12 or later) and a `.rpm` for Fedora: they put blurbox in the applications menu and the `blurbox` command on `PATH`, open `.blurbox` projects with it, and include ffmpeg, as the zip does

**Fixed**
- On Linux, the sidebar opens wide enough for its buttons: the effects Blur and Pixelate, Delete all and part of the position were cut off until you dragged its edge

## 0.7.0 (2027-01-01)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Cover every face in a video except those of the people you choose: give blurbox a few photos of each, and it leaves their faces uncovered. Look through the whole video before you share it, since a stranger who looks like one of them can be left uncovered too.

**New**
- Face detection can leave some faces uncovered, in AI → Face detection…: Leave out people takes a folder of photos, and the faces of the people in them are not covered (SFace, 39 MB, downloaded the first time, on this PC); Leave out areas takes the numbers of areas in the list, and the face in each is not covered, where the area is at that moment. Find in this frame follows both. A face that is not recognised is covered
- An effect None, for an area that covers nothing

## 0.6.0 (2026-12-16)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Find faces, text, objects and number plates with fast, free detectors that run on your PC, try their settings on one frame before the whole video, and change many areas at once; and 20 fixes, some of which kept work or a video from being lost.

**New**
- AI → Face detection…: finds every face with a face detector on this PC, YuNet-n (recommended, about 0.05 to 0.08 s a frame at 1080p), YuNet (OpenCV's, a little faster, misses more small faces) or YOLOv9t-face (about 8 times slower, fewer backs of heads taken for faces), at every frame up to 30 a second, and adds an area that moves with each face, as large as the face times Box size (1.2 by default, 20% larger), keeping the boxes the model scores at least Least score (0.65 for YuNet-n, 0.6 for YuNet, 0.5 for YOLOv9t-face by default; higher, fewer boxes on what is not a face and more faces missed); the window remembers its choices; no vision model or server needed, and no frame leaves the PC. The model is downloaded the first time (0.3 MB for a YuNet, 7 MB for YOLO) and checked against its SHA-256; YuNet-n is the newer YuNet from libfacedetection.train, which finds about 5% more faces on a basketball video. A face unseen for up to a second (a turn, a hand in front) stays one area and is followed across the gap by how it looks. On a 24-second basketball video at 60 fps, YuNet took about a minute and a half and covered every face in view. blurbox now needs OpenCV (`opencv-python-headless`)
- `blurbox find` and `blurbox render` take `--faces` (`yunet-n`, `yunet` or `yolo`), with `--box-size` and `--least-score`: Face detection from the command line, with the choices last made in AI → Face detection for the options left out
- Face detection can run on the graphics card: a Graphics card switch in AI → Face detection, remembered, and `--gpu` with `--faces` on the command line. Any card on Windows (DirectML, inside the Windows program), NVIDIA on Linux (CUDA); installed with uv or pipx, it needs `blurbox[gpu]`. If the card cannot be used, the CPU looks for the faces and blurbox says why. On a laptop with an RTX 4050, YOLOv9t-face ran about 3 times as fast (a 24-second 1080p video at 60 fps: 129 s instead of 408 s), YuNet-n a little faster (84 s instead of 98 s), with the same faces found
- AI → Text detection…: a text detector on this PC (PaddleOCR's PP-OCRv3, 2.4 MB, downloaded the first time) finds every piece of writing at every frame, and each becomes an area that moves with it, with the same Effect, Box size, Least score (0.6) and Graphics card choices as Face detection, kept apart. It finds documents and screens well, but cannot tell a name from a shop sign, and on a sports video it covers numbers on shirts only now and then and makes many short areas. On a 1080p video it took 259 s on the CPU and 159 s on the graphics card. On the command line, `--text`
- AI → Object detection…: an object detector on this PC (Megvii's YOLOX, 36 MB, downloaded the first time) covers any combination of the 80 kinds of object it knows (COCO's: people, vehicles, animals, screens, bags, furniture and more), chosen in a list (person by default), at every frame, each with an area that moves with it, with the same Effect, Box size, Least score (0.35) and Graphics card choices as Face detection, kept apart. On a 24-second 1080p basketball video it covered almost every person, bench included, in 135 s on the CPU and 67 s on the graphics card; on two short laptop videos the graphics card was 2.5 and 3.7 times as fast. On the command line, `--objects` with COCO's names joined by commas (`person,car,cell_phone`), or the groups `people`, `vehicles` (cars, motorbikes, buses, trucks) and `screens` (TVs and monitors, laptops, phones)
- AI → Plate detection…: a number plate detector on this PC (tinylens' D-FINE nano, trained on plates from all over the world, Apache-2.0, 18 MB, downloaded the first time) covers every plate at every frame, each with an area that moves with it, with the same Effect, Box size and Least score (0.4) choices as Face detection, kept apart; on the CPU only, since DirectML cannot load the model. On 11 photos of cars with a readable Italian, French, Belgian, German, Danish or Dutch plate it found the plate in front in every one; on a 28-second 1080p video of a bus at night it covered the plate whenever the bus faced the camera, in about 70 s. A plate a few pixels wide far down a street can be missed. On the command line, `--plates`
- The ready-made programs are now a folder to unzip, `blurbox-<version>-windows-x64.zip` and `blurbox-<version>-linux-x64.zip`, with `blurbox-cli.exe` beside `blurbox.exe` on Windows: nothing is unpacked at each start, so they start in 2 to 3 s instead of about 7 s. They include ffmpeg and ffprobe (the latest release, from BtbN's builds), so nothing else needs installing; the Windows one is about 225 MB (525 MB unzipped), with what face, text and object detection need to run on the graphics card
- The toolbar no longer has the ffmpeg button: Tools → ffmpeg… shows the command
- Export… (in the toolbar and the File menu, formerly Render…) opens one window with every export option: the file (typed, or chosen with Browse…), Quality, encoding on the graphics card, and what the file chosen keeps, converts or leaves out, which shows as you change it; Export writes it, after asking before it replaces a file. The toolbar no longer has the GPU switch and the Quality box
- Each time range of an area has its own position: click a range to go to it, then move or resize the area, and only that range changes. Time ranges now come before the position and effect in the sidebar, and their list has a scrollbar and shows each range's position. Duplicate moves every position and key of the copy
- While LLM search runs, the boxes of the frames answered so far show on the frame, with the effect chosen and a cyan outline, so you can look at them before the scan ends; its areas take their place at the end
- A "?" beside Follow moving objects, Moving areas and Follow them at every frame, in AI → LLM settings and in LLM search, explains each switch on hover
- Test speed, in AI → LLM settings: asks the model as filled in about a few frames of the open video, and says how long a frame takes and about how long LLM search would take on the whole video
- A button and the Home key go back to the start of the video
- Moving areas follow their object at every frame between the frames asked about ("Follow them at every frame", on by default), by how it looks, and meet the model's box at each frame asked about, so a face that turns or speeds up stays covered (where what they followed ends more than its size from the model's next box, something else was followed, and they go in a straight line there); off, they go in a straight line. It takes about 3 s per minute of video for each object on screen at once. blurbox now needs numpy
- Moving areas, a switch in AI → LLM settings and in LLM search (off by default for now): an object seen in several frames gets one area that moves with it, in a straight line between the frames asked about, in the preview and in the render, instead of a still area around its whole way. Drag, resize or type a moving area's position to change it at the frame shown; the timeline marks its keys. Projects keep them; older versions open them as still areas around their ways
- LLM search follows moving objects, a switch on by default in AI → LLM settings and in LLM search: a box within about two box sizes of where an object was continues its area, so a face that runs no longer leaves a trail of one-frame areas with gaps between them, and an area that would grow too large hands over to the next on the way. On a football video, 225 areas became 166, and areas one frame long went from 189 to 62
- LLM search asks about one frame every 0.5 s by default, instead of every 1 s, so a face that moves fast is less likely to slip out of its area; it takes twice as long. A step saved in AI → LLM settings keeps its value
- An Outlines switch (L), remembered: off, the frame shows the effect without the yellow outlines around the areas; the selected area keeps its red outline
- While LLM search or a render runs, the status bar shows the share done and about how long is left. LLM search moves the bar at every frame the model answers, so it also moves with Ollama, which by default answers one request at a time
- Shift+click or Ctrl+click on the frame adds an area to the selection, or takes it out; Delete deletes every selected area, and a Delete all button deletes them all after asking. Ctrl+Z undoes a deletion as it undoes a merge
- AI → LLM settings lists the models the server offers, in the Model box: pick one, or type a name
- AI → LLM settings keeps the API URL and model of each provider, as it keeps its key: choosing a provider brings back the ones last used with it, and "Other" no longer keeps the URL of the provider before. `--provider` does the same
- Merge nearby areas keeps merged areas small, a switch on by default: a group merges only if its rectangle is at most 4 times what its pieces cover at every moment it is on, so faces spread over the frame or over time no longer become one rectangle over much of the picture. Its switches are remembered
- blurbox now needs Python 3.12 or newer and PyAV 19 or newer
- `blurbox_shortcut.ps1 -Gpu` makes the shortcut (and, with `-FileType`, the double click on a project) run blurbox from a source checkout with onnxruntime-directml, so the detections' Graphics card switch works
- AI → Find areas… is now AI → LLM search… (the toolbar's Find with AI, LLM search), and AI → Settings… is now AI → LLM settings…, right after it, since the AI menu also holds the detections that run on this PC
- A Select all button under the list of areas selects every area, to change their effect or strength, or delete them, together
- Each detection window (AI → Face, Text, Object and Plate detection) has two buttons: Find in this frame looks in the frame on screen only and shows what it finds there with the effect and, with Outlines on, a cyan outline (the window says which), without adding areas, so you can try the settings and change them before the whole video; the window stays open. Find in the whole video (formerly Find faces, Find text…) adds the areas as before

**Fixed**
- With several areas selected, a new effect or strength changes every one of them, not only one; an area keeps its own strength when only the effect changes. Choosing again the effect the panel already shows changes the others too, and a strength half typed changes none of them
- Face, text, object and plate detection go on to the end of a video that drops a frame, as phone videos often do: they stopped at the first frame missing, and said they had found the areas, leaving what came after it uncovered
- The end of a long detection no longer takes tens of minutes with the bar at 90%: for a face in view for an hour, joining its boxes into an area and dropping the keys it does not need took about 40 minutes, and Cancel was ignored meanwhile
- An area that LLM search sees in its last frame lasts to the end of the video: up to a step of it, the last quarter second of a 4-second clip, stayed uncovered
- LLM search tries again when the connection drops or times out, as it does when the server is busy, instead of losing every answer it had for one failed request
- Moving areas with Follow them at every frame keep at most about 200 MB of frames to follow an object backwards: a long step on a 4K video took gigabytes
- Quitting while an export or a search runs asks to save the project too, after "Stop it and quit?", so unsaved areas are no longer lost, and a stopped export no longer leaves a half-written video under the final name
- A video whose tags hold letters outside Western European ones (a title in Japanese or Polish) opens in the Windows program: ffprobe's answer was read in the Windows code page
- A video stored in RGB (QuickTime Animation, FFV1 or UTVideo in RGB, some screen recordings) keeps its colours outside the areas, and the black box is black: the colours of the whole picture changed, and the black box came out dark blue
- A click on the frame that slips by a pixel no longer redraws the selected area as a line: as on the timeline, a drag starts once the mouse moves 3 pixels
- Export no longer hangs with areas that move for a long time: for a face followed for an hour, working out its box at every frame took about 12 minutes
- Long detections and LLM searches no longer slow the window down as they run: each box found redrew the frame with every box found so far
- `blurbox render` no longer writes its temporary `.part` file over the input video, which a failed render then deleted, nor over a file that exists without `--force`
- A search that ends leaves the area being edited selected, so a Start and End typed meanwhile go to it, not to the first area found
- Ctrl+Z after opening another video no longer brings back the areas deleted on the one before
- One error in the window (an export cancelled while a player held its file) no longer stops it from showing frames and the end of jobs, with "Loading…" forever
- An MP4 with subtitles exports to MKV: its subtitles become SRT, which MKV holds, instead of ffmpeg failing
- A reply of the vision model with a number hundreds of digits long, or thousands of nested brackets, no longer stops the whole LLM search
- Merge selected with an area not drawn yet no longer stretches the merged area to the top left corner of the frame
- `blurbox render project.blurbox` with `--faces`, `--look-for`, `--effect` or another option that says what to find stops with an error, instead of ignoring it
- Every window of blurbox's own (LLM settings, LLM search, the detections, Merge nearby areas, ffmpeg) opens over the middle of the main window, not in the top left corner of the screen
- A video whose tags are not in UTF-8 opens: one made by an old Apple camera, which names its track in Mac Roman, stopped blurbox with "'utf-8' codec can't decode byte"

## 0.5.0 (2026-12-15)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Render on the graphics card, play the video in the window, merge the areas AI finds, keep your AI settings, and open files by dropping them on the window.

**New**
- Projects are saved as `.blurbox` files (JSON inside); the `.json` projects of earlier versions still open, in the window and with `blurbox render`
- A GPU switch next to Quality, remembered, and `--gpu` on the command line: the video is encoded on the graphics card (NVIDIA, then Intel), many times faster, with a larger file at the same Quality. The CPU encodes when no graphics card can keep the video's bit depth and colour sampling, and the dialog says so
- AI → Settings…: the provider, model and key, how many frames go to the model at once, and where Find areas starts (what to look for, the frames, the effect). The command line takes its defaults from there too
- A Numbers switch (N), remembered: off, the frame shows only the areas covering it, without their numbers, and the selected one, so many areas found by AI no longer hide the picture
- Area → Merge nearby areas… and Merge selected (select several areas in the list with Ctrl+click or Shift+click): fewer, larger areas, each covering the rectangle around its pieces during all their time ranges. Merge nearby areas takes only areas on at the same time unless you untick "Only areas on at the same time". Ctrl+Z undoes the last merge
- Play / pause (Space): the video plays in the window, without sound, with the areas and their effects, in real time
- Drop a video or a `.blurbox` project onto the window to open it; with unsaved changes, blurbox asks first
- Windows: `blurbox_shortcut.ps1 -FileType` opens `.blurbox` files in blurbox with a double click, and `-StartMenu` puts blurbox in the Start menu

**Fixed**
- A render with a few hundred areas, as an AI scan can make, did not start on Windows: its command passed the length Windows allows, and the window stayed on "Rendering…" with a Cancel that did nothing. ffmpeg now reads the filtergraph from a file, and a render whose ffmpeg cannot start ends with the error
- A render with many areas was very slow: each area had its own chain of filters, and a 23-second 1080p clip with 227 areas took about 80 minutes. Now each effect runs once a frame for all its areas, and the same clip renders in 79 seconds

**Changed**
- blurbox follows the latest ffmpeg only: rendering needs ffmpeg 9 or later, and an older one is refused with a message that names it
- A clearer tooltip for the ffmpeg button, and one for Show effect
- The list of areas has a scrollbar
- Finding areas with a model on this computer (Ollama, LM Studio) sends four frames at a time, as with cloud providers: Ollama answers them together, about three times faster on a laptop GPU
- Where areas with different effects overlap, black covers pixelate and pixelate covers blur, whatever the order of the areas, in the preview as in the render. A blurred area now blends with the picture around its edges, and pixelate blocks line up with the frame rather than with the area

## 0.4.1 (2026-12-15)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

**Fixed**
- Pixelate: with ffmpeg 9.1 the rendered blocks no longer matched the preview. Both now use ffmpeg's `pixelize` filter, so they match with any ffmpeg

## 0.4.0 (2026-12-15)

`uv tool install --upgrade blurbox` or `pipx upgrade blurbox`, or download a ready-made program below.

Let AI find what to cover, and run blurbox from the command line.

**New**
- **Find with AI** (AI → Find areas…): a vision model looks for faces, personal data, number plates, screens and documents, or anything you describe, in the frame on screen or in the whole video at one frame every N seconds. blurbox adds an area for each thing found, on while it is seen. It works with Ollama or LM Studio on your PC, where the frames stay, or with Google Gemini, OpenAI, Anthropic Claude, OpenRouter, Mistral, Groq and any OpenAI-compatible server
- Command line: `blurbox find video.mp4 --look-for faces` writes a project, `blurbox render` renders it, or renders a video in one go with `--look-for`
- Ready-made programs that need no Python, on every release: `blurbox-<version>-windows-x64.exe`, `blurbox-<version>-linux-x64`, and `blurbox-cli-<version>-windows-x64.exe` for the command line on Windows

**Changed**
- The render progress reaches 100% when ffmpeg succeeds
