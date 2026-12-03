"""Match manual and observed crossings one-to-one by door, direction and time."""

import argparse
import csv
import json
import math
from collections import defaultdict


def evaluate(manual, observed, tolerance=1.0):
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Invalid time tolerance")
    groups = defaultdict(lambda: ([], []))
    changes = defaultdict(int)
    missed = {"in": 0, "out": 0}
    extra = missed.copy()
    matched = missed.copy()
    for source, rows in enumerate((manual, observed)):
        for row in rows:
            t, d = float(row["seconds"]), row["direction"]
            if not math.isfinite(t) or t < 0 or d not in missed:
                raise ValueError("Expected positive elapsed seconds and in/out")
            groups[row.get("door", ""), d][source].append(t)
            changes[t] += (1 if d == "in" else -1) * (1 if source else -1)
    for (_, d), (a, b) in groups.items():
        a.sort()
        b.sort()
        i = j = 0
        while i < len(a) and j < len(b):
            if b[j] < a[i] - tolerance:
                extra[d] += 1
                j += 1
            elif a[i] < b[j] - tolerance:
                missed[d] += 1
                i += 1
            else:
                matched[d] += 1
                i += 1
                j += 1
        missed[d] += len(a) - i
        extra[d] += len(b) - j
    drift = peak = 0
    for t in sorted(changes):
        drift += changes[t]
        peak = max(peak, abs(drift))
    return dict(
        matched=matched,
        missed=missed,
        extra=extra,
        max_absolute_occupancy_error=peak,
        final_drift=drift,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manual")
    parser.add_argument("observed")
    parser.add_argument("--tolerance", type=float, default=1)
    args = parser.parse_args()
    with (
        open(args.manual, encoding="utf-8-sig") as a,
        open(args.observed, encoding="utf-8-sig") as b,
    ):
        print(json.dumps(evaluate(csv.DictReader(a), csv.DictReader(b), args.tolerance), indent=2))
