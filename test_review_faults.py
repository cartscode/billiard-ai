"""Faults an independent review reproduced. Each test is the case that went wrong."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import arena_capture
import matchdesk as desk
import simulation
from desk_config import DEFAULTS
from referee import score
from scripts.first_contact import first_contact
from simulation import SPREAD, Scene
from test_first_contact import SIZE, looks
from test_safe_scoring import Desk, client  # noqa: F401


def balls(d):
    return [s["balls"] for s in d.match["shots"]]


def watch(d, monkeypatch, scene):
    """Run the real capture loop on a simulated scene."""
    monkeypatch.setitem(simulation.SCENES, "X", scene)
    monkeypatch.setattr(desk, "SIMULATION", True)
    m = desk.load()
    cfg = dict(live=False, start=0, sources=["X"], chosen=["X"], simulation=simulation.Source("X"), key=d.key,
               settings=DEFAULTS | dict(people="off"), phase="playing", media_root=desk.STORE / "media")
    cfg.update(desk.table(m, desk.score(m)))
    desk.active_config = cfg
    desk.session.update(running=True)
    desk.capture(cfg, d.key)


SHOT = [(0, 3, 3.6, (.36, .32)), (0, 3.6, 4.2, (.4, .4)), (1, 3.6, 4.4, (.45, .6))]
NEXT = [(0, 8, 8.6, (.55, .4)), (0, 8.6, 9, (.5, .45)), (2, 8.6, 9.2, (.66, .4))]


@pytest.mark.parametrize("hidden", [
    [(8, 0, 0, None), (8, 3.3, 3.3, SPREAD[8]), (7, 4.6, 4.6, None)],
    [(8, 0, 0, None), (8, 3.3, 3.3, SPREAD[8]), (8, 4.0, 4.0, None)],
])
def test_a_ball_first_seen_during_the_shot_does_not_stop_the_camera(client, monkeypatch, hidden):  # noqa: F811
    d = Desk(client, break_start=False)
    watch(d, monkeypatch, Scene(SPREAD, SHOT + hidden + NEXT, 12))
    assert "error" not in desk.session["status"].lower()
    assert len(d.queue) == 2 and not any(q["pending"] for q in d.queue)


# ---- undo


def scored(client, *shots):  # noqa: F811
    d = Desk(client)
    for pots in shots:
        d.post("shot", kind="Legal", pots=pots)
    return d


def test_undo_after_an_edit_takes_back_the_edit_only(client):  # noqa: F811
    d = scored(client, [1], [2], [])
    d.post("edit", index=0, kind="Legal", pots=[3])
    d.post("undo")
    assert balls(d) == ["1", "2", ""]
    d.post("undo")  # the next undo reaches the last shot
    assert balls(d) == ["1", "2"]


def test_undo_after_a_remove_brings_the_shot_back(client):  # noqa: F811
    d = scored(client, [1], [2], [3])
    d.post("remove", index=0)
    d.post("undo")
    assert balls(d) == ["1", "2", "3"]


def test_undo_after_marking_a_miss_as_safety_takes_back_the_mark_only(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Auto", pots=[], first=1, rails=1)
    d.post("shot", kind="Legal", pots=[1])
    d.post("review", index=0, decision="Safety")
    assert d.match["shots"][0]["result"] == "Safety"
    d.post("undo")
    assert [s["result"] for s in d.match["shots"]] == ["Miss", "Pot"]


def test_undo_after_an_edit_that_ended_the_match_reopens_it(client):  # noqa: F811
    d = Desk(client, race_to=1)
    for pots in ([1], [2]):
        d.post("shot", kind="Legal", pots=pots)
    d.post("edit", index=1, kind="Legal", pots=[9])
    assert d.match["winner"] == 0
    d.post("undo")
    assert d.match["winner"] is None and balls(d) == ["1", "2"]


def test_the_undo_copy_of_a_shot_is_not_sent_to_the_page(client):  # noqa: F811
    d = scored(client, [1])
    d.post("edit", index=0, kind="Legal", pots=[3])
    assert "last_change" in desk.load() and "last_change" not in d.match


# ---- calls


def test_placing_the_cue_ball_for_the_break_is_no_shot(client):  # noqa: F811
    d = Desk(client)
    d.shot(paths={"cue_ball": [[1, .3, .5]]})
    assert d.queue == []
    d.shot(paths={"cue_ball": [[1, .3, .5]], "1_ball": [[1, .7, .5]]})
    assert len(d.queue) == 1


def test_a_call_in_which_nothing_moved_is_dropped(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(paths={})
    assert d.queue == []
    d.shot(paths={}, lost=[3])
    assert len(d.queue) == 1


def live_shot(d, monkeypatch, t, name, live=True, **facts):
    def run(cfg, stop, publish, record, scan):
        record(dict(pending=True, capture_id=name, time=t, source="Camera"))
        record(dict(capture_id=name, kind="Auto", source="Camera", time=t, duration=2.0, pots=[], first=1, rails=1,
                    scratch=False, estimated=True, paths={"1_ball": [[1, .5, .5]]}) | facts)
        raise ConnectionError("cable")

    monkeypatch.setattr(arena_capture, "run", run)
    desk.active_config = dict(live=live, sources=["0"], chosen=["0"], names={"0": "Overhead"}, settings=DEFAULTS,
                              key=d.key, phase="playing")
    desk.capture(desk.active_config, d.key)


@pytest.mark.parametrize("live, repeat", [(True, None), (False, 1)])
def test_only_a_recording_can_show_the_same_moment_twice(client, monkeypatch, live, repeat):  # noqa: F811
    d = Desk(client, break_start=False)
    live_shot(d, monkeypatch, 95.0, "a", live)
    d.post("confirm", id="a")
    live_shot(d, monkeypatch, 95.4, "b", live, pots=[1])
    assert d.queue[0]["repeat"] == repeat


def pushing(client):  # noqa: F811
    d = Desk(client)
    d.post("shot", kind="Legal", pots=[1])
    d.post("push")
    return d


def test_rejecting_a_false_call_keeps_the_declared_push_out(client):  # noqa: F811
    d = pushing(client)
    false = d.shot()
    d.post("reject", id=false)
    d.shot(first=5, estimated=True, rails=2)
    assert d.queue[0]["row"]["result"] == "Push-out" and not d.queue[0]["foul_guess"]


def test_the_push_out_moves_to_a_call_that_was_already_waiting(client):  # noqa: F811
    d = pushing(client)
    false = d.shot()
    d.shot(first=5, estimated=True, rails=2)
    d.post("reject", id=false)
    assert d.queue[0]["row"]["result"] == "Push-out" and not desk.load()["push_pending"]
    d.post("undo")
    assert [p["kind"] for p in desk.load()["proposals"]] == ["Push-out", "Auto"]


def test_undo_of_that_reject_takes_the_push_out_back(client):  # noqa: F811
    d = pushing(client)
    d.post("reject", id=d.shot())
    assert desk.load()["push_pending"]
    d.post("undo")
    assert not desk.load()["push_pending"] and d.queue[0]["row"]["result"] == "Push-out"


def test_a_call_that_ended_meanwhile_must_be_looked_at_again(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[1, 3], paths={"1_ball": [[1, .5, .5]]})
    d.post("shot", ok=False, resolve=name, open=True, kind="Legal", pots=[1])
    d.post("shot", resolve=name, open=False, kind="Legal", pots=[1])


# ---- first ball and rails

ROW = {"cue_ball": (.3, .28), "2_ball": (.5, .28), "5_ball": (.45, .4)}
HIT = [{"cue_ball": (.42, .28)}, {"cue_ball": (.485, .28)}, {"cue_ball": (.488, .28), "2_ball": (.54, .28)},
       {"cue_ball": (.49, .28), "2_ball": (.57, .28)}, {"cue_ball": (.49, .28), "2_ball": (.6, .28)}]


def test_one_false_box_does_not_name_the_first_ball():
    assert first_contact(*looks(ROW, *HIT), SIZE) == 2
    assert first_contact(*looks(ROW, HIT[0] | {"5_ball": (.55, .43)}, *HIT[1:]), SIZE) == 2


def test_a_ball_that_was_hidden_before_the_shot_leaves_the_first_ball_open():
    before = {n: p for n, p in ROW.items() if n != "2_ball"} | {"5_ball": (.6, .28)}
    trace = [{"cue_ball": (.42, .28)}, {"cue_ball": (.485, .28), "2_ball": (.5, .28)},
             {"cue_ball": (.488, .28), "2_ball": (.56, .28)}, {"cue_ball": (.488, .28), "2_ball": (.58, .28), "5_ball": (.65, .28)},
             {"cue_ball": (.488, .28), "2_ball": (.58, .28), "5_ball": (.7, .28)}]
    assert first_contact(*looks(before, *trace), SIZE) is None


def test_a_hidden_lowest_ball_gives_no_wrong_ball_guess(client, monkeypatch):  # noqa: F811
    d = Desk(client, break_start=False)
    for n in (2, 3, 4, 6, 7, 8):
        d.post("turn", player=0)
        d.post("shot", kind="Legal", pots=[n], player=0)
    watch(d, monkeypatch, Scene({5: (.55, .5), 9: (.7, .68)}, [(0, 3, 3.6, (.535, .5)), (5, 3.6, 4.2, (.7, .5))], 8))
    assert desk.load()["proposals"][0]["first"] is None and not d.queue[0]["foul_guess"]


@pytest.mark.parametrize("pots, breaking", [([], False), (None, True)])
def test_the_ledger_says_whether_the_next_shot_is_the_break(client, pots, breaking):  # noqa: F811
    d = Desk(client)
    if pots is not None:
        d.post("shot", kind="Legal", pots=pots)
    assert desk.table(desk.load(), desk.score(desk.load()))["breaking"] is breaking


@pytest.mark.parametrize("breaking", [True, False])
def test_the_rail_check_uses_the_ledgers_break(client, monkeypatch, breaking):  # noqa: F811
    asked = []
    monkeypatch.setattr(arena_capture, "rail_hits", lambda s, *a: asked.append(s["is_break"]))
    d = Desk(client, break_start=breaking)
    watch(d, monkeypatch, Scene(SPREAD, SHOT, 8))
    assert asked == [breaking]


# ---- statistics


def test_break_and_run_belongs_to_the_player_who_broke():
    m = dict(players=[dict(name=n, id=n) for n in ("Ann", "Bea")],
             events=[dict(kind="Legal", pots=[1]), {"turn": 1}] + [dict(kind="Legal", pots=[n]) for n in range(2, 10)])
    s = score(m)
    assert not s["racks"][0]["break_run"] and [x["break_runs"] for x in s["stats"]] == [0, 0]
    del m["events"][1]
    assert score(m)["racks"][0]["break_run"] and [x["break_runs"] for x in score(m)["stats"]] == [1, 0]


# ---- the page


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_touched_call_still_shows_what_the_camera_adds():
    here = Path(__file__).parent
    out = subprocess.run(["node", here / "qa/touched_call.js", here / "static/calls.js"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["added"] == [2, 3, 5]  # the operator's 2, and the camera's 3 and 5
    assert got["taken_off"] == [5]  # the operator said the 3 is not down
    assert got["shooter"] == 1
    assert got["question_open"] and got["sent_without_answer"] == 0
    assert got["answer_kept"] == [0]
