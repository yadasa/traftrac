from __future__ import annotations

import bisect
import hashlib
from pathlib import Path

import cv2
import pandas as pd
import streamlit as st
from streamlit_image_coordinates import streamlit_image_coordinates

from traftrac.cli import recording_start
from traftrac.config import CountingConfig, data_directory
from traftrac.pipeline import draw_gate, process_video
from traftrac.reporting import export_session, summary, timeline_figure, timeline_rows
from traftrac.samples import SAMPLE_LINE, SAMPLE_SOURCE, SAMPLES, fetch_sample
from traftrac.storage import Store
from traftrac.video import inspect_video, preview_frame

st.set_page_config(page_title="Traftrac · entrance flow", page_icon="↔", layout="wide")
root = data_directory()
root.mkdir(parents=True, exist_ok=True)

st.title("Traftrac")
st.caption("ONE ENTRANCE · LOCAL VIDEO ANALYSIS")
st.write("Follow arrivals, departures, and the estimated number of people inside over time.")

with st.sidebar:
    st.subheader("Your recordings")
    screen = st.radio(
        "Workspace", ["Analyze recording", "Saved sessions"], label_visibility="collapsed"
    )
    st.divider()
    st.caption(
        "Video processing runs on this computer. Saved records contain counts and temporary "
        "track IDs. An annotated review video is optional."
    )
    st.caption(f"Local storage: {root}")


def show_session(session_id: str):
    with Store(root / "traftrac.db") as store:
        session = store.session(session_id)
        events = store.events(session_id)
        stats = summary(session, events)
        folder = root / "sessions" / session_id
        if not (folder / "report.html").exists() or session["status"] == "processing":
            folder = export_session(store, session_id, root)
    st.subheader(session["name"])
    st.caption(
        f"{session['source_name']} · {session['duration_seconds']:.1f} seconds · "
        f"{session['status']} · starting headcount {session['initial_inside']}"
    )
    if session["status"] != "complete":
        st.warning(
            f"This session is {session['status']}. Its timeline covers only analyzed footage."
        )
    if stats["negative_occupancy_detected"]:
        st.warning(
            "The estimate went below zero. Check the starting headcount, IN direction, "
            "and missed crossings. Negative values are preserved so counting drift is visible."
        )
    columns = st.columns(4)
    for column, label, key in zip(
        columns,
        ["Inflow", "Outflow", "Estimated inside", "Peak inside"],
        ["inflow", "outflow", "estimated_inside", "peak_inside"],
    ):
        column.metric(label, stats[key])
    interval = st.select_slider(
        "Flow chart interval",
        options=[1, 5, 10, 30, 60, 300],
        value=10,
        format_func=lambda v: f"{v} seconds",
        key=f"bucket-{session_id}",
    )
    st.plotly_chart(timeline_figure(session, events, interval), use_container_width=True)
    rows = timeline_rows(session, events)
    if session["duration_seconds"] > 0:
        at = st.slider(
            "Inspect a point in the recording",
            0.0,
            float(session["duration_seconds"]),
            0.0,
            step=0.1,
            key=f"inspect-{session_id}",
        )
        index = max(0, bisect.bisect_right([row["seconds"] for row in rows], at) - 1)
        selected = rows[index]
        st.info(
            f"At {at:.1f}s: estimated inside **{selected['estimated_inside']}** · "
            f"inflow {selected['inflow']} · outflow {selected['outflow']}"
        )
    st.caption(
        "Estimated inside = starting headcount + inflow − outflow. Times refer to the "
        "recording. Return visits produce additional crossings."
    )
    if session["recorded_at"]:
        st.caption(
            f"Recording starts at {session['recorded_at']}; timestamped rows are in the CSV."
        )
    if (folder / "review.mp4").exists():
        with st.expander("Review detections and crossings"):
            st.video(str(folder / "review.mp4"))
    downloads = st.columns(4)
    for col, name in zip(downloads, ["report.html", "timeline.csv", "events.csv", "summary.json"]):
        col.download_button(
            f"Download {name}",
            (folder / name).read_bytes(),
            name,
            key=f"download-{session_id}-{name}",
        )
    with st.expander("Crossing events"):
        st.dataframe(
            pd.DataFrame(events, columns=["frame", "seconds", "track_id", "direction"]),
            use_container_width=True,
            hide_index=True,
        )


if screen == "Saved sessions":
    with Store(root / "traftrac.db") as store:
        sessions = store.sessions()
    if not sessions:
        st.info("Analyze a recording to create your first session.")
    else:
        lookup = {s["id"]: s for s in sessions}
        selected_id = st.selectbox(
            "Saved session",
            list(lookup),
            format_func=lambda key: (
                f"{lookup[key]['name']} · {lookup[key]['created_at'][:16]} "
                f"· {lookup[key]['status']}"
            ),
        )
        show_session(selected_id)
    st.stop()

left, right = st.columns([1.5, 1], gap="large")
with left:
    st.subheader("1 · Choose a recording")
    source_type = st.radio(
        "Video source", ["Test sample", "Upload video", "Local file path"], horizontal=True
    )
    source = None
    if source_type == "Test sample":
        sample = st.selectbox("Test recording", list(SAMPLES), format_func=lambda v: SAMPLES[v])
        st.caption(f"CAVIAR project / IST 2001 37540 · CC BY-SA · [Source]({SAMPLE_SOURCE})")
        candidate = root / "samples" / f"{sample}.mpg"
        if not candidate.exists():
            if st.button("Download this test recording"):
                try:
                    with st.spinner("Downloading from the original dataset host…"):
                        fetch_sample(sample, root / "samples")
                    st.rerun()
                except (ValueError, OSError) as exc:
                    st.error(str(exc))
        else:
            source = candidate
    elif source_type == "Upload video":
        upload = st.file_uploader("Recording", type=["mp4", "mpg", "mpeg", "mov", "avi", "mkv"])
        if upload is not None:
            digest = hashlib.sha256(upload.getbuffer()).hexdigest()
            directory = root / "uploads" / digest
            directory.mkdir(parents=True, exist_ok=True)
            source = directory / Path(upload.name).name
            if not source.exists():
                source.write_bytes(upload.getbuffer())
    else:
        value = st.text_input("Path on this computer", placeholder=r"D:\Videos\entrance.mp4")
        if value:
            source = Path(value.strip().strip('"')).expanduser()
    st.caption("Analyze recorded video here. USB webcam capture is planned for the next version.")

if source is None:
    st.info("Choose a recording to place the entrance line and start counting.")
    st.stop()

try:
    info = inspect_video(source)
except (ValueError, OSError) as exc:
    st.error(str(exc))
    st.stop()

source_key = str(source.resolve())
if st.session_state.get("source_key") != source_key:
    st.session_state["source_key"] = source_key
    st.session_state["point_a"] = SAMPLE_LINE[0] if source_type == "Test sample" else (0.15, 0.6)
    st.session_state["point_b"] = SAMPLE_LINE[1] if source_type == "Test sample" else (0.85, 0.6)
    st.session_state.pop("last_click", None)
    st.session_state.pop("result", None)

with right:
    st.subheader("2 · Set up the count")
    name = st.text_input("Session name", value=source.stem.replace("_", " "))
    initial = st.number_input("People already inside at the start", min_value=0, value=0, step=1)
    reverse = st.checkbox("Reverse IN / OUT direction")
    st.caption(
        "The IN arrow must point into the room. Start with the room empty, or enter its "
        "known headcount at the beginning of the recording."
    )
    with st.expander("Analysis settings"):
        model = st.selectbox(
            "Person detector",
            ["yolox_s", "yolox_tiny"],
            help="Small is the default. Tiny is faster on slower CPUs.",
        )
        threshold = st.slider("Crossing confirmation observations", 1, 6, 2)
        margin_percent = st.slider("Line stability buffer (% of image height)", 0.0, 5.0, 1.5, 0.5)
        recorded_at = st.text_input(
            "Recording start (optional)", placeholder="2026-12-01T09:00:00-06:00"
        )
        save_review = st.checkbox("Save annotated review video", value=False)
        max_seconds = st.number_input(
            "Analyze first N seconds (0 = entire video)", min_value=0, value=0, step=10
        )

st.subheader("3 · Place the entrance line")
st.write(
    "Select an endpoint, then click the preview. Keep the line across the doorway, with "
    "room to see people on both sides. The dot at each person's feet triggers a crossing."
)
preview_at = st.slider(
    "Preview position", 0.0, max(0.1, info.duration - 1 / info.fps), 0.0, step=0.1
)
target = st.radio("Click to move", ["Point A", "Point B"], horizontal=True)
try:
    image = preview_frame(source, preview_at)
except ValueError as exc:
    st.error(str(exc))
    st.stop()

config = CountingConfig(
    line_start=st.session_state.point_a,
    line_end=st.session_state.point_b,
    reverse=reverse,
    initial_inside=int(initial),
    crossing_threshold=threshold,
    crossing_margin=margin_percent / 100,
    model=model,
)
preview = draw_gate(image.copy(), config)
display_width = min(960, info.width)
display_height = round(info.height * display_width / info.width)
preview = cv2.resize(preview, (display_width, display_height))
clicked = streamlit_image_coordinates(
    cv2.cvtColor(preview, cv2.COLOR_BGR2RGB),
    width=display_width,
    key=f"line-{source_key}-{preview_at}-{target}",
)
if clicked:
    signature = (source_key, target, preview_at, tuple(sorted(clicked.items())))
    if st.session_state.get("last_click") != signature:
        st.session_state["last_click"] = signature
        point = (
            min(1.0, max(0.0, clicked["x"] / display_width)),
            min(1.0, max(0.0, clicked["y"] / display_height)),
        )
        other = st.session_state.point_b if target == "Point A" else st.session_state.point_a
        if ((point[0] - other[0]) ** 2 + (point[1] - other[1]) ** 2) ** 0.5 >= 0.02:
            st.session_state["point_a" if target == "Point A" else "point_b"] = point
            st.rerun()
        else:
            st.warning("Choose a point farther from the other endpoint.")
st.caption(
    f"A {config.line_start[0]:.3f}, {config.line_start[1]:.3f} → "
    f"B {config.line_end[0]:.3f}, {config.line_end[1]:.3f} · "
    f"{info.width} × {info.height} · {info.fps:.2f} fps · {info.duration:.1f}s"
)

if st.button("Analyze recording", type="primary", use_container_width=True):
    try:
        started = recording_start(recorded_at)
        bar = st.progress(
            0.0, text="Preparing the person detector (first run downloads model weights)…"
        )
        live = st.empty()
        counts = st.empty()

        def update(index, seconds, video, annotated, entered, exited):
            bar.progress(
                min(1.0, (index + 1) / max(1, video.frames)),
                text=f"Analyzed {seconds:.1f} / {video.duration:.1f} seconds",
            )
            live.image(annotated, channels="BGR", width=min(960, video.width))
            counts.write(
                f"Inflow **{entered}** · Outflow **{exited}** · "
                f"Estimated inside **{initial + entered - exited}**"
            )

        with Store(root / "traftrac.db") as store:
            session_id = process_video(
                source,
                config,
                store,
                root,
                name or source.stem,
                recorded_at=started,
                save_review=save_review,
                progress=update,
                max_seconds=float(max_seconds) if max_seconds else None,
            )
        st.session_state["result"] = session_id
        bar.progress(1.0, text="Analysis finished. Session saved locally.")
        live.empty()
        counts.empty()
    except (ValueError, OSError, RuntimeError) as exc:
        st.error(f"Analysis stopped: {exc}")

if result := st.session_state.get("result"):
    st.divider()
    show_session(result)
