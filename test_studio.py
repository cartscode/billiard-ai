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
    client.post(
        "/desk/action",
        json=dict(op="start", confirmed=True, players=[a, dict(name="B")]),
    )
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
        "/desk/action",
        json=dict(op="start", confirmed=True, players=[{"name": "A"}, {"name": "B"}]),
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


def test_assignment_control_and_camera_review(client, monkeypatch):
    monkeypatch.setattr(desk, "view_id", lambda: "demo")
    monkeypatch.setattr(desk, "capture", lambda *args: None)
    monkeypatch.setattr(desk, "setup_check", dict(  # a live source needs a passed check first
        level="green", live=True, sources=["vdo"], settings=desk.performance(desk.DEFAULTS)))

    def action(op, **data):
        return client.post("/desk/action", json={"op": op, **data})

    assert (
        action(
            "start",
            confirmed=True,
            players=[dict(name="A", kit="lime"), dict(name="B", kit="yellow")],
            sources=["vdo"],
            arm=True,
            auto_break=True,
            auto_assign=False,
        ).status_code
        == 200
    )
    m = desk.load()
    key = m["key"]
    desk.on_rack(key, "lifted", 1, ["yellow", "lime"])
    m = desk.load()
    assert m["phase"] == "playing" and not m["auto_assign"]
    start = dict(pending=True, capture_id="one", time=2, source="Camera")
    desk.camera_event(m, start)
    assert desk.score(desk.load())["breaking"]

    def confirm(name):
        assert action("confirm", key=key, id=name).status_code == 200

    finish = dict(
        capture_id="one",
        source="Camera",
        kind="Auto",
        pots=[1],
        first=1,
        kit="yellow",
        time=2,
    )
    desk.camera_event(m, finish.copy())
    desk.camera_event(m, finish.copy())
    assert desk.score(desk.load())["shots"] == []
    confirm("one")
    s = desk.score(desk.load())
    assert len(s["shots"]) == 1 and s["shots"][0]["player"] == "A"
    assert action("auto_assign", key=key, enabled=True).status_code == 200
    m = desk.load()
    desk.camera_event(m, dict(start, capture_id="two", time=5))
    desk.camera_event(m, dict(finish, capture_id="two", first=2, pots=[2], time=5))
    confirm("two")
    m = desk.load()
    last = desk.score(m)["shots"][-1]
    assert last["player"] == "A" and last["source"] == "Turn order · yellow"  # the shirt only warns
    desk.camera_event(m, dict(start, capture_id="three", time=9))
    s = desk.score(desk.load())
    assert len(s["shots"]) == 2 and s["current"] == 0
    assert (
        action("shot", key=key, resolve="three", kind="Scratch", pots=[9]).status_code
        == 200
    )
    s = desk.score(desk.load())
    assert s["hand"] and s["shots"][-1]["respot"] and s["shots"][-1]["time"] == 9
    assert [r["number"] for r in s["shots"]] == [1, 2, 3]
    assert action("shot", key=key, resolve="three", kind="Scratch").status_code == 400


def test_operator_lock_and_table_inventory(client, monkeypatch):
    from arena_capture import StreamTracker, active_detections

    players = [dict(name="Green", kit="lime"), dict(name="Gold", kit="yellow")]

    def post(op, **kw):
        return client.post("/desk/action", json=dict(op=op, **kw))

    assert post("start", players=players).status_code == 400
    assert post("start", players=[{}, {}], confirmed=True).status_code == 400
    assert desk.load() is None
    assert post("start", players=players, confirmed=True).status_code == 200
    m = desk.load()
    assert m["locked_at"]
    key = m["key"]
    desk.active_config["key"] = key
    assert (
        post("assign", key=key, player=0, id=m["players"][1]["id"]).status_code == 400
    )
    profile = client.post("/desk/profile", json=dict(name="Third", kit="red")).json
    assert post("assign", key=key, player=0, id=profile["id"]).status_code == 400
    desk.on_rack(key, "lifted", 4, ["yellow", "lime"])
    assert desk.load()["players"] == m["players"]
    tr = StreamTracker()
    detections = [
        {"class": name} for name in ("1_ball", "9_ball", "cue_ball", "pocket")
    ]

    def names():
        return [
            x["class"]
            for x in active_detections(tr, detections, desk.active_config["remaining"])
        ]

    tr.tracks["1_ball"] = object()
    tr.rest["1_ball"] = (0, 0)
    assert post("shot", key=key, kind="Legal", pots=[1]).status_code == 200
    assert names() == ["9_ball", "cue_ball", "pocket"]
    assert "1_ball" not in tr.tracks and not tr.rest
    assert post("undo", key=key).status_code == 200 and "1_ball" in names()
    assert post("shot", key=key, kind="Scratch", pots=[1, 9]).status_code == 200
    assert "9_ball" in names() and "1_ball" not in names()
    assert post("shot", key=key, kind="Legal", pots=[9]).status_code == 200
    assert "1_ball" in names()
    s = desk.score(desk.load())
    assert s["shots"][0]["ball_in_hand"] and s["shots"][1]["score_after"] == "0 - 1"
    assert s["shots"][0]["jersey"] == "lime" and s["shots"][1]["next_player"] == "Gold"


def test_guided_desk_config(client):
    config = client.get("/desk/config").json
    assert config["choices"]["fps"][1] == [5, 10, 15, 20, 30, 60]
    assert config["defaults"]["fps"] == 10

    def start(**kw):
        return client.post(
            "/desk/action",
            json=dict(
                op="start",
                confirmed=True,
                players=[dict(name="A"), dict(name="B")],
                **kw,
            ),
        )

    for bad in (
        {"fps": 120},
        {"device": "other"},
        {"model": "../x"},
        {"still_speed": 0.04, "move_speed": 0.02},
        {"start_frames": 1.5},
        {"confidence": False},
    ):
        assert start(settings=bad).status_code == 400
    assert start(calibration=[[1, 2]] * 6).status_code == 400
    assert desk.load() is None
    assert (
        start(
            settings={"fps": 20, "size": "960", "jersey": 0.8},
            venue="test venue",
            table="4",
        ).status_code
        == 200
    )
    m = desk.load()
    assert m["settings"]["fps"] == 20 and m["settings"]["jersey"] == 0.8
    assert m["settings"]["size"] == "960" and m["table"] == "4"
    assert client.get("/desk/media/foo/bogus/0").status_code == 404


def test_review_safety_separate_from_miss(client):
    def post(op, **args):
        return client.post("/desk/action", json={"op": op, **args})

    post(
        "start",
        confirmed=True,
        players=[dict(name="A"), dict(name="B")],
        break_start=False,
    )
    key = desk.load()["key"]
    assert post("shot", key=key, kind="Auto", pots=[]).status_code == 200
    assert (
        post("shot", key=key, kind="Safety", first=1, rails=1, pots=[]).status_code
        == 200
    )
    assert post("shot", key=key, kind="Legal", pots=[]).status_code == 200
    s = desk.score(desk.load())
    assert [r["result"] for r in s["shots"]] == ["Miss", "Safety", "Miss"]
    assert s["stats"][1]["safeties"] == 1 and s["stats"][1]["misses"] == 0
    assert post("review", key=key, index=0, decision="Safety").status_code == 200
    assert post("review", key=key, index=0, decision="Safety").status_code == 400
    m = desk.load()
    s = desk.score(m)
    assert s["stats"][0]["safeties"] == s["stats"][0]["misses"] == 1
    assert (
        len(s["shots"]) == 3
        and s["shots"][0]["reviewed"]
        and not s["shots"][0]["review"]
    )
    assert m["edits"][-1]["action"] == "Safety"
    assert post("review", key=key, index=50, decision="Accept").status_code == 400


def test_visible_pocket_entries_and_near_miss(client):
    from arena_capture import StreamTracker

    def detection(name, x, y, radius=0.008):
        return dict(
            **{"class": name},
            conf=0.95,
            bbox=[x - radius, y - radius, x + radius, y + radius],
        )

    tracker = StreamTracker()
    pockets = [
        detection("pocket", x, y, 0.018) for x in (0.15, 0.5, 0.85) for y in (0.2, 0.8)
    ]
    tracker.update(
        pockets + [detection("3_ball", 0.45, 0.4), detection("4_ball", 0.5, 0.83)], 0
    )
    tracker._start_shot(0.1)
    # The 3 stays visible well after it enters. The 4 sits just outside the mouth.
    frames = pockets + [
        detection("3_ball", 0.503, 0.21),
        detection("4_ball", 0.5, 0.83),
    ]
    events = tracker.update(frames, 0.2)
    assert "3_ball" not in tracker.tracks and "4_ball" in tracker.tracks
    assert events[0]["type"] == "pocket_entry" and events[0]["pocket"] == "top_middle"
    for tick in range(3, 22):
        events.extend(tracker.update(frames, tick / 10))
    assert len([e for e in events if e["type"] == "pot"]) == 1
    assert [p["ball"] for p in tracker.shots[0]["potted"]] == [3]
    assert "3_ball" not in tracker.tracks
    tracker._start_shot(2.3)
    for tick in range(24, 40):
        tracker.update(frames, tick / 10)
    assert tracker.shots[-1]["potted"] == []
    tracker._start_shot(4)
    for tick in range(41, 60):
        tracker.update(
            frames + [detection("cue_ball", 0.15, 0.2), detection("9_ball", 0.85, 0.2)],
            tick / 10,
        )
    assert tracker.shots[-1]["scratch"]
    assert [p["ball"] for p in tracker.shots[-1]["potted"]] == [9]
    tracker.update(pockets + [detection("9_ball", 0.6, 0.45)], 6.1)
    assert "9_ball" in tracker.tracks


def test_pocket_entry_is_preserved_until_shot_end(client):
    client.post(
        "/desk/action",
        json=dict(
            op="start",
            confirmed=True,
            players=[dict(name="A"), dict(name="B")],
            break_start=False,
        ),
    )
    m = desk.load()
    desk.camera_event(m, dict(pending=True, capture_id="entry", time=10))
    desk.camera_event(
        m, dict(capture_id="entry", entry="3_ball", pocket="top_middle", time=10.25)
    )
    assert desk.score(desk.load())["shots"] == []
    call = client.get("/desk/state").json["queue"][0]
    assert call["pending"] and call["entries"] == {"3_ball": ["top_middle", 10.25]}
    desk.camera_event(
        m,
        dict(
            capture_id="entry",
            time=10,
            kind="Auto",
            source="Camera",
            pots=[3],
            first=1,
            pocket_entries={"3_ball": ["top_middle", 10.25]},
        ),
    )
    assert desk.score(desk.load())["shots"] == []
    client.post("/desk/action", json=dict(op="confirm", key=m["key"], id="entry"))
    s = desk.score(desk.load())
    assert len(s["shots"]) == 1 and s["shots"][0]["result"] == "Pot"
    assert "10.25s" in s["shots"][0]["pocket_details"]
    assert s["current"] == 0 and 3 not in s["remaining"]
