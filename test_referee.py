from io import BytesIO

import pytest
from openpyxl import load_workbook

import App
import matchdesk
from referee import score


def replay(*events, n=2, breaking=True):
    return score(
        dict(
            players=[dict(name=str(i), id=str(i)) for i in range(n)],
            events=events,
            break_start=breaking,
        )
    )


def test_race():
    s = replay(*[dict(first=1, pots=[9])] * 14)
    assert s["winner"] == 0 and s["score"] == [13, 0] and len(s["racks"]) == 13
    assert s["stats"][0]["golden_breaks"] == 13


def test_scotch():
    s = replay(
        dict(first=1, pots=[1]),
        dict(first=2, pots=[2]),
        dict(first=3, rails=1),
        dict(first=3, rails=1),
        n=4,
    )
    assert [r["id"] for r in s["shots"]] == ["0", "2", "0", "1"]
    assert s["current"] == 2


def test_respot():
    for shot in [dict(scratch=True, pots=[9]), dict(first=2, pots=[9])]:
        s = replay(shot)
        assert (
            s["score"] == [0, 0]
            and s["hand"]
            and 9 in s["remaining"]
            and s["current"] == 1
        )


def test_fouls():
    s = replay(
        dict(first=1, rails=3),
        dict(first=1, rails=1),
        dict(first=1, rails=0),
        dict(first=1, rails=1),
        dict(scratch=True),
    )
    assert s["shots"][0]["foul"] == "Illegal break"
    assert s["shots"][2]["foul"] == "No rail"
    assert (
        s["score"] == [0, 1]
        and s["current"] == 1
        and s["breaking"]
        and s["streak"] == [0, 0]
    )


def test_push():
    start = dict(first=1, rails=4)
    push = dict(kind="Push-out", pots=[9])
    with pytest.raises(ValueError):
        replay(push)
    s = replay(start, push)
    assert s["choice"] and s["current"] == 0 and not s["hand"] and 9 in s["remaining"]
    assert replay(start, push, {"pass": True})["current"] == 1


def test_combo():
    s = replay(dict(first=1, pots=[1]), dict(first=2, pots=[9]))
    assert s["stats"][0]["combos"] == 1 and s["stats"][0]["break_runs"] == 1


def test_uncertain():
    s = replay(dict(first=None, rails=None))
    assert s["shots"][0]["review"] and not s["hand"]


def test_export_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(matchdesk, "STORE", tmp_path)
    monkeypatch.setattr(matchdesk, "session", dict(running=False, crops={}))
    c = App.app.test_client()

    def post(op, **kw):
        res = c.post("/desk/action", json=dict(op=op, **kw))
        assert res.status_code == 200, res.data
        return c.get("/desk/state").json["match"]

    m = post(
        "start",
        confirmed=True,
        players=[dict(name="=A1", kit="lime"), dict(name="B", kit="yellow")],
    )
    key = m["key"]
    post("shot", key=key, kind="Scratch", pots=[9])
    post("shot", key=key, kind="Legal", pots=[9])
    m = post("undo", key=key)
    assert m["hand"] and m["score"] == [0, 0]
    book = load_workbook(BytesIO(c.get("/desk/excel/" + key).data))
    assert len(book.sheetnames) == 6 and book["Fouls"]["E2"].value == "Scratch"
    assert book["Player Statistics"]["A2"].data_type == "s"
    assert book["Decisions"]["G3"].value == "Undo"
    new = post("start", confirmed=True, players=m["players"])
    assert new["players"] == m["players"] and new["key"] != key
    assert c.get("/desk/state?id=" + key).json["match"]["hand"]


def test_camera_assignment_and_manual_override(tmp_path, monkeypatch):
    monkeypatch.setattr(matchdesk, "STORE", tmp_path)
    m = dict(
        key="a" * 32,
        events=[],
        auto_break=True,
        players=[
            dict(id="1", name="A", kit="lime"),
            dict(id="2", name="B", kit="yellow"),
        ],
    )
    matchdesk.append(
        m, dict(source="Camera", kind="Auto", kit="yellow", first=1, pots=[1])
    )
    assert score(m)["current"] == 1
    m["events"].append({"turn": 0})
    matchdesk.append(
        m, dict(source="Camera", kind="Auto", kit="yellow", first=2, pots=[2])
    )
    assert score(m)["shots"][-1]["player"] == "A"


def test_rail_evidence():
    from arena_capture import rail_hits

    pockets = [(x, y * 9 / 16) for x in (0.1, 0.5, 0.9) for y in (0.1, 0.9)]
    frames = [
        (n / 10, {"cue_ball": [0.3, 0.4], "1_ball": [0.5 + n / 100, 0.5]})
        for n in range(6)
    ]
    shot = dict(
        paths={"1_ball": [[0.1, 0.51, 0.5], [0.2, 0.52, 0.5]]},
        before=frames[0][1],
        first_moved=1,
        is_break=False,
    )
    assert rail_hits(shot, pockets, frames) == 0
    assert rail_hits(shot, pockets, frames[::2]) is None
    shot["paths"]["1_ball"] = [[0.1, 0.75, 0.5], [0.2, 0.88, 0.5], [0.3, 0.80, 0.5]]
    assert rail_hits(shot, pockets, frames) == 1


def test_live_frame_ingest(monkeypatch):
    import cv2
    import numpy as np

    from arena_capture import shirt

    feed = matchdesk.BrowserFeed()
    monkeypatch.setattr(
        matchdesk, "session", dict(running=True, crops={}, receiver=feed, token="test")
    )
    c = App.app.test_client()
    frame = np.full((80, 50, 3), (180, 110, 40), dtype=np.uint8)
    data = cv2.imencode(".jpg", frame)[1].tobytes()
    assert (
        c.post("/desk/vdo/frame", data=data, content_type="image/jpeg").status_code
        == 403
    )
    r = c.post(
        "/desk/vdo/frame",
        data=data,
        content_type="image/jpeg",
        headers={"Origin": "http://localhost", "X-Session": "test"},
    )
    assert r.status_code == 204
    assert shirt(feed.last[2], (0, 0, 50, 80)) == "blue"


def test_view_gate_resets_after_cut_or_stall():
    from scripts.view_check import ViewGate

    gate = ViewGate()
    assert [gate.step("top", i / 10)[1] for i in range(4)] == [False, False, True, True]
    assert gate.step("side", 0.4) == (True, False)
    assert gate.step("unknown", 0.5) == (True, False)
    assert gate.step("top", 0.6) == (True, False)
    assert gate.step("top", 1.3) == (True, False)


def test_fixed_views():
    import numpy as np

    from scripts.view_check import view

    im = np.zeros((90, 160, 3), np.uint8)
    assert view(im) == "unknown"
    im[25:72, 55:103] = 160
    assert view(im) == "side"
    im[20:70, 25:135] = 120
    assert view(im) == "top"
