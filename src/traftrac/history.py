"""A shared catalogue over existing video sessions and camera sessions."""

from datetime import datetime

from traftrac.analytics import flow_timeline, intervals
from traftrac.storage import Store


def legacy_data(session, events):
    timeline = flow_timeline(
        session["initial_inside"],
        [{**event, "id": str(i)} for i, event in enumerate(events)],
        duration=session["duration_seconds"],
    )
    return {
        "name": session["name"],
        "inflow": timeline[-1]["inflow"],
        "outflow": timeline[-1]["outflow"],
        "inside": timeline[-1]["inside"],
        "peak": max(r["inside"] for r in timeline),
        "duration": session["duration_seconds"],
        "is_test": True,
        "started_at": session["recorded_at"] or session["created_at"],
        "scheduled_at": None,
        "events": events,
        "needs_check": False,
        "timeline": timeline,
        "intervals": intervals(events, session["duration_seconds"]),
        "doors": [],
    }


def catalogue(root, site_store, query="", start="", end="", door="", kind=""):
    rows = []
    for row in site_store.sessions():
        rows.append(
            {
                **row,
                "kind": "site",
                "key": f"site:{row['id']}",
                "report_url": f"/api/site/sessions/{row['id']}/report",
            }
        )
    with Store(root / "traftrac.db") as store:
        for session in store.sessions():
            row = legacy_data(session, store.events(session["id"]))
            rows.append(
                {
                    "id": session["id"],
                    "key": f"video:{session['id']}",
                    "kind": "video",
                    "is_test": True,
                    "name": row["name"],
                    "status": session["status"],
                    "started_at": session["recorded_at"] or session["created_at"],
                    "inflow": row["inflow"],
                    "outflow": row["outflow"],
                    "inside": row["inside"],
                    "peak": row["peak"],
                    "duration": row["duration"],
                    "doors": [],
                    "report_url": f"/api/history/video/{session['id']}/report",
                    "replay_url": f"/?session={session['id']}",
                }
            )
    for boundary in (start, end):
        if boundary:
            datetime.strptime(boundary, "%Y-%m-%d")
    result = []
    for row in rows:
        date = datetime.fromisoformat(row["started_at"]).astimezone().date().isoformat()
        if query.casefold() not in row["name"].casefold() or (kind and row["kind"] != kind):
            continue
        if (start and date < start) or (end and date > end):
            continue
        if door and not any(d["id"] == door for d in row["doors"]):
            continue
        result.append(row)
    return sorted(result, key=lambda r: r["started_at"], reverse=True)


def comparison(root, site_store, keys):
    if not 1 <= len(keys) <= 6:
        raise ValueError("Choose one to six counts.")
    rows = []
    for key in dict.fromkeys(keys):
        kind, identity = key.split(":", 1)
        if kind == "site":
            data = site_store.get(identity)
        elif kind == "video":
            with Store(root / "traftrac.db") as store:
                session = store.session(identity)
                events = store.events(identity)
                data = legacy_data(session, events)
        else:
            raise ValueError("Unknown count type.")
        rows.append(
            {
                "key": key,
                **{
                    field: data[field]
                    for field in (
                        "name",
                        "is_test",
                        "started_at",
                        "scheduled_at",
                        "events",
                        "needs_check",
                        "inflow",
                        "outflow",
                        "inside",
                        "peak",
                        "duration",
                        "timeline",
                        "intervals",
                        "doors",
                    )
                },
            }
        )
    return rows
