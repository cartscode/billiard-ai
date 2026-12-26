import io

import cv2
import numpy as np
import pytest
from openpyxl import load_workbook
from PIL import Image

import App
import matchdesk as desk
from scripts.rack_watch import RackWatch


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "STORE", tmp_path / "matches")
    monkeypatch.setattr(desk, "session", dict(running=False, crops={}, status="Idle"))
    monkeypatch.setattr(desk, "active_config", {})
    monkeypatch.setattr(desk, "labels", desk.labels.copy())
    monkeypatch.setattr(desk, "stop", desk.threading.Event())
    return App.app.test_client()


def test_profile_photo_career(client):
    assert (
        client.post(
            "/desk/photo", data=b"bad", headers={"X-Desk": "portrait"}
        ).status_code
        == 400
    )
    buf = io.BytesIO()
    Image.new("RGB", (120, 140), "green").save(buf, format="PNG")
    photo = client.post(
        "/desk/photo", data=buf.getvalue(), headers={"X-Desk": "portrait"}
    ).json["photo"]
    assert client.get("/desk/photo/" + photo).content_type == "image/jpeg"
    a = client.post(
        "/desk/profile",
        json=dict(
            name="A",
            photo=photo,
            nickname="Ace",
            team="Team Green",
            nationality="PH",
            kit="green",
        ),
    ).json
    assert client.get("/desk/state").json["profiles"] == [a]
    client.post("/desk/action", json=dict(op="start", players=[a, dict(name="B")]))
    m = client.get("/desk/state").json["match"]
    key = m["key"]
    assert m["players"][0] == a
    for _ in range(13):
        assert (
            client.post(
                "/desk/action", json=dict(op="shot", key=key, kind="Legal", pots=[9])
            ).status_code
            == 200
        )
    assert client.get("/desk/career/" + a["id"]).json["totals"]["wins"] == 1
    ws = load_workbook(io.BytesIO(client.get("/desk/excel/" + key).data))[
        "Player Statistics"
    ]
    row = dict(zip(*list(ws.values)[:2]))
    assert row["Team"] == "Team Green" and row["Match Side"] == "A"
    assert "Photo" not in row


def test_assign_only_unique_jerseys(client):
    for name, kit in [("Ann", "blue"), ("Bea", "black"), ("Cam", "black")]:
        client.post("/desk/profile", json=dict(name=name, kit=kit))
    m = dict(players=desk.register([{}, {}], True), events=[], key="a" * 32, edits=[])
    desk.persist(m)
    desk.on_rack(m["key"], "preparing", 15, ["blue", "black"])
    loaded = desk.load(m["key"])
    assert loaded["players"][0]["name"] == "Ann"
    assert not loaded["players"][1]["id"]
    assert loaded["phase"] == "preparing"
    desk.on_rack(m["key"], "lifted", 19, ["blue", "black"])
    assert desk.load(m["key"])["started_at"] == 19


def test_labels_and_source(client, tmp_path, monkeypatch):
    assert client.get("/desk/broadcast").status_code == 200
    assert client.post("/desk/labels", json={"clean": True, "paths": True}).json[
        "paths"
    ]
    assert client.post("/desk/labels", json={"bad": True}).status_code == 400
    monkeypatch.setattr(desk, "ROOT", tmp_path)
    for url in [
        "https://vdo.ninja.example.org/?view=xyz",
        "http://127.0.0.1",
        "https://vdo.ninja/?push=123",
        "vdo.ninja/?view=ab&view=cd",
    ]:
        assert client.post("/desk/vdo", json={"url": url}).status_code == 400
    assert (
        client.post("/desk/vdo", json={"url": "vdo.ninja/?view=abc_TEST"}).json["view"]
        == "abc_TEST"
    )
    assert client.get("/desk/vdo").json["view"] == "abc_TEST"


def test_manual_break_resume(client):
    client.post(
        "/desk/action", json=dict(op="start", players=[{"name": "A"}, {"name": "B"}])
    )

    def state():
        return client.get("/desk/state").json["match"]

    key = state()["key"]
    client.post("/desk/action", json=dict(op="shot", kind="Legal", pots=[9], key=key))
    assert state()["phase"] == "break"
    client.post("/desk/action", json=dict(op="play", key=key))
    assert state()["phase"] == "playing" and state()["score"] == [1, 0]
    client.post("/desk/action", json=dict(op="undo", key=key))
    assert state()["score"] == [0, 0]


def test_lift_debounce():
    im = np.full((540, 960, 3), 110, np.uint8)
    dets = []
    for i, (x, y) in enumerate(
        [
            (290, 270),
            (305, 261),
            (305, 279),
            (320, 253),
            (320, 270),
            (320, 287),
            (335, 261),
            (335, 279),
            (350, 270),
        ]
    ):
        dets.append(
            {
                "class": str(i + 1) + "_ball",
                "bbox": [x / 960, y / 540, x / 960, y / 540],
            }
        )
    held = im.copy()
    cv2.polylines(
        held, [np.int32([[280, 222], [280, 318], [365, 270]])], True, (245, 245, 245), 3
    )
    watch = RackWatch()
    assert all(watch.update(im, dets, i / 10) is None for i in range(6))
    assert [
        watch.update(f, dets, t / 10)
        for t, f in enumerate([held, held, im, im, im, im], 6)
    ] == [None, "preparing", None, None, "lifted", None]


def test_cloud_requires_configuration(client, monkeypatch):
    for p, k in [("openai", "OPENAI_API_KEY"), ("claude", "ANTHROPIC_API_KEY")]:
        monkeypatch.delenv(k, raising=False)
        assert (
            client.post("/desk/training/advice", json={"provider": p}).status_code
            == 400
        )
    assert (
        client.post(
            "/desk/training/run",
            json={"config": {"imgsz": 640, "freeze": -1, "lr0": 0.0001}},
        ).status_code
        == 400
    )
