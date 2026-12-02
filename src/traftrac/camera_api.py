from __future__ import annotations

import asyncio

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

from traftrac.camera_runtime import CameraManager
from traftrac.site_config import SiteConfig


def install_camera_api(app, root, media, active, local_origin, web_root, detector_factory=None):
    manager = CameraManager(root, media, detector_factory)
    app.state.cameras = manager

    @app.get("/cameras")
    def camera_page():
        return FileResponse(web_root / "cameras.html")

    @app.get("/reports")
    def reports_page():
        return FileResponse(web_root / "reports.html")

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
        try:
            session_id = await asyncio.to_thread(
                manager.start_count, payload.get("name", "Count"), payload.get("initial_inside", 0)
            )
            return {"session_id": session_id}
        except (ValueError, TimeoutError) as exc:
            raise HTTPException(409, str(exc) or "Camera service is busy.") from exc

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
                manager.adjust, payload.get("delta"), payload.get("reason"), payload.get("id")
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
    def frame(camera_id: str):
        reader = manager.readers.get(camera_id)
        jpeg = reader.preview()[1] if reader else None
        if not jpeg:
            raise HTTPException(404, "No camera frame yet.")
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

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
