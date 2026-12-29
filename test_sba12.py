import pytest

import matchdesk as desk
from sba_policy import PROFILE
from test_studio import client as client


def setup_match(client, breaking=True):
    response = client.post(
        "/desk/action",
        json=dict(
            op="start",
            confirmed=True,
            profile=PROFILE,
            break_start=breaking,
            players=[dict(name="Lime"), dict(name="Black")],
        ),
    )
    assert response.status_code == 200, response.data
    return desk.load()


def state(client):
    return client.get("/desk/state").json["match"]


def camera(cid="one", pots=None, scratch=False):
    m = desk.load()
    e = dict(capture_id=cid, time=1.2, source="Camera")
    desk.camera_event(m, dict(e, pending=True))
    desk.camera_event(m, dict(e, kind="Auto", pots=pots or [], scratch=scratch))


def review(client, decision, pots, idx=0, cid="one"):
    return client.post(
        "/desk/action",
        json=dict(
            op="review",
            key=desk.load()["key"],
            index=idx,
            player=0,
            capture_id=cid,
            decision=decision,
            pots=pots,
        ),
    )


@pytest.mark.parametrize(
    "breaking,pots,call,expected",
    [
        (True, [9], "Legal", "Golden break"),
        (False, [], "Scratch", "Scratch"),
        (False, [1], "Legal", "Pot"),
        (False, [], "Other foul", "Other foul"),
        (False, [], "Safety", "Safety"),
        (False, [9], "Legal", "Legal nine"),
        (False, [], "Miss", "Miss"),
    ],
)
def test_shot(client, breaking, pots, call, expected):
    m = setup_match(client, breaking)
    camera(pots=pots, scratch=call == "Scratch")
    s = state(client)
    assert s["shots"][0]["actionable"] and s["score"] == [0, 0]
    assert review(client, call, pots).status_code == 200
    s = state(client)
    row = s["shots"][0]
    assert row["result"] == expected
    assert s["stats"][0]["misses"] == int(call == "Miss")
    assert s["hand"] == (call in ("Scratch", "Other foul"))
    if s["hand"]:
        assert "BALL_IN_HAND_AWARDED" in row["events"] and s["current"] == 1
    if 9 in pots:
        assert s["score"] == [1, 0] and s["phase"] == "break"
    assert client.get("/desk/excel/" + m["key"]).status_code == 200


def test_lift(client):
    m = setup_match(client)
    m["phase"] = "waiting"
    desk.persist(m)
    for event in ("preparing", "lifted", "lifted"):
        desk.on_rack(m["key"], event, 10, [])
    assert state(client)["rack_times"] == [10]
    camera(pots=[1])
    assert state(client)["shots"][0]["shot"] == "Break"


def test_nine_scratch(client):
    setup_match(client)
    camera(pots=[9], scratch=True)
    assert review(client, "Scratch", [9]).status_code == 400
    assert state(client)["score"] == [0, 0]
    assert review(client, "Scratch and respot 9", [9]).status_code == 200
    s = state(client)
    assert s["score"] == [0, 0] and s["hand"] and 9 in s["remaining"]


def test_queue(client):
    setup_match(client, False)
    camera()
    camera("two", [3])
    assert review(client, "Legal", [3], 1, "two").status_code == 400
    assert review(client, "Safety", []).status_code == 200
    assert review(client, "Legal", [3], 1, "two").status_code == 200
    s = state(client)
    assert (
        len(s["edits"]) == 2
        and s["stats"][0]["pot_pct"] == 100
        and 3 not in s["remaining"]
    )


def test_impact(client):
    from sba_policy import direct_contact

    m = setup_match(client, False)
    m["players"][0]["kit"] = "lime"
    m["players"][1]["kit"] = "black"
    before = {"cue_ball": [0.4, 0.4], "1_ball": [0.5, 0.4]}
    trace = [
        (0.02, dict(before, cue_ball=[0.484, 0.4])),
        (0.05, {"cue_ball": [0.484, 0.4], "1_ball": [0.52, 0.4]}),
    ]
    shot = dict(start=0, before=before, first_moved=1)
    assert direct_contact(shot, trace, [1])
    assert not direct_contact(shot, trace, [1, 2])
    desk.append(
        m,
        dict(
            kind="Auto",
            time=1,
            source="Camera",
            kit="lime",
            first=1,
            pots=[1],
            cue_safe=True,
            verified_entries=True,
            contact_verified=True,
        ),
    )
    assert state(client)["shots"][0]["result"] == "Pot"


def test_upload(client, tmp_path, monkeypatch):
    import cv2
    import numpy as np

    monkeypatch.setattr(desk, "ROOT", tmp_path)
    path = tmp_path / "example.mp4"
    video = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 90))
    video.write(np.zeros((90, 160, 3), np.uint8))
    video.release()
    result = client.post(
        "/desk/recording?name=sample.mp4",
        data=path.read_bytes(),
        headers={"X-Desk": "recording"},
    )
    assert result.status_code == 200
    assert (tmp_path / "videos" / result.json["name"]).read_bytes() == path.read_bytes()
    assert (
        client.post(
            "/desk/recording?name=sample.mp4",
            data=b"bad",
            headers={"X-Desk": "recording"},
        ).status_code
        == 400
    )


def test_three_fouls_held(client):
    m = setup_match(client, False)
    for i in range(3):
        desk.append(m, dict(kind="Other foul", player=0, reviewed=True))
    assert state(client)["score"] == [0, 0]
