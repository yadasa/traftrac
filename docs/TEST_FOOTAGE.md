# Doorway test footage

## Repeatable doorway comparison

Download **Four arrive, two leave** from Test video, then run `python scripts/benchmark.py`.
It sends the same YOLOX-S detections to three trackers at 12.5 observations per second.
The six approximate times in `tests/shop3.csv` were marked visually on frames sampled
every 0.2 seconds near the gate. Feet overlap, so the exact crossing times are uncertain.

ByteTrack, BoT-SORT with short-lived appearance cues, and OC-SORT each matched 4 entries
and 2 exits within one second. None missed or added a crossing. All ended at 2 inside.
The largest momentary difference from the reference was 2 people before both exits were
confirmed. This small staged clip also informed calibration. It cannot establish accuracy
at a new door or show that one tracker is superior.

On OpenCV 4.x the script also crops the top half of person proposals near the gate.
An upper-body cascade fired in just 5 of 67 crops. Those hits were not verified. This
cue is excluded from counts. Missing feet require another view or a later observation.

For a count saved on Today, open History, select Review and expand Check accuracy.
Choose one door and paste elapsed seconds and direction, one crossing per line.
This works even when review clips are disabled. The tally stays local and isn't saved.

For other clips, log each crossing in a CSV with `seconds,direction,door` using elapsed
seconds, `in` or `out`, and the door name from the events export. Run
`python -m traftrac.accuracy manual.csv events.csv --tolerance 1`. Matching is one to
one per door and direction. Drift uses raw timestamps, including confirmation delays.
Use separate clips for calibration and validation. Include close followers, opposing
traffic, a turnaround and an obstructed view. The unit tests exercise these cases
with synthetic trajectories.

## Current player samples

**Four arrive, two leave** is the main bidirectional test: two couples enter the shop,
then one couple leaves. The original
[TwoEnterShop3front.mpg](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/TwoEnterShop3front/TwoEnterShop3front.mpg)
contains 1,075 frames at 25 fps (43 seconds), 384 × 288. It is low resolution, but its
native playback retains all 25 frames per second. A cached H.264 conversion makes it
browser-compatible; it is not a two-frame-per-second image preview.

With YOLOX-S, the preset below, and every second source frame (12.5 tracking updates
per video second), a full run recorded entries at 11.76, 12.00, 17.68, and 19.20 seconds,
and two departures at 38.08 seconds. The visible scenario and totals match: 4 in / 2 out,
starting at zero and ending at two. Processing 538 sampled frames took 26.61 seconds
(20.2 updates/second) on an RTX A4000 using DirectML. This offline throughput measurement
does not include browser capture or establish held-out accuracy.

A complete native-player/WebSocket run also saved **4 in / 2 out / 2 inside** on
December 1, 2026. Detailed tracking ran around 9–10 updates per second. At 26.21 seconds,
Chromium reported 661 video frames and 11 dropped frames, consistent with the 25 fps
source playing smoothly while sampled inference ran separately. The saved recording
replayed with its observed boxes and timestamped count changes. This remains one
calibrated example, not a church accuracy measurement.

**Groups at the station** comes from
[Loveleen Cherub / Pexels](https://www.pexels.com/video/a-group-of-people-walking-into-a-building-27831075/),
under the [Pexels License](https://www.pexels.com/license/). The source has 489 frames,
3840 × 2160 at 30 fps (16.3 seconds). Several groups approach and enter a station.
The player generates a 1920 × 1080, 30 fps preview to reduce decoding and capture cost.
No frames are invented or intentionally dropped during conversion.

This station shot has stairs and camera movement. It is a harder visual stress test,
mostly of arrivals; it is not a validated bidirectional reference. An initial browser
run with Tiny counted 6 in / 1 out, including a false departure near the stairs.
Use the fixed-camera four-person clip to check directions and occupancy before using
the station clip to explore model limits.

The sample picker also retains **A couple arrives and leaves** for the longer paired
entry/exit regression. Sample downloads are SHA-256 checked and stay outside Git.

## Original research clips

The initial test recordings come directly from the
[CAVIAR Test Case Scenarios dataset](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/).
These are staged, fixed-camera shopping-center scenes in Lisbon. The dataset describes
both synchronized front and corridor views, at 384 × 288 and 25 fps.

| Clip | Scenario described by the dataset | Purpose |
| --- | --- | --- |
| [EnterExitCrossingPaths1front.mpg](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/EnterExitCrossingPaths1front/EnterExitCrossingPaths1front.mpg) | Two people cross paths at a store entrance; a couple walks along the corridor. | Short bidirectional doorway test, about 15 seconds. |
| [TwoEnterShop1front.mpg](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/TwoEnterShop1front/TwoEnterShop1front.mpg) | A couple goes into a store and later comes out. | Multiple entrants, departures, and an occupancy rise/fall, about 66 seconds. |
| [OneLeaveShopReenter1front.mpg](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/OneLeaveShopReenter1front/OneLeaveShopReenter1front.mpg) | A person comes out of a store and later re-enters. | Return-trip counting, about 16 seconds. |

These are store interiors rather than a church room, but they provide actual threshold
crossings in both directions with a static camera. They are a functional test source;
they do not establish accuracy for the eventual church camera.

## Download

From the project root after setup:

```powershell
.venv\Scripts\python.exe scripts\fetch_samples.py
```

The app also offers on-demand sample downloads. Files go to the configured local
data directory and stay out of Git. SHA-256 checksums are pinned in `traftrac/samples.py`.
The dataset's old MPEG headers have inaccurate duration/frame-count metadata. Traftrac
counts frames once for these files and decodes preview positions sequentially.

## Starting calibration

Front-view sample preset: A `(0.55, 0.50)`, B `(0.83, 0.50)`, IN upward.
This sits just inside the opening, away from people passing along the corridor.
Treat this as an editable starting point, not a validated calibration for every clip.
For the short crossing-paths clip, use an illustrative starting headcount of 1 for the
participant who exits first. Full-store starting occupancy is unknown.

```powershell
.venv\Scripts\traftrac.exe "PATH\EnterExitCrossingPaths1front.mpg" `
  --name "CAVIAR doorway test" --line 0.55 0.50 0.83 0.50 `
  --initial-inside 1 --model yolox_tiny --save-review
```

## Manual review

Watch the source and note each foot-point crossing of the same calibrated doorway line,
with recording time and direction. Do not include people who merely pass along the corridor.
Compare that tally against `events.csv` and the annotated review. Repeat with the reversed
direction, and confirm inflow/outflow swap. Adjust the line before adjusting model thresholds.
Use a short church entrance recording for the next comparison, including side-by-side people,
a person pausing at the doorway, someone leaving and returning, and a quiet period.

The deterministic tests have known expected crossings. The real samples are initially
manual smoke tests; the repository does not present the model's own output as ground truth.

## Initial validation — December 1, 2026

The short crossing-paths clip was decoded and run through YOLOX-Tiny, Trackers, and
Supervision. With the reviewed preset, the full clip records **one exit and one entry**.
An illustrative starting count of 1 goes to 0 and returns to 1. Cached real detector outputs
were replayed to compare gate placements without repeatedly running neural inference.

A wider line at y=0.53, extending to x=0.98, produced a false exit from a corridor passerby
near the end of `TwoEnterShop1front`, even with the larger YOLOX-S detector. That full run
reported 2 entries / 3 exits and correctly flagged a negative estimate. Moving the line
just inside the opening, and shortening it, avoids counting the side corridor. This is
why the sample preset is editable and review video is available.

YOLOX-S outputs from the relevant sections of that longer clip were replayed with the
reviewed preset. Each section starts a fresh tracker:

| Recording seconds | Reviewed scenario | Observed inflow | Observed outflow |
| --- | --- | --- | --- |
| 18–23 | Couple enters | 2 | 0 |
| 50–56 | Couple leaves | 0 | 2 |
| 61–65.8 | Corridor passerby | 0 | 0 |

This is a targeted regression check of the corrected calibration, not a new full-length
run of the longer clip. The short-clip report covers its entire recording.

These clips were used for calibration, not held-out accuracy evaluation. No accuracy
percentage is claimed for them or for church footage. The faster Tiny detector also
showed more drift in the initial low-resolution, overlapping-person tests.

## Attribution

Data: **EC Funded CAVIAR project / IST 2001 37540**, hosted by Robert Fisher,
University of Edinburgh. [Project](https://homepages.inf.ed.ac.uk/rbf/CAVIAR/),
[dataset and usage statement](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/).
The dataset page states Creative Commons BY-SA usability and requests this acknowledgment
when publishing results. Its material is separate from Traftrac's MIT application license.
Any published derivative video should carry the source attribution and applicable BY-SA terms.

## Overlapping-view regression

Two paced copies of `TwoEnterShop3front.mpg` ran simultaneously through the camera
manager with identical image-to-floor maps. The completed test recorded 4 entries,
2 exits, and an ending estimate of 2, rather than double totals. Both previews ran
at 25 fps; tracking was approximately 11–13 updates per second per view on the local
RTX A4000. This validates deduplication for a duplicate-view test, not physical
multi-angle calibration. Synthetic tests separately exercise distinct projections,
one-view occlusion, close followers, stale observations, and stream-delay alignment.

A later run with a separate webcam inference process competing for resources fell
below the useful tracking rate and missed crossings. The dashboard now warns when
tracking falls below 5 fps during a count. Size an installation against measured
per-view processing rates and manual counts, as well as preview playback quality.
The isolated repeat on the final fusion implementation again produced 4 entries,
2 exits, and an ending estimate of 2, at approximately 9 tracking updates per second
per view. Test-session reference: `afec87b0f1fc4762b8c705bde69fc5a6`.

## Version 0.4 workflow validation

On December 2, 2026, two more complete duplicate-view runs produced 4 entries,
2 exits, and an ending estimate of 2. The final run also retained six optional
crossing clips with both views at each event, including a view that did not
contribute a detection. The two videos loaded and played together in the review
screen. Missing review frames are marked unavailable rather than omitted.
Final test-session reference: `64f0405bba084106adf199fd785e946f`.

Browser checks covered camera order and focus after reload, numeric shared-floor
line editing, stopping a setup test on Done, the printable report, and a 390-pixel
layout without horizontal overflow. Earlier workflow checks covered corrections,
comparisons, service presets, frozen calibration views, and local report exports.

After restoring the physical NexiGo N60, a 35-second sample averaged 30.0 fps
capture and 12.8 tracking updates per second, with no count-storage backlog or
reported camera/storage errors. New temporary IDs followed detection gaps longer
than the short-gap continuity window; this does not demonstrate identity retention
through long occlusions. Review clips remain disabled for that webcam test. Its
previous negative estimate was carried as an audited correction, not discarded.

These checks exercise prototype behavior. The duplicate-view runs do not validate
different viewing angles, wireless hardware, or full-service church attendance.
