from fastapi.testclient import TestClient

from traftrac.server import create_app
from traftrac.site_config import Door, SiteConfig


def test_compare_selected_door_without_clips(tmp_path):
    app = create_app(tmp_path)
    store = app.state.cameras.store
    config = SiteConfig([Door("a", "Main"), Door("b", "Side")], [])
    sid = store.create("Walk", 0, config, test=True)
    store.append(
        sid,
        [
            dict(id=d, door_id=d, direction="in", track_id=1, seconds=2, cameras=[])
            for d in ("a", "b")
        ],
        3,
    )
    store.finish(sid, 3)
    with TestClient(app) as client:
        url = f"/api/site/sessions/{sid}/accuracy"
        manual = [{"direction": "in", "seconds": 1.9}]
        result = client.post(url, json={"manual": manual, "door_id": "a"}).json()
        assert result["matched"]["in"] == 1
        assert result["extra"]["in"] == 0
        assert client.post(url, json={"manual": manual, "door_id": "c"}).status_code == 400
        assert 'id="serviceOptions"' in client.get("/").text
        assert "Video test" in client.get("/video").text
