"""Compare trackers on the same local CAVIAR detections, without retaining images."""

import csv
import json
from dataclasses import asdict, replace
from pathlib import Path

import cv2
from trackers import OCSORTTracker

from traftrac.accuracy import evaluate
from traftrac.config import CountingConfig, data_directory
from traftrac.counting import EntranceCounter
from traftrac.detector import prepare_detector


def main():
    root = data_directory()
    config = CountingConfig(line_start=(0.55, 0.50), line_end=(0.83, 0.50))
    detector = prepare_detector(config, root / "models")
    source = cv2.VideoCapture(str(root / "samples" / "TwoEnterShop3front.mpg"))
    variants = {
        "ByteTrack": config,
        "BoT-SORT": replace(config, tracker="botsort", appearance=True),
        "OC-SORT": config,
    }
    runs = {k: EntranceCounter(cfg, 384, 288, 12.5) for k, cfg in variants.items()}
    runs["OC-SORT"].tracker = OCSORTTracker(frame_rate=12.5, high_conf_det_threshold=0.35)
    observed = {k: [] for k in runs}
    cascade = (
        cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_upperbody.xml")
        if hasattr(cv2, "CascadeClassifier")
        else None
    )
    attempts = hits = 0
    cv2.setNumThreads(1)
    for i in range(1075):
        ok, image = source.read()
        if not ok:
            raise ValueError("Download the 'Four arrive, two leave' sample in Test video first.")
        if i % 2:
            continue
        det = detector.detect(image)
        for k, counter in runs.items():
            _, events = counter.update(det[:], i, i / 25, image)
            observed[k].extend(asdict(e) for e in events)
        # Stress test a head-and-shoulder cue with feet masked, on a sparse
        # sample of full-body proposals near the gate. This is not ground truth.
        if cascade is not None and i % 10 == 0:
            for x1, y1, x2, y2 in det.xyxy:
                if not (211 < (x1 + x2) / 2 < 318 and 128 < y2 < 161 and y2 - y1 > 50):
                    continue
                pad = (x2 - x1) / 2
                roi = image[
                    max(0, int(y1) - 8) : int((y1 + y2) / 2), max(0, int(x1 - pad)) : int(x2 + pad)
                ]
                attempts += 1
                gray = cv2.cvtColor(cv2.resize(roi, None, fx=2, fy=2), cv2.COLOR_BGR2GRAY)
                hits += int(len(cascade.detectMultiScale(gray)) > 0)
    source.release()
    with (Path(__file__).parent.parent / "tests" / "shop3.csv").open() as f:
        manual = list(csv.DictReader(f))
    for k, rows in observed.items():
        print(k, json.dumps(evaluate(manual, rows)), [(e["seconds"], e["direction"]) for e in rows])
    print(
        f"Upper-body proposals with a cascade hit: {hits}/{attempts}"
        if cascade is not None
        else "Optional upper-body trial requires OpenCV 4.x."
    )


if __name__ == "__main__":
    main()
