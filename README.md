# Traftrac

Watch one entrance and follow **arrivals, departures, and estimated occupancy over time**.
Recordings and USB webcams use the same [Supervision](https://github.com/roboflow/supervision)
and [Trackers](https://github.com/roboflow/trackers) counting engine, with a local YOLOX detector.

## Open the app

Requires Python 3.11 or newer; development and CI use Python 3.12. No API key is needed.

```powershell
git clone https://github.com/yadasa/traftrac.git
cd traftrac
.\setup.ps1
.\run.ps1
```

Open **http://127.0.0.1:8501**. The server binds to this computer only. Windows uses
ONNX Runtime DirectML for GPU acceleration, with CPU fallback. **Automatic** processing
selects an available execution provider; **CPU only** is also available in settings.
If PowerShell blocks setup, use `powershell -ExecutionPolicy Bypass -File .\setup.ps1`.

On Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -c requirements.lock.txt -e .
python -m traftrac.server
```

These platforms install the CPU runtime. `traftrac-serve --port 8502` selects another
local port. Restart the server after editing Python modules. The original Streamlit
interface remains in `app.py` for reference; install `.[legacy]` to run it separately.

## Count a recording

1. Choose a video, open a local file path, or select **Try the group clip**.
   **Four arrive, two leave** shows two couples entering a shop and one leaving at 25 fps.
   The station clip has several groups and a 30 fps source. Credits stay beside the player.
2. Name the count and enter how many people are already inside.
3. Select **Place the line**, then drag its endpoints across the entrance. The **IN**
   arrow should point into the room; **Reverse direction** swaps it. Sample presets are editable.
4. Select **Start counting**. The detector warms up before the recording begins.
   Pause with the video's controls; **Finish count** saves the processed portion.
   Reaching the end saves automatically. Seeking during a count stops it to avoid counting a
   section twice. A new count starts the recording from the beginning.
5. Replay a saved count with its tracking overlay, inspect the timeline, or download
   the timeline CSV and HTML report. **Past counts** reopens saved work.

## Use a USB webcam

1. Connect the webcam to the computer running Traftrac. Open the app at localhost in
   Chrome or Edge. If an embedded browser does not show the camera permission prompt,
   open the same local address directly in Chrome or Edge.
2. Select **USB camera → Open camera**, and allow the browser's camera permission.
   Audio is never requested. If several cameras are available, select the desired camera
   and open it again.
3. Place the entrance line, set the starting count, then select **Start counting**.
   The native camera preview stays visible while tracking runs alongside it.
4. Select **Finish count** to save the events and timeline. **Close camera** releases it.
   A disconnected camera stops the count and keeps the recorded crossings.

The camera requests 1280 × 720 at 30 fps; actual capture depends on the device and browser.
Camera frames are processed on this computer. Raw webcam video is not recorded. Tracking
coordinates, crossings, and reports are saved. Keep this tab visible: background-tab
throttling and sleep can interrupt capture. Unattended service operation is future work.

## Smooth playback and real-time tracking

The previous Streamlit preview refreshed about twice per second. The current interface
uses a native HTML video player and a canvas overlay. Display no longer waits for inference.
The status beside the video distinguishes measured display FPS from tracking updates.

Only one captured JPEG can be awaiting inference at a time. A slow detector therefore
reduces tracking frequency instead of building a queue of old frames. Files use video
presentation time; cameras use a monotonic clock. Live boxes use short motion prediction
and expire when stale. Saved playback interpolates between observed boxes. These display
changes do not add detections or crossing events.

The default fast model is YOLOX-Tiny; **Detailed** selects YOLOX-S. The low-resolution
four-person sample selects Detailed because overlapping people are harder to detect.
Tracking targets up to 15 updates per second by default, adjustable from 3–30. The actual
rate depends on the model, GPU/CPU, JPEG capture, and browser. Faster crossings can be missed
at low tracking rates, even if video display is smooth.

Compatible MP4/WebM recordings play directly. Other codecs receive a cached H.264 preview;
sources above 1920 pixels on their longest edge receive a smaller preview. Conversion retains
every source frame at its original average rate, without generating additional frames.
Variable-frame-rate conversion is not yet timestamp-preserving; use an H.264 source directly
when exact variable timing matters. Audio is omitted from converted previews.

Local validation on an RTX A4000 (December 1, 2026): the four-person clip, sampled at
12.5 fps with YOLOX-S, processed at 20.2 updates/second offline and recorded 4 entries / 2 exits.
This is a calibrated smoke test, not church-attendance accuracy evidence. See
[test footage and review notes](docs/TEST_FOOTAGE.md).

## What the count means

```text
estimated_inside(t) = starting_headcount + inflow(t) - outflow(t)
```

These are crossing events, including return visits. Occupancy continues after a person
leaves the camera view. It is separate from the number visible in the image and from unique
attendance. Temporary tracking IDs do not identify attendees.

Each tracked box's bottom-center point must move across the finite line, clear a small
stability buffer, and remain on the new side for consecutive observations. Tracks retain
state across short gaps. A person can enter, leave, and return. Negative estimates are
kept and flagged, so an incorrect starting count or missed crossing remains visible.
Every run creates a separate session.

## Storage

Files default to the actual Windows **Documents/Codex/traftrac** folder, resolved through
Known Folders. Set `TRAFTRAC_DATA_DIR` to change it.

- `traftrac.db`: sessions, calibration, timestamped crossings.
- `models/`: official ONNX weights, verified with pinned SHA-256 checksums.
- `samples/`, `uploads/`, `media/`: input recordings, source references, cached previews.
- `sessions/<id>/`: tracking coordinates, source metadata, CSV/JSON/HTML exports.

The app does not upload video for inference, recognize faces, retain appearance embeddings,
or identify people. Local uploads and tracking data remain until removed manually. Source
videos, model weights, counts, and reports stay out of Git. A session whose original file
has moved can retain its counts even when video replay is unavailable.

## Offline command line

The CLI still processes recorded files sequentially, with optional annotated video export:

```powershell
.venv\Scripts\python.exe scripts\fetch_samples.py
.venv\Scripts\traftrac.exe D:\Videos\entrance.mp4 --name "Sunday 9 AM" `
  --line 0.15 0.60 0.85 0.60 --initial-inside 0 --save-review
```

Coordinates are fractions of width/height. Use `--reverse`, `--model yolox_tiny`,
`--max-seconds 15`, or `--recorded-at "2026-12-01T09:00:00-06:00"` as needed.
`traftrac --help` lists options. USB capture uses the browser interface.

## Check the build

```powershell
.\setup.ps1 -Dev
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
node --test tests/frontend.test.cjs
```

Node 22 is only needed for the page-controller regression tests, not to run the app.
Tests cover crossing direction, re-entry, line endpoints, jitter, occlusions, storage,
video timing, exports, the live WebSocket protocol, invalid clocks/frames, bounded capture,
and finishing while JPEG encoding is pending. CI runs on Windows and Linux.

This prototype still needs validation at the church, a physical USB-camera soak test,
and recovery testing on the intended computer. A NexiGo N60 was detected during final
checks; browser camera permission is needed to complete the live-preview hardware check.
The webcam frame protocol is covered by automated tests. See the prioritized
[production-readiness work](docs/PRODUCTION_READINESS.md).

## Licenses and design

Traftrac is MIT; Supervision is MIT; Trackers and YOLOX are Apache-2.0. Test recordings
have their own licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).

The interface uses the Garden site's forest, cream, sage, and clay colors, system fonts,
short eased transitions, and reduced-motion support. Copy edits use
[StoryScope](https://arxiv.org/html/2604.03136v6) as the requested editorial reference:
concrete instructions and supported outcomes. Applying a fiction study to interface copy
is an editorial choice, not an AI-detection claim.
