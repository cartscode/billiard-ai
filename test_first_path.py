"""The first complete path: simulated source, camera call, operator decision, public score."""

import sys
import threading

import pytest

import App
import arena_capture
import matchdesk as desk
import run_desk
import simulation
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)


class NoWait(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


@pytest.fixture
def simulated(client, monkeypatch):  # noqa: F811
    """A desk in simulation mode that plays its sources as fast as it can."""
    monkeypatch.setattr(desk, "SIMULATION", True)
    monkeypatch.setattr(desk, "stop", NoWait())
    return client


def play(d, scene, op="resume", **data):
    d.post(op, sources=[scene], start=0, **data)
    for t in threading.enumerate():
        if t.name == "capture":
            t.join(60)
            assert not t.is_alive()


# ---------------------------------------------------------------- the first path


def test_simulated_rack_reaches_the_public_score_only_through_the_operator(simulated):
    d = Desk(simulated)
    play(d, simulation.CLEAN)
    calls = d.queue
    assert [(q["row"]["shot"], q["row"]["balls"]) for q in calls] == [("Break", "1"), ("Auto", "9")]
    assert calls[1]["row"]["result"] == "Legal nine"
    assert simulated.get("/desk/public").json["match"]["score"] == [0, 0]
    d.post("confirm", id=calls[0]["id"])
    d.post("confirm", id=calls[1]["id"])
    shown = simulated.get("/desk/public").json["match"]
    assert shown["score"] == [1, 0] and shown["last"]["balls"] == "9"
    assert shown["simulation"] is True


def test_disputed_scene_proposes_no_false_pot(simulated):
    d = Desk(simulated, break_start=False)
    play(d, simulation.DISPUTED)
    calls = d.queue
    # wrong first ball, 1 stops on the lip, 1 drops with a scratch, 9 rattles out
    assert [q["row"]["balls"] for q in calls[:4]] == ["", "", "1", ""]
    assert calls[0]["foul_guess"] == "Wrong first ball"
    assert calls[2]["row"]["foul"] == "Scratch"
    assert simulated.get("/desk/public").json["match"]["score"] == [0, 0]


def test_feed_trouble_loses_no_decision_and_replay_is_flagged(simulated):
    d = Desk(simulated, break_start=False)
    play(d, simulation.TROUBLE)
    assert d.state["status"] == "Capture error · Simulated camera unplugged"
    first = d.queue[0]
    assert first["row"]["balls"] == "1"
    assert sum(q["row"] is not None and "1" in q["row"]["balls"] for q in d.queue) == 1
    assert d.state["seen_again"].keys() == {"1"}  # the replay shows the potted 1 again
    d.post("confirm", id=first["id"])
    for q in d.queue:
        d.post("reject", id=q["id"])
    d.post("shot", kind="Legal", pots=[2])  # manual scoring while the feed is down
    play(d, simulation.TROUBLE)  # reconnect: the same source starts again
    assert [r["balls"] for r in d.match["shots"]] == ["1", "2"]
    assert d.queue[0]["repeat"] == 1  # the same moment was already decided as shot 1


def test_doubtful_scene_asks_instead_of_guessing(simulated):
    d = Desk(simulated, break_start=False)
    play(d, simulation.DOUBTFUL)
    edge, yellow = d.queue
    assert edge["row"]["balls"] == "" and [a["balls"] for a in edge["asks"]] == [[6]]
    assert [a["balls"] for a in yellow["asks"]] == [[1, 9]]
    assert d.state["metrics"]["yellow_doubt"] == "dim"
    d.post("confirm", ok=False, id=edge["id"])
    d.post("shot", resolve=edge["id"], kind="Legal", pots=[])
    d.post("shot", resolve=yellow["id"], kind="Legal", pots=[9])
    assert [r["balls"] for r in d.match["shots"]] == ["", "9"]


def test_slow_scene_makes_no_camera_calls(simulated):
    d = Desk(simulated, break_start=False)
    play(d, simulation.SLOW)
    assert d.queue == [] and d.state["metrics"]["slow"] is True


# ---------------------------------------------------------------- isolation of simulated data


def test_simulated_sources_exist_only_in_simulation_mode(client, monkeypatch):  # noqa: F811
    assert simulation.CLEAN not in client.get("/api/videos").json
    d = Desk(client)
    d.post("resume", ok=False, sources=[simulation.CLEAN])
    assert d.match["simulation"] is False
    monkeypatch.setattr(desk, "SIMULATION", True)
    assert client.get("/api/videos").json == list(simulation.SCENES)
    d.post("resume", ok=False, sources=["0"], live=True)  # no real camera in simulation mode


def test_simulation_uses_its_own_store():
    real, fake = run_desk.store_for(False, None), run_desk.store_for(True, None)
    assert real != fake and fake.name == "simulation"


def test_only_one_desk_can_own_a_store(tmp_path):
    first = run_desk.claim(tmp_path)
    with pytest.raises(SystemExit, match="Another desk"):
        run_desk.claim(tmp_path)
    first.close()
    run_desk.claim(tmp_path).close()


# ---------------------------------------------------------------- operator actions


def test_action_from_an_outdated_screen_is_refused(client):  # noqa: F811
    d = Desk(client, break_start=False)
    old = d.match["revision"]
    d.post("shot", kind="Legal", pots=[1], revision=old)
    d.post("shot", ok=False, kind="Legal", pots=[2], revision=old)  # a double click
    d.post("shot", kind="Legal", pots=[2], revision=d.match["revision"])
    seen = d.match["revision"]
    d.post("undo", revision=seen)
    d.post("undo", ok=False, revision=seen)
    assert [r["balls"] for r in d.match["shots"]] == ["1"]
    r = client.post("/desk/action", json=dict(op="undo", key=d.key, revision=seen))
    assert r.status_code == 409 and "another screen" in r.json["error"]


def test_every_ledger_change_moves_the_revision_forward(client):  # noqa: F811
    d = Desk(client, break_start=False)
    seen = [d.match["revision"]]

    def step(op, **data):
        d.post(op, **data)
        seen.append(d.match["revision"])

    step("shot", kind="Legal", pots=[1])
    step("turn", player=1)
    name = d.shot(pots=[2], first=2)
    assert d.match["revision"] == seen[-1]  # the camera alone never moves it
    step("confirm", id=name)
    step("edit", index=0, kind="Legal", pots=[3])
    step("remove", index=0)
    step("undo")
    step("reject", id=d.shot())
    assert seen == sorted(set(seen))


def test_each_decision_keeps_its_evidence_and_status(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[1])
    d.post("confirm", id=d.shot(t=5, pots=[2], first=2, model="9ball-full60.pt 60badfd3", origin="a.mp4"))
    d.post("shot", resolve=d.shot(t=9, pots=[3], first=3), kind="Legal", pots=[4])
    d.post("edit", index=0, kind="Legal", pots=[5])
    rows = d.match["shots"]
    assert [r["status"] for r in rows] == ["edited", "confirmed", "corrected"]
    assert len({r["event_id"] for r in rows}) == 3 and rows[1]["event_id"] == "shot1"
    e = desk.load()["events"][1]
    assert e["model"] == "9ball-full60.pt 60badfd3" and e["origin"] == "a.mp4"
    assert e["decision"]["action"] == "confirmed" and e["decision"]["revision"] == rows[1]["revision"]


def test_same_moment_of_the_same_recording_is_flagged(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("confirm", id=d.shot(t=5, pots=[1], first=1, origin="a.mp4"))
    d.shot(t=5.4, pots=[], first=2, origin="a.mp4")
    d.shot(t=5.4, pots=[], first=2, origin="b.mp4")
    d.shot(t=30, pots=[], first=2, origin="a.mp4")
    assert [q["repeat"] for q in d.queue] == [1, None, None]


# ---------------------------------------------------------------- what leaves the desk


def test_public_score_carries_no_waiting_calls_or_private_data(client):  # noqa: F811
    d = Desk(client)
    d.shot(pots=[9], first=1)
    body = client.get("/desk/public").json
    assert set(body) == {"match", "running", "seconds", "clean"}
    assert set(body["match"]) == {
        "score", "rack", "phase", "winner", "current", "remaining", "hand", "stats", "last",
        "players", "venue", "look", "simulation", "revision", "race_to",
    }
    assert set(body["match"]["players"][0]) == {
        "name", "nickname", "team", "nationality", "photo", "kit", "identifier",
    }
    assert body["match"]["last"] is None


def test_public_score_of_an_empty_desk(client):  # noqa: F811
    assert client.get("/desk/public").json["match"] is None


@pytest.mark.parametrize("headers", [{"Host": "evil.example"}, {"Origin": "http://evil.example"}])
def test_requests_from_other_sites_are_refused(client, headers):  # noqa: F811
    d = Desk(client)
    r = client.post("/desk/action", json=dict(op="shot", key=d.key, kind="Legal", pots=[9]), headers=headers)
    assert r.status_code == 403 and d.match["score"] == [0, 0]


def test_missing_detector_is_explained_and_leaves_manual_scoring(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(arena_capture, "Detector", None)
    monkeypatch.setitem(sys.modules, "ultralytics", None)  # importing it now fails
    d = Desk(client, break_start=False)
    config = dict(live=True, start=0, sources=["0"], key=d.key, settings=desk.DEFAULTS)
    desk.capture(config, d.key)
    assert "Use manual scoring" in d.state["status"]
    d.post("shot", kind="Legal", pots=[1])
    assert len(d.match["shots"]) == 1


def test_simulation_never_loads_the_networks(simulated, monkeypatch):
    monkeypatch.setattr(arena_capture, "Detector", None)
    monkeypatch.setitem(sys.modules, "ultralytics", None)
    d = Desk(simulated)
    play(d, simulation.CLEAN)
    assert d.state["status"] == "Recording ended" and len(d.queue) == 2


def test_local_recording_is_off_until_chosen():
    assert desk.DEFAULTS["replay"] == "off"


# ---------------------------------------------------------------- undo gives the call back


def test_undo_of_a_confirmed_call_puts_it_back_in_front(simulated):
    d = Desk(simulated)
    play(d, simulation.CLEAN)
    before = d.queue
    d.post("confirm", id=before[0]["id"])
    d.post("undo")
    assert [q["id"] for q in d.queue] == [q["id"] for q in before]
    assert d.queue[0]["row"] == before[0]["row"]
    d.post("confirm", id=before[0]["id"])  # and it can be decided again
    assert len(d.queue) == 1


def test_undo_of_a_corrected_call_restores_what_the_camera_said(simulated):
    d = Desk(simulated)
    play(d, simulation.CLEAN)
    first = d.queue[0]
    d.post("shot", resolve=first["id"], player=0, pots=[2], kind="Legal")
    assert d.state["match"]["shots"][0]["balls"] == "2"
    d.post("undo")
    assert d.queue[0]["id"] == first["id"] and d.queue[0]["row"]["balls"] == "1"


def test_undo_of_a_manual_shot_adds_nothing_to_the_queue(simulated):
    d = Desk(simulated)
    d.post("shot", player=0, pots=[1], kind="Legal")
    d.post("undo")
    assert d.queue == []


def test_undo_right_after_a_reject_returns_that_call_and_leaves_the_score_alone(simulated):
    d = Desk(simulated)
    play(d, simulation.CLEAN)
    calls = d.queue
    d.post("confirm", id=calls[0]["id"])
    d.post("reject", id=calls[1]["id"])
    d.post("undo")
    assert [q["id"] for q in d.queue] == [calls[1]["id"]]
    assert len(d.state["match"]["shots"]) == 1  # the confirmed shot was not touched
    assert "last_rejected" not in d.state["match"]
    d.post("undo")  # the next undo reaches the confirmed shot
    assert [q["id"] for q in d.queue] == [c["id"] for c in calls]


@pytest.mark.parametrize("kind,flagged", [("Safety", False), ("Legal", False), ("Scratch", False), ("Auto", True)])
def test_only_a_manual_shot_without_a_stated_result_needs_review(simulated, kind, flagged):
    d = Desk(simulated, break_start=False)
    d.post("shot", player=0, pots=[], kind=kind)
    assert bool(d.state["match"]["shots"][0]["review"]) is flagged
    assert (simulated.get("/desk/public").json["match"]["last"] is None) is flagged


def test_broadcast_page_opens_without_its_layout_buttons(simulated):
    page = simulated.get("/desk/broadcast?mode=rotate").text
    assert '<nav aria-label="Broadcast controls">' in page
    assert "controls()" not in page.split("function setMode")[1].split("\n")[0]


def test_export_without_the_excel_package_says_what_to_install(simulated, monkeypatch):
    d = Desk(simulated)
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    r = simulated.get(f"/desk/excel/{d.key}")
    assert r.status_code == 503 and "openpyxl" in r.text
