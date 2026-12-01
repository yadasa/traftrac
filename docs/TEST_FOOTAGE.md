# Doorway test footage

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

Front-view sample preset: A `(0.55, 0.53)`, B `(0.98, 0.53)`, IN upward.
Treat this as an editable starting point, not a validated calibration for every clip.
For the short crossing-paths clip, use an illustrative starting headcount of 1 for the
participant who exits first. Full-store starting occupancy is unknown.

```powershell
.venv\Scripts\traftrac.exe "PATH\EnterExitCrossingPaths1front.mpg" `
  --name "CAVIAR doorway test" --line 0.55 0.53 0.98 0.53 `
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

## Attribution

Data: **EC Funded CAVIAR project / IST 2001 37540**, hosted by Robert Fisher,
University of Edinburgh. [Project](https://homepages.inf.ed.ac.uk/rbf/CAVIAR/),
[dataset and usage statement](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/).
The dataset page states Creative Commons BY-SA usability and requests this acknowledgment
when publishing results. Its material is separate from Traftrac's MIT application license.
Any published derivative video should carry the source attribution and applicable BY-SA terms.
