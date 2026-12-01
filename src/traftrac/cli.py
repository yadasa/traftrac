from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from traftrac.config import CountingConfig, data_directory
from traftrac.pipeline import process_video
from traftrac.reporting import export_session, summary
from traftrac.storage import Store


def recording_start(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Use an ISO recording start, e.g. 2026-12-01T09:00:00-06:00.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Recording start must include a timezone offset, e.g. -06:00.")
    return parsed.isoformat()


def main():
    parser = argparse.ArgumentParser(description="Count recorded entrance crossings locally.")
    parser.add_argument("source", type=Path, help="Path to a recorded MP4, MPG, MOV, or AVI")
    parser.add_argument("--name", default="Entrance recording")
    parser.add_argument(
        "--line",
        nargs=4,
        type=float,
        default=(0.15, 0.6, 0.85, 0.6),
        metavar=("AX", "AY", "BX", "BY"),
        help="Normalized endpoints, 0..1",
    )
    parser.add_argument("--reverse", action="store_true", help="Swap IN and OUT directions")
    parser.add_argument("--initial-inside", type=int, default=0)
    parser.add_argument("--recorded-at", help="Optional ISO start time, including timezone offset")
    parser.add_argument("--model", choices=("yolox_s", "yolox_tiny"), default="yolox_s")
    parser.add_argument("--crossing-threshold", type=int, default=2)
    parser.add_argument(
        "--crossing-margin",
        type=float,
        default=0.015,
        help="Foot-point buffer as a fraction of image height (default: 0.015)",
    )
    parser.add_argument("--save-review", action="store_true", help="Save annotated H.264 MP4")
    parser.add_argument("--max-seconds", type=float, help="Analyze only the beginning of a clip")
    parser.add_argument("--data-dir", type=Path, default=data_directory())
    args = parser.parse_args()
    try:
        config = CountingConfig(
            line_start=tuple(args.line[:2]),
            line_end=tuple(args.line[2:]),
            reverse=args.reverse,
            initial_inside=args.initial_inside,
            crossing_threshold=args.crossing_threshold,
            crossing_margin=args.crossing_margin,
            model=args.model,
        )
        started = recording_start(args.recorded_at)
        with Store(args.data_dir / "traftrac.db") as store:

            def progress(index, seconds, info, _image, entered, exited):
                print(
                    f"\r{seconds:.1f}/{info.duration:.1f}s · IN {entered} · OUT {exited} · "
                    f"INSIDE {config.initial_inside + entered - exited}",
                    end="",
                    flush=True,
                )

            session_id = process_video(
                args.source,
                config,
                store,
                args.data_dir,
                args.name,
                recorded_at=started,
                save_review=args.save_review,
                progress=progress,
                max_seconds=args.max_seconds,
            )
            directory = export_session(store, session_id, args.data_dir)
            result = summary(store.session(session_id), store.events(session_id))
            print(f"\n{result}\nReport: {directory / 'report.html'}")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Traftrac: {exc}\n")


if __name__ == "__main__":
    main()
