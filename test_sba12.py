"""SBA 1.2 rules for singles. They are a choice per match and start off.

The rules are Carter's from branch sba/v1.2. A camera call still waits for the operator, as in every match.
"""

import pytest

import matchdesk as desk
import run_desk
from referee import score
from sba_policy import PROFILE
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)


@pytest.fixture
def sba(client):  # noqa: F811
    return lambda **start: Desk(client, **dict(dict(profile=PROFILE, break_start=False), **start))


def last(d):
    return d.match["shots"][-1]


# ---------------------------------------------------------------- a choice that starts off


def test_the_rules_are_off_unless_the_operator_chooses_them(client):  # noqa: F811
    d = Desk(client, break_start=False)
    assert not d.match.get("profile")
    for turn in (0, 1, 0, 1, 0):
        d.post("shot", kind="Other foul" if turn == 0 else "Safety", pots=[], player=turn)
    assert d.match["score"] == [0, 1] and d.match["racks"][0]["result"] == "Three fouls"
    for only_sba in ("Miss", "No attempt"):
        d.post("shot", ok=False, kind=only_sba, pots=[])


def test_the_rules_are_for_singles_and_must_be_known(client):  # noqa: F811
    four = [dict(name=n) for n in "ABCD"]
    for start in (dict(players=four, profile=PROFILE), dict(players=four[:2], profile="SBA-9")):
        r = client.post("/desk/action", json=dict(op="start", confirmed=True, **start))
        assert r.status_code == 400 and "SBA" in r.json["error"]
    assert desk.load() is None


# ---------------------------------------------------------------- the rules themselves


def test_three_fouls_do_not_lose_the_rack(sba):
    d = sba()
    for turn in (0, 1, 0, 1, 0):
        d.post("shot", kind="Other foul" if turn == 0 else "Safety", pots=[], player=turn)
    assert d.match["score"] == [0, 0] and not d.match["racks"]


def test_there_is_no_push_out_after_the_break(sba):
    d = sba(break_start=True)
    d.post("shot", kind="Legal", pots=[1])
    assert d.match["push"] is False
    d.post("shot", ok=False, kind="Push-out", pots=[])


def test_only_a_declared_miss_lowers_the_pot_percentage(sba):
    d = sba()
    d.post("shot", kind="Legal", pots=[1])
    d.post("shot", kind="Safety", pots=[])
    d.post("shot", kind="No attempt", pots=[])
    first = d.match["stats"][0]
    assert (first["pots"], first["misses"], first["pot_pct"]) == (1, 0, 100)
    d.post("shot", kind="Miss", pots=[], player=0)
    first = d.match["stats"][0]
    assert (first["misses"], first["pot_pct"]) == (1, 50)


@pytest.mark.parametrize("breaking,kind,pots,result", [
    (True, "Legal", [9], "Golden break"),
    (False, "Legal", [9], "Legal nine"),
    (False, "Legal", [1], "Pot"),
    (False, "Miss", [], "Miss"),
    (False, "Safety", [], "Safety"),
    (False, "No attempt", [], "Legal no pocket"),
    (False, "Scratch", [], "Scratch"),
])
def test_results(sba, breaking, kind, pots, result):
    d = sba(break_start=breaking)
    d.post("shot", kind=kind, pots=pots)
    assert last(d)["result"] == result
    assert d.match["score"] == ([1, 0] if 9 in pots else [0, 0])
    assert d.client.get("/desk/excel/" + d.key).status_code == 200


@pytest.mark.parametrize("kind,pots", [("Legal", []), ("Miss", [1]), ("Safety", [1]), ("No attempt", [1]), ("Auto", [])])
def test_a_result_that_does_not_fit_the_balls_is_refused(sba, kind, pots):
    d = sba()
    d.post("shot", ok=False, kind=kind, pots=pots)
    assert not d.match["shots"]


def test_a_break_is_never_a_safety(sba):
    sba(break_start=True).post("shot", ok=False, kind="Safety", pots=[])


def test_the_nine_on_a_foul_needs_a_clear_yes_before_it_goes_back(sba):
    d = sba()
    for kind in ("Scratch", "Other foul"):
        assert "9" in d.post("shot", ok=False, kind=kind, pots=[9])["error"]
    d.post("shot", kind="Scratch", pots=[9], respot=True)
    assert last(d)["respot"] and 9 in d.match["remaining"] and d.match["hand"] and d.match["score"] == [0, 0]


def test_an_edit_follows_the_same_rules(sba):
    d = sba()
    d.post("shot", kind="Miss", pots=[])
    d.post("edit", ok=False, index=0, kind="Legal", pots=[])
    d.post("edit", ok=False, index=0, kind="Scratch", pots=[9])
    d.post("edit", index=0, kind="Legal", pots=[1])
    assert last(d)["result"] == "Pot"


def test_the_log_shows_what_happened_in_order(sba):
    d = sba(break_start=True)
    d.post("shot", kind="Scratch", pots=[2])
    assert last(d)["events"] == "BREAK_SHOT · BALL_2_POCKETED · CUE_BALL_SCRATCH · FOUL_CONFIRMED · BALL_IN_HAND_AWARDED"


# ---------------------------------------------------------------- camera calls still wait


def test_a_camera_pot_waits_even_when_everything_was_verified(sba):
    d = sba()
    d.shot(pots=[1], first=1, kit="lime", contact_verified=True, verified_entries=True, cue_safe=True)
    assert not d.match["shots"] and d.match["remaining"] == list(range(1, 10))
    d.post("confirm", id=d.queue[0]["id"])
    assert last(d)["result"] == "Pot" and 1 not in d.match["remaining"]


def test_the_camera_never_guesses_a_foul_but_says_what_it_saw(sba):
    d = sba()
    d.shot(pots=[3], first=3, estimated=True)
    q = d.queue[0]
    assert q["foul_guess"] == "" and q["row"]["foul"] == "" and "possible wrong first ball" in q["row"]["review"]
    d.post("confirm", id=q["id"])
    assert last(d)["result"] == "Pot" and last(d)["foul"] == ""


@pytest.mark.parametrize("breaking", [True, False])
def test_a_call_without_a_pot_asks_for_the_result(sba, breaking):
    d = sba(break_start=breaking)
    d.shot(first=1, rails=2)
    q = d.queue[0]
    assert q["needs_result"] and q["foul_guess"] == ""
    assert "miss" in d.post("confirm", ok=False, id=q["id"])["error"].lower()
    d.post("shot", resolve=q["id"], kind="Miss", pots=[])
    assert last(d)["result"] == "Miss" and d.match["stats"][0]["misses"] == 1


def test_a_call_with_the_nine_and_a_scratch_needs_a_clear_yes(sba):
    d = sba()
    d.shot(pots=[9], scratch=True)
    q = d.queue[0]
    assert q["nine_back"]
    d.post("confirm", ok=False, id=q["id"])
    d.post("confirm", id=q["id"], respot=True)
    assert last(d)["result"] == "Scratch" and 9 in d.match["remaining"]


def test_an_ordinary_match_asks_for_neither(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[9], scratch=True)
    assert not d.queue[0]["needs_result"] and not d.queue[0]["nine_back"]
    d.post("confirm", id=d.queue[0]["id"])
    assert last(d)["result"] == "Scratch"


def test_undo_gives_the_call_back(sba):
    d = sba()
    d.shot(pots=[1])
    d.shot(t=9.0, pots=[2])
    d.post("confirm", id=d.queue[0]["id"])
    d.post("undo")
    assert [q["row"]["balls"] for q in d.queue] == ["1", "2"] and not d.match["shots"]


def test_the_triangle_lift_counts_once(client):  # noqa: F811
    d = Desk(client)
    m = desk.load()
    m["phase"] = "waiting"
    desk.persist(m)
    for event in ("preparing", "lifted", "lifted"):
        desk.on_rack(d.key, event, 10, [])
    assert d.match["rack_times"] == [10]


# ---------------------------------------------------------------- matches saved by the sba/v1.2 desk


def old_match():
    """As that desk stored it: calls inside the ledger, and the decision as a word."""
    seen = dict(kind="Auto", source="Jersey lime", camera=True, player=0, scratch=False, time=1.0)
    return dict(
        profile=PROFILE, lowest_first=True, players=[dict(name="Ann", id="1"), dict(name="Bea", id="2")],
        break_start=False, edits=[],
        events=[
            dict(seen, capture_id="a", pots=[1], first=1, cue_safe=True, contact_verified=True, verified_entries=True),
            dict(seen, capture_id="b", pots=[2], reviewed=True, kind="Legal", decision="Legal"),
            dict(seen, capture_id="c", pots=[3], cue_safe=False, lost=["cue_ball"]),
            dict(seen, capture_id="d", pots=[4], queued=True),
        ],
    )


def test_a_held_call_of_the_other_desk_is_not_scored_here():
    s = score(old_match())
    assert [r["result"] for r in s["shots"]] == ["Pot", "Pot", "Pending review", "Queued"]
    assert s["remaining"] == [3, 4, 5, 6, 7, 8, 9]


def test_a_match_of_the_other_desk_opens_and_its_held_calls_can_be_settled(client):  # noqa: F811
    d = Desk(client, break_start=False)
    m = dict(desk.load(), **{k: v for k, v in old_match().items() if k != "players"})
    desk.persist(m)
    assert [r["status"] for r in d.match["shots"]][:2] == ["recorded", "confirmed"]
    assert d.match["conflicts"] == []  # a held call has not taken its ball yet
    d.post("shot", ok=False, kind="Legal", pots=[5])
    d.post("edit", ok=False, index=3, kind="Legal", pots=[4])  # the earlier one comes first
    d.post("edit", index=2, kind="Legal", pots=[3])
    d.post("edit", index=3, kind="Legal", pots=[4])
    assert d.match["remaining"] == [5, 6, 7, 8, 9] and not any(r["review"] for r in d.match["shots"])
    assert d.client.get("/desk/excel/" + d.key).status_code == 200


def test_the_preview_switch_of_that_desk_still_keeps_its_matches_apart(monkeypatch):
    real, preview = desk.store({}), desk.store({"SBA_PREVIEW": "1"})
    assert (real.name, preview.name) == ("matches", "sba12-preview") and real.parent == preview.parent
    monkeypatch.setenv("SBA_PREVIEW", "1")
    assert run_desk.store_for(False, None) == preview and run_desk.store_for(True, None).name == "simulation"
    monkeypatch.delenv("SBA_PREVIEW")
    assert run_desk.store_for(False, None) == real
