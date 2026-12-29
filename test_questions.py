"""When the camera cannot tell, the desk asks. It never fills in the answer itself."""

import pytest

import matchdesk as desk
from scripts.pot_watch import LOOKS, PotWatch
from test_pot_rule import POCKETS, box, on_lip, tracker
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)


def answers(call):
    return [[(o["label"], o["pots"]) for o in ask["options"]] for ask in call["asks"]]


# ---------------------------------------------------------------- a ball on the edge of a pocket


def test_ball_on_the_edge_must_be_answered_before_the_call_counts(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[], first=1, edge=[6])
    assert answers(d.queue[0]) == [[("6 is down", [6]), ("6 is still on the table", [])]]
    assert "answer" in d.post("confirm", ok=False, id=name)["error"].lower()
    d.post("shot", resolve=name, kind="Legal", pots=[6])
    assert d.match["shots"][0]["balls"] == "6" and d.queue == []


def test_edge_question_is_dropped_when_the_ball_is_already_gone(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[6])
    d.shot(pots=[], first=1, edge=[6])
    assert d.queue[0]["asks"] == []


def test_cue_ball_on_the_edge_asks_about_a_scratch(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[], first=1, edge=[0])
    ask = d.queue[0]["asks"][0]
    assert [(o["label"], o["scratch"]) for o in ask["options"]] == [
        ("Scratch", True), ("Cue ball is still on the table", False),
    ]
    d.post("confirm", ok=False, id=name)


def looks(settled, depth):
    t, watch, found = tracker(), PotWatch(), []
    pockets = [box("pocket", x, y, 0.035, 0.062) for x, y in POCKETS]
    t.update(pockets, 0)
    for i in range(LOOKS * 2):
        found += watch.update(pockets + [box("6_ball", *on_lip(depth))], {6: None}, t, i / 10, settled)
    return found


def test_no_alarm_for_an_edge_ball_the_operator_said_is_down():
    assert looks((), 0.8) == [6]
    assert looks((6,), 0.8) == []
    assert looks((6,), 3.0) == [6]  # clearly on the cloth is still an alarm


def test_the_operators_answer_reaches_the_watch_until_the_rack_ends(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[], first=1, edge=[6])
    d.post("shot", resolve=name, kind="Legal", pots=[6])
    assert desk.table(desk.load(), desk.score(desk.load()))["settled"] == (6,)
    d.post("shot", kind="Legal", pots=[9])
    assert desk.table(desk.load(), desk.score(desk.load()))["settled"] == ()
