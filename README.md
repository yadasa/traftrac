# Traftrac

Local video analysis for a single entrance: **inflow, outflow, and estimated occupancy over time**.
Built with [Supervision](https://github.com/roboflow/supervision) and
[Trackers](https://github.com/roboflow/trackers), with a local YOLOX ONNX person detector.

The first prototype processes recorded video. USB webcam capture is the next phase;
the detector, tracker, counting logic, and reporting are independent of the recording reader.

## Run on Windows

Requires Python 3.11 or newer; development and CI use Python 3.12. No GPU or API key is needed.

```powershell
git clone https://github.com/yadasa/traftrac.git
cd traftrac
.\setup.ps1
.\run.ps1
```

Open **http://127.0.0.1:8501**. The app binds to this computer only.
If PowerShell blocks a local script, run it with a process-scoped policy:
`powershell -ExecutionPolicy Bypass -File .\setup.ps1`.

On Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -c requirements.lock.txt -e .
python -m streamlit run app.py
```

The lock file records the tested Python 3.12 environment. To resolve newer compatible
dependencies instead, omit `-c requirements.lock.txt`. Supervision and Trackers remain pinned
because the current API uses `trackers.ByteTrackTracker`, rather than the removed `sv.ByteTrack`.

## Try the prototype

1. Choose **Test sample** and download a CAVIAR doorway recording, upload your own clip,
   or enter a local video path. The default sample shows people entering/leaving a store.
2. Enter a session name and the number already inside when the recording starts.
   For the short crossing-paths sample, use **1** as an illustrative baseline for the
   participant who exits first; this is not a census of everyone in the store.
3. Move **Point A** and **Point B** by clicking the preview. Put the line across the actual
   entrance and check that the **IN** arrow points into the room. Sample clips have a preset line.
4. Click **Analyze recording**. The first run downloads the selected YOLOX model from its
   official release. Later inference runs locally and does not need the internet.
5. Inspect the occupancy chart, change the flow interval, or move the time slider to read
   the count at a specific point. Download the standalone HTML report, timeline CSV,
   crossing-event CSV, or JSON summary. Reopen previous work under **Saved sessions**.

Model choices are `yolox_s` (default, more accurate) and `yolox_tiny` (faster on CPUs).
The optional annotated H.264 review video helps compare counted crossings with the footage.

## What the numbers mean

```text
estimated_inside(t) = starting_headcount + cumulative_inflow(t) - cumulative_outflow(t)
```

Inflow and outflow are entrance-crossing events, including return visits. The building count
continues after people move out of the camera view. It is separate from the number currently
visible in a frame and from a unique-attendee count.

Crossings use each tracked box's bottom-center point, configurable endpoints, and consecutive
observations on the new side of the line. A small stability buffer around the foot point
prevents near-line box jitter from immediately changing sides. The same track can enter,
leave, and re-enter.
Short missing detections retain crossing state to match the tracker's lost-track buffer.
Recorded timestamps are used instead of inference wall time, including when processing is slow.

Negative estimates are retained and flagged. They can indicate an incorrect baseline,
reversed direction, a missed crossing, or an uncovered entrance. A count starts from a new
baseline for every analysis; rerunning a clip creates a separate session and cannot double
the totals of an existing one.

## Command line

```powershell
# Download three small, attributed doorway test clips locally.
.venv\Scripts\python.exe scripts\fetch_samples.py

# Coordinates are fractions of width/height: AX AY BX BY.
.venv\Scripts\traftrac.exe D:\Videos\entrance.mp4 --name "Sunday 9 AM" `
  --line 0.15 0.60 0.85 0.60 --initial-inside 0 --save-review

# Optional real recording start; without this, the report uses elapsed video time only.
.venv\Scripts\traftrac.exe D:\Videos\entrance.mp4 `
  --recorded-at "2026-12-01T09:00:00-06:00"
```

Use `--reverse` to swap IN/OUT, `--model yolox_tiny` for a faster detector, and
`--max-seconds 15` for a limited smoke test. Limited and interrupted sessions are labeled
explicitly. `traftrac --help` lists all options. USB camera indices are not accepted in this version.

## Storage and privacy

By default, files live in the user's actual **Documents/Codex/traftrac** folder
(resolved through Windows Known Folders). Set `TRAFTRAC_DATA_DIR` to override it, or use
the CLI's `--data-dir` option.

- `traftrac.db`: SQLite sessions, calibration, video fingerprint, and timestamped crossings.
- `models/`: downloaded ONNX weights, checked against pinned SHA-256 hashes.
- `samples/` and `uploads/`: locally downloaded or uploaded input recordings.
- `sessions/<id>/`: CSV/JSON/HTML reports and, only when requested, `review.mp4`.

The app does not upload video for inference, identify people, recognize faces, or retain
appearance embeddings. Track IDs are temporary numbers for the current analysis.
Uploaded input recordings remain in local storage; delete them manually when no longer needed.
Source clips, model weights, counts, and generated reports are excluded from Git.

## Testing and current limits

```powershell
.\setup.ps1 -Dev
.venv\Scripts\python.exe -m pytest
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
```

Tests exercise the real Supervision/Trackers integration with deterministic trajectories,
including re-entry, line endpoints, jitter, occlusions, opposite directions, persistent
sessions, video timing, CSV/HTML export, and H.264 review encoding. They do not download weights.
See [test footage](docs/TEST_FOOTAGE.md) for real clips and the manual review procedure.

This is a prototype, with no claimed church-attendance accuracy yet. Camera placement,
lighting, overlapping people, children, bags, and low frame rates can change the results.
The initial target is one fixed camera covering the only entrance. Check counts against a
manual tally before using them operationally. There is no automatic drift correction or
live webcam capture yet. Processing runs synchronously; the Streamlit Stop control can interrupt
it, and saved events remain available in the interrupted session.

## Architecture and next phase

```text
Recording -> OpenCV frame reader -> YOLOX ONNX person detections
          -> Trackers ByteTrack -> Supervision LineZone
          -> SQLite crossing events -> occupancy timeline / Streamlit / exports
```

`src/traftrac/` separates detection, tracking/counting, capture, storage, and reports.
The next USB-webcam increment will add a capture source with a monotonic live clock,
bounded frame buffering, disconnect handling, and explicit service start/stop/reset controls.
This keeps recorded-video regression tests available while the live capture path develops.

The default detector ran slower than real time in local CPU testing. The webcam phase needs
its own performance check on the intended computer. After editing backend modules during
development, stop and restart Streamlit; rerunning a page can retain old imported classes.

## Licenses

Traftrac code is MIT. Supervision is MIT; Trackers and YOLOX are Apache-2.0.
The CAVIAR clips are separately attributed CC BY-SA material and are downloaded on demand,
not included in this repository. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
