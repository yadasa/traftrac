from __future__ import annotations

import asyncio

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

from traftrac.camera_runtime import CameraManager
from traftrac.site_config import SiteConfig


def install_camera_api(app, root, media, active, local_origin, web_root, detector_factory=None):
    manager = CameraManager(root, media, detector_factory)
    app.state.cameras = manager
    from traftrac.services import LocalSettings, ReportExports

    settings = LocalSettings(root)
    from traftrac.clips import ClipArchive

    manager.clips = ClipArchive(root, settings)
    app.state.services = settings
    app.state.report_exports = ReportExports(root, manager.store, settings)

    @app.get("/api/devices/usb")
    def usb_devices():
        from traftrac.discovery import usb_devices as discover

        try:
            return discover()
        except (ImportError, OSError) as exc:
            raise HTTPException(
                503, "USB camera discovery is unavailable. Enter an index manually."
            ) from exc

    @app.post("/api/devices/network")
    def network_devices():
        from traftrac.discovery import network_devices as discover

        try:
            return discover()
        except OSError as exc:
            raise HTTPException(
                503, "Network discovery is unavailable. Enter the stream URL manually."
            ) from exc

    @app.get("/api/services")
    def service_settings():
        return settings.get()

    @app.put("/api/services/settings")
    def save_service_settings(payload: dict):
        try:
            return settings.update(
                {k: v for k, v in payload.items() if k in {"clips", "clip_limit_mb", "exports"}}
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/services/presets")
    def save_preset(payload: dict):
        try:
            return settings.save_preset(payload, {c.id for c in manager.config.cameras})
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/report-exports")
    def export_runs():
        return app.state.report_exports.list_runs()

    @app.post("/api/report-exports/run")
    def run_exports():
        try:
            return {"id": app.state.report_exports.run_now()}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/report-exports/{identity}/{filename}")
    def download_export(identity: str, filename: str):
        try:
            path = app.state.report_exports.file(identity, filename)
            return FileResponse(path, filename=path.name)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/cameras")
    def camera_page():
        return FileResponse(web_root / "cameras.html")

    @app.get("/reports")
    def reports_page():
        return FileResponse(web_root / "reports.html")

    @app.get("/review")
    def review_page():
        return FileResponse(web_root / "review.html")

    @app.post("/api/site/sessions/{session_id}/accuracy")
    def check_accuracy(session_id: str, payload: dict):
        from traftrac.accuracy import evaluate

        try:
            data = manager.store.get(session_id)
            door = payload["door_id"]
            if door not in [d["id"] for d in data["doors"]]:
                raise ValueError("Choose a door.")
            manual = payload["manual"]
            if not isinstance(manual, list) or len(manual) > 20000:
                raise ValueError("Invalid tally.")
            rows = [dict(seconds=r["seconds"], direction=r["direction"]) for r in manual]
            return evaluate(rows, [e for e in data["events"] if e["door_id"] == door])
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise HTTPException(
                400, "Check the door, elapsed seconds and in/out directions."
            ) from exc

    @app.get("/api/site/sessions/{session_id}/clips")
    def review_clips(session_id: str):
        from traftrac.clips import clip_catalogue

        try:
            data = manager.store.get(session_id)
            return {
                "doors": data["doors"],
                "enabled": data["configuration"].get("review_clips", False),
                "clips": clip_catalogue(root, session_id),
                "events": data["events"],
                "cameras": data["configuration"]["cameras"],
            }
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/clips/{session_id}/{event_id}/{camera_id}.mp4")
    def review_video(session_id: str, event_id: str, camera_id: str):
        import re

        if (
            not re.fullmatch(r"[a-f0-9]{32}", session_id)
            or not re.fullmatch(r"[a-f0-9]{32}", event_id)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", camera_id)
        ):
            raise HTTPException(404, "Clip not found.")
        path = root / "clips" / session_id / event_id / f"{camera_id}.mp4"
        if not path.is_file():
            raise HTTPException(404, "Clip not found.")
        return FileResponse(path, media_type="video/mp4")

    @app.get("/api/history")
    def history(q: str = "", start: str = "", end: str = "", door: str = "", kind: str = ""):
        from traftrac.history import catalogue

        try:
            return catalogue(root, manager.store, q, start, end, door, kind)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/reports/compare")
    def compare(ids: str):
        from traftrac.history import comparison

        try:
            return comparison(root, manager.store, ids.split(","))
        except (ValueError, KeyError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/history/video/{session_id}/report")
    def video_report(session_id: str):
        from traftrac.reporting import export_session
        from traftrac.storage import Store

        try:
            with Store(root / "traftrac.db") as store:
                folder = export_session(store, session_id, root)
            return FileResponse(folder / "report.html")
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/config")
    def configuration():
        return manager.config.public()

    @app.put("/api/site/config")
    def save_configuration(payload: dict):
        try:
            config = SiteConfig.from_dict(payload)
            manager.save_config(config)
            return config.public()
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/site/state")
    def state():
        return manager.snapshot()

    @app.post("/api/site/start")
    async def start_cameras():
        if active.locked():
            raise HTTPException(409, "Stop the video count before opening these cameras.")
        async with active:
            try:
                manager.start()
                return manager.snapshot()
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc

    @app.post("/api/site/stop")
    async def stop_cameras():
        try:
            await asyncio.to_thread(manager.stop)
            return manager.snapshot()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/site/count/start")
    async def start_count(payload: dict):
        if active.locked():
            raise HTTPException(409, "Finish the video test before counting.")
        await active.acquire()
        try:
            session_id = await asyncio.to_thread(
                manager.start_count,
                payload.get("name", "Count"),
                payload.get("initial_inside", 0),
                payload.get("test", False),
                payload.get("scheduled_at"),
            )
            return {"session_id": session_id}
        except (ValueError, TimeoutError) as exc:
            raise HTTPException(409, str(exc) or "Camera service is busy.") from exc

        finally:
            active.release()

    @app.post("/api/site/count/stop")
    async def stop_count():
        try:
            session_id = await asyncio.to_thread(manager.finish_count)
            return {"session_id": session_id}
        except (ValueError, TimeoutError) as exc:
            raise HTTPException(409, str(exc) or "Camera service is busy.") from exc

    @app.post("/api/site/count/adjust")
    async def adjust_count(payload: dict):
        try:
            return await asyncio.to_thread(
                manager.adjust,
                payload.get("delta"),
                payload.get("reason"),
                payload.get("id"),
                payload.get("headcount"),
                payload.get("session_id"),
            )
        except (ValueError, TimeoutError) as exc:
            raise HTTPException(409, str(exc) or "Camera service is busy.") from exc

    @app.get("/api/site/cameras/{camera_id}/preview")
    async def preview(camera_id: str):
        if camera_id not in manager.readers:
            raise HTTPException(404, "Camera not running.")

        async def frames():
            last_sequence = -1
            while manager.running:
                reader = manager.readers.get(camera_id)
                if reader is None:
                    return
                sequence, jpeg = reader.preview()
                if jpeg and sequence != last_sequence:
                    last_sequence = sequence
                    yield (
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(jpeg)).encode()
                        + b"\r\n\r\n"
                        + jpeg
                        + b"\r\n"
                    )
                await asyncio.sleep(1 / 60)

        return StreamingResponse(
            frames(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/site/cameras/{camera_id}/frame")
    def frame(camera_id: str, at: float | None = None):
        reader = manager.readers.get(camera_id)
        jpeg = reader.preview()[1] if reader else None
        timestamp = None
        if at is not None:
            import math

            if not math.isfinite(at):
                raise HTTPException(400, "Invalid frame time.")
            buffered = reader.frame_at(at) if reader else None
            if not buffered:
                raise HTTPException(409, "No buffered frame at that time. Freeze the views again.")
            timestamp, jpeg = buffered
        if not jpeg:
            raise HTTPException(404, "No camera frame yet.")
        return Response(
            jpeg,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store", "X-Frame-Time": str(timestamp or 0)},
        )

    @app.websocket("/api/site/stream")
    async def stream(socket: WebSocket):
        if not local_origin(socket.headers.get("origin")):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            while True:
                await socket.send_json(manager.snapshot())
                await asyncio.sleep(0.1)
        except (WebSocketDisconnect, RuntimeError):
            pass

    @app.get("/api/site/sessions")
    def sessions():
        return manager.store.sessions()

    @app.get("/api/site/sessions/{session_id}")
    def session(session_id: str):
        try:
            return manager.store.get(session_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/sessions/{session_id}/events.csv")
    def events_csv(session_id: str):
        try:
            return Response(
                manager.store.csv(session_id),
                media_type="text/csv",
                headers={"Content-Disposition": 'attachment; filename="crossings.csv"'},
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/sessions/{session_id}/export/{kind}.csv")
    def export_csv(session_id: str, kind: str):
        try:
            return Response(
                manager.store.csv(session_id, kind),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{kind}.csv"'},
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/sessions/{session_id}/bundle.zip")
    def report_bundle(session_id: str):
        from traftrac.site_report import bundle

        try:
            return Response(
                bundle(manager.store, session_id),
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="attendance-report.zip"'},
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/site/sessions/{session_id}/report")
    def report(session_id: str):
        try:
            return HTMLResponse(manager.store.report(session_id))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    return manager
