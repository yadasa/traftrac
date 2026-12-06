"""Local player + camera app. Video stays in the browser; inference receives bounded frames."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from traftrac.config import CountingConfig, data_directory
from traftrac.media import MediaLibrary

WEB_ROOT = Path(__file__).parent / "web"


def local_origin(origin: str | None) -> bool:
    if origin is None:
        return True  # local CLI/test clients do not send Origin
    parsed = urlparse(origin)
    return parsed.scheme in {"http", "https"} and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }


def create_app(root: Path | None = None, detector_factory=None):
    root = root or data_directory()
    root.mkdir(parents=True, exist_ok=True)
    media = MediaLibrary(root)

    @asynccontextmanager
    async def lifespan(app):
        if hasattr(app.state, "report_exports"):
            app.state.report_exports.start()
        try:
            yield
        finally:
            try:
                if hasattr(app.state, "cameras") and app.state.cameras.running:
                    await asyncio.to_thread(app.state.cameras.stop)
            finally:
                if hasattr(app.state, "cameras"):
                    if app.state.cameras.journal:
                        await asyncio.to_thread(app.state.cameras.journal.wait)
                    if app.state.cameras.clips:
                        await asyncio.to_thread(app.state.cameras.clips.close)
                if hasattr(app.state, "report_exports"):
                    await asyncio.to_thread(app.state.report_exports.stop)

    app = FastAPI(title="Traftrac", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.root = root
    app.state.media = media
    active = asyncio.Lock()
    detectors = {}

    @app.middleware("http")
    async def protect_local_app(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and not local_origin(
            request.headers.get("origin")
        ):
            return JSONResponse(
                {"detail": "Open Traftrac on this computer to change a count."}, status_code=403
            )
        response = await call_next(request)
        if request.url.path.startswith("/static/") or response.headers.get(
            "content-type", ""
        ).startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/")
    def index(session: str = ""):
        return FileResponse(WEB_ROOT / ("index.html" if session else "cameras.html"))

    @app.get("/video")
    def video_page():
        return FileResponse(WEB_ROOT / "index.html")

    @app.get("/api/info")
    def info():
        from traftrac.samples import modern_samples

        return {"samples": modern_samples(), "version": "0.4.0"}

    def import_stream(path, name=None):
        # Sample the latest frame count instead of queueing one response per frame.
        counts = None

        def progress(done, total):
            nonlocal counts
            counts = (done, total)

        def register():
            try:
                return {"media": media.register(path, name, progress=progress)}
            except Exception as exc:
                if name is not None:  # Only remove our failed upload copy.
                    path.unlink(missing_ok=True)
                return {"error": str(exc) or "Could not open this recording."}

        async def updates():
            task = asyncio.create_task(asyncio.to_thread(register))
            yield '{"phase":"prepare"}\n'
            last = None
            while not task.done():
                await asyncio.wait({task}, timeout=0.35)
                current = counts
                if current and current != last:
                    last = current
                    done, total = current
                    yield json.dumps({"phase": "convert", "done": done, "total": total}) + "\n"
            yield json.dumps(task.result()) + "\n"

        return StreamingResponse(
            updates(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/media/local")
    def local_file(payload: dict, progress: bool = False):
        try:
            raw = str(payload.get("path", "")).strip().strip('"')
            path = Path(re.sub(r"^/(?=[a-zA-Z]:/)", "", raw)).expanduser()
            if progress:
                return import_stream(path)
            return media.register(path)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/media/upload")
    async def upload(file: UploadFile = File(...), progress: bool = False):
        name = Path(file.filename or "recording.mp4").name
        path = root / "uploads" / uuid.uuid4().hex / name
        path.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        try:
            with path.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 2 * 1024**3:
                        raise ValueError("For recordings over 2 GB, use the file path instead.")
                    output.write(chunk)
            if progress:
                return import_stream(path, name)
            return await asyncio.to_thread(media.register, path, name)
        except (ValueError, OSError) as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/samples/{key}")
    async def sample(key: str):
        from traftrac.samples import fetch_modern_sample

        try:
            path, details = await asyncio.to_thread(fetch_modern_sample, key, root / "samples")
            return await asyncio.to_thread(media.register, path, details["name"], details)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/media/{media_id}")
    def media_info(media_id: str):
        try:
            return media.public(media.get(media_id))
        except (ValueError, OSError) as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.put("/api/media/{media_id}/guide")
    def save_guide(media_id: str, guide: dict):
        try:
            if set(guide) != {"line_start", "line_end", "reverse", "door_box"} or not isinstance(
                guide["reverse"], bool
            ):
                raise ValueError("Invalid doorway settings.")
            CountingConfig(**guide)
            media.save_guide(media_id, guide)
        except (TypeError, ValueError, KeyError, IndexError, OverflowError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"saved": True}

    @app.get("/api/media/{media_id}/video")
    def video(media_id: str):
        try:
            path = media.browser_video(media_id)
            return FileResponse(
                path, media_type="video/webm" if path.suffix == ".webm" else "video/mp4"
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/sessions")
    def sessions():
        from traftrac.reporting import summary
        from traftrac.storage import Store

        with Store(root / "traftrac.db") as store:
            return [summary(row, store.events(row["id"])) for row in store.sessions()]

    @app.get("/api/sessions/{session_id}")
    def session(session_id: str):
        from traftrac.reporting import export_session, summary, timeline_rows
        from traftrac.storage import Store

        try:
            with Store(root / "traftrac.db") as store:
                row = store.session(session_id)
                events = store.events(session_id)
                folder = export_session(store, session_id, root)
            metadata = (
                json.loads((folder / "source.json").read_text())
                if (folder / "source.json").exists()
                else {}
            )
            tracking = []
            if (folder / "tracking.jsonl").exists():
                with (folder / "tracking.jsonl").open(encoding="utf-8") as stream:
                    tracking = [json.loads(line) for line in stream if line.strip()]
            source = None
            if metadata.get("media_id"):
                try:
                    source = media.public(media.get(metadata["media_id"]))
                except ValueError:
                    pass
            return {
                "summary": summary(row, events),
                "events": events,
                "timeline": timeline_rows(row, events),
                "tracking": tracking,
                "source": source,
                "metadata": metadata,
            }
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/sessions/{session_id}/export/{name}")
    def download(session_id: str, name: str):
        from traftrac.storage import Store

        if name not in {"report.html", "events.csv", "timeline.csv", "summary.json", "review.mp4"}:
            raise HTTPException(404, "Report not found.")
        with Store(root / "traftrac.db") as store:
            try:
                store.session(session_id)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
        path = root / "sessions" / session_id / name
        if not path.is_file():
            raise HTTPException(404, "This file is not available for this count.")
        return FileResponse(path, filename=name)

    @app.websocket("/api/count")
    async def count(socket: WebSocket):
        if not local_origin(socket.headers.get("origin")):
            await socket.close(code=1008)
            return
        await socket.accept()
        if active.locked() or app.state.cameras.count or app.state.cameras.resume:
            await socket.send_json(
                {"type": "error", "message": "Stop the other camera or count first."}
            )
            await socket.close()
            return
        await active.acquire()
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="traftrac-count")
        loop = asyncio.get_running_loop()
        engine = store = tracking_file = recording = None
        completed = False

        async def in_worker(fn, *args):
            return await loop.run_in_executor(worker, fn, *args)

        try:
            start = await asyncio.wait_for(socket.receive_json(), timeout=15)
            config = CountingConfig(**start.get("config", {}))
            width, height = int(start.get("width", 0)), int(start.get("height", 0))
            fps = float(start.get("fps", 10))
            device = start.get("device", "auto")
            if device not in {"auto", "cpu"}:
                raise ValueError("Choose automatic acceleration or CPU.")
            mode = start.get("mode", "recording")
            if mode not in {"recording", "camera"}:
                raise ValueError("Choose a recording or a camera.")
            if mode == "camera" and app.state.cameras.running:
                raise ValueError("Disconnect cameras on Today before opening a browser webcam.")
            source = media.get(start["media_id"]) if mode == "recording" else None
            await socket.send_json({"type": "loading", "message": "Getting the tracking ready…"})

            if source and start.get("native_frames"):
                from traftrac.recording import Recording

                recording = await in_worker(Recording, source, fps)
                fps = recording.rate

            def prepare():
                from traftrac.detector import prepare_detector
                from traftrac.live import LiveCount
                from traftrac.storage import Store

                key = (config.model, config.detection_threshold, device)
                if key not in detectors:
                    detectors[key] = (
                        detector_factory(config, root / "models", device)
                        if detector_factory
                        else prepare_detector(config, root / "models", device)
                    )
                    if hasattr(detectors[key], "warmup"):
                        detectors[key].warmup()
                connection = Store(root / "traftrac.db")
                try:
                    runtime = LiveCount(
                        config,
                        detectors[key],
                        connection,
                        str(start.get("name", "At the doors")),
                        width,
                        height,
                        fps,
                        source["name"] if source else "USB webcam",
                    )
                except BaseException:
                    connection.close()
                    raise
                return runtime, connection

            engine, store = await in_worker(prepare)
            folder = root / "sessions" / engine.session_id
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "source.json").write_text(
                json.dumps(
                    {
                        "mode": mode,
                        "media_id": source["id"] if source else None,
                        "source_fps": start.get("source_fps"),
                        "target_fps": start.get("fps"),
                        "width": width,
                        "height": height,
                        "provider": getattr(engine.detector, "provider", "CPUExecutionProvider"),
                        "display": "native video; sampled inference; interpolated tracking overlay",
                    }
                ),
                encoding="utf-8",
            )
            tracking_file = (folder / "tracking.jsonl").open("w", encoding="utf-8")
            await socket.send_json(
                {
                    "type": "ready",
                    "session_id": engine.session_id,
                    "provider": getattr(engine.detector, "provider", "CPUExecutionProvider"),
                }
            )

            async def advance(until, limit=None):
                taken = 0
                while limit is None or taken < limit:
                    item = await in_worker(recording.step, engine, until)
                    if item is None:
                        break
                    tracking_file.write(json.dumps(item, separators=(",", ":")) + "\n")
                    await socket.send_json({**item, "native": True})
                    taken += 1
                tracking_file.flush()

            from traftrac.live import decode_packet

            while True:
                message = await asyncio.wait_for(socket.receive(), timeout=120)
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text"):
                    command = json.loads(message["text"])
                    if recording and command.get("type") == "playhead":
                        seconds = float(command["seconds"])
                        if not 0 <= seconds < 1e8:
                            raise ValueError("Invalid playback time.")
                        await advance(seconds, 6)
                        await socket.send_json({"type": "caught_up"})
                        continue
                    if command.get("type") == "finish":
                        if recording and command.get("complete"):
                            await advance(float("inf"))
                        status = "complete" if command.get("complete") else "stopped"
                        await in_worker(engine.finish, status)
                        completed = True
                        break
                    if command.get("type") == "ping":
                        await socket.send_json({"type": "pong"})
                    continue
                seconds, frame_index, frame = decode_packet(message["bytes"], width, height)
                response = await in_worker(engine.process, seconds, frame_index, frame)
                tracking_file.write(json.dumps(response, separators=(",", ":")) + "\n")
                tracking_file.flush()
                await socket.send_json(response)
            if completed:
                from traftrac.reporting import export_session

                await in_worker(export_session, store, engine.session_id, root)
                await socket.send_json({"type": "finished", "session_id": engine.session_id})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            if engine:
                await in_worker(engine.finish, "interrupted", str(exc))
            try:
                await socket.send_json(
                    {"type": "error", "message": str(exc) or "The connection timed out."}
                )
            except (RuntimeError, WebSocketDisconnect):
                pass
        finally:
            if recording:
                await in_worker(recording.close)
            if tracking_file:
                tracking_file.close()
            if engine and not engine.finished:
                await in_worker(engine.finish, "interrupted", "The video connection closed.")
            if store:
                await in_worker(store.close)
            worker.shutdown(wait=False)
            active.release()
            try:
                await socket.close()
            except (RuntimeError, WebSocketDisconnect):
                pass

    from traftrac.camera_api import install_camera_api

    install_camera_api(app, root, media, active, local_origin, WEB_ROOT, detector_factory)
    app.mount("/static", StaticFiles(directory=WEB_ROOT), name="static")
    return app


def main():
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Open Traftrac on this computer.")
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()
    from traftrac.supervisor import exclusive

    with exclusive(data_directory()):
        app = create_app()
        app.state.cameras.recover()
        uvicorn.run(app, host="127.0.0.1", port=args.port, ws_max_size=2_100_000, access_log=False)


if __name__ == "__main__":
    main()
