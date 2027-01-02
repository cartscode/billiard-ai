"""The 1 and the 9 are both yellow. In light the 1-or-9 check never learned, the desk asks."""

import numpy as np
import pytest

import matchdesk as desk
from scripts.yellow_doubt import Doubt, light, name_yellows, resolve_by_ledger
from test_capture_loop import ball, loop, rolling  # noqa: F401  (loop is a fixture)
from test_questions import answers
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)

CLOTH = np.array([123, 120, 103])  # blue, green, red of the cloth on the training stills


def table(scale=1.0, cloth=CLOTH):
    return np.clip(np.full((1080, 1920, 3), cloth) * np.asarray(scale), 0, 255).astype(np.uint8)


def row(x, label, conf=0.9):
    return [x - 14, 486, x + 14, 514, conf, label]


# ---------------------------------------------------------------- is the light inside the trained range?


@pytest.mark.parametrize("scale", [0.8, 0.9, 1.0, 1.3])
def test_light_like_the_training_pictures_is_trusted(scale):
    assert light(table(scale), 960, 540) is None


@pytest.mark.parametrize("scale", [0.7, 0.6, 0.4])
def test_dim_light_is_doubted(scale):
    assert light(table(scale), 960, 540) == "dim"


def test_warm_and_washed_out_light_are_doubted():
    assert light(table((0.8, 1, 1.1)), 960, 540) == "colour"
    assert light(table(1.6), 960, 540) == "bright"


def test_shadow_over_one_side_only_doubts_the_balls_in_it():
    frame = table()
    frame[:, 1200:] = frame[:, 1200:] * 0.6
    assert light(frame, 600, 500) is None
    assert light(frame, 1600, 500) == "dim"


# ---------------------------------------------------------------- naming the two yellow balls


def test_good_light_keeps_the_check_result():
    rows = [row(600, 0), row(1300, 8)]
    assert name_yellows(rows, [0.01, 0.99], table()) == {}
    assert [r[5] for r in rows] == [0, 8]


@pytest.mark.parametrize("nine, labels", [([0.97, 0.999], [0, 8]), ([0.02, 0.001], [8, 0])])
def test_two_sure_answers_that_contradict_each_other_keep_both_balls(nine, labels):
    """There is one 1 and one 9. With the same number twice, one ball used to vanish from the picture."""
    rows = [row(600, 0), row(1300, 0)]
    assert name_yellows(rows, nine, table()) == {0: "unclear", 8: "unclear"}
    assert [r[5] for r in rows] == labels


@pytest.mark.parametrize("label, nine", [(8, [0.995, 0.999]), (0, [0.02, 0.001])])
def test_a_weak_false_box_does_not_take_the_number_of_the_real_ball(label, nine):
    rows = [row(600, label, 0.95), row(1300, label, 0.46)]
    assert name_yellows(rows, nine, table()) == {}
    assert [r[5] for r in rows] == [label, label]  # the surer box keeps the number, the other one is dropped later


def test_dim_light_keeps_both_balls_and_marks_both():
    rows = [row(600, 0), row(1300, 0), row(601, 0, 0.8)]  # the third is the first ball again
    assert name_yellows(rows, [0.01, 0.02, 0.01], table(0.6)) == {0: "dim", 8: "dim"}
    assert [r[5] for r in rows] == [0, 8, 0]


def test_check_that_hesitates_is_doubted_in_good_light():
    assert name_yellows([row(600, 8)], [0.6], table()) == {8: "unclear"}


def test_a_ball_in_good_light_keeps_its_number_beside_one_in_the_shadow():
    frame = table()
    frame[:, 1200:] = frame[:, 1200:] * 0.6
    rows = [row(600, 8), row(1600, 8)]
    assert name_yellows(rows, [0.98, 0.999], frame) == {0: "dim"}
    assert [r[5] for r in rows] == [8, 0]


# ---------------------------------------------------------------- using what the score already knows


def det(name, x, unsure=True):
    return dict({"class": name}, bbox=(x, 0.5, x + 0.01, 0.52), conf=0.9, unsure="dim" if unsure else None)


def names(dets, remaining):
    return [d["class"] for d in resolve_by_ledger(dets, remaining, lambda d: d["bbox"][0] > 0.8)]


def test_only_yellow_left_is_the_nine_even_if_it_looks_like_the_one():
    assert names([det("1_ball", 0.4)], (2, 9)) == ["9_ball"]
    assert names([det("1_ball", 0.4, unsure=False)], (2, 9)) == ["1_ball"]  # sure: a real contradiction
    assert names([det("1_ball", 0.4)], (1, 2, 9)) == ["1_ball"]
    assert names([det("1_ball", 0.4)], None) == ["1_ball"]


def test_potted_one_that_is_visible_in_its_pocket_does_not_take_the_nines_name():
    assert names([det("1_ball", 0.4), det("9_ball", 0.9)], (2, 9)) == ["9_ball", "1_ball"]
    assert names([det("1_ball", 0.4), det("9_ball", 0.5)], (2, 9)) == ["1_ball", "9_ball"]


# ---------------------------------------------------------------- doubt belongs to the whole shot


def test_one_blurred_look_is_no_doubt_but_a_dark_second_is():
    d = Doubt()
    assert [d.update(x, True, False) for x in (None, "unclear", None, None)] == [None] * 4
    assert [d.update("dim", True, False) for _ in range(3)][-1] == "dim"


def test_doubt_lasts_until_the_shot_ends():
    d = Doubt()
    for _ in range(3):
        d.update("dim", True, False)
    assert all(d.update(None, True, True) == "dim" for _ in range(20))
    assert d.update(None, True, False) is None


def pot_the_nine(i):
    spot = (0.7, 0.65) if i < 14 else (0.82, 0.8)
    return [rolling(i), ball("1_ball", 0.4, 0.3), ball("9_ball", *spot)]


def test_the_loop_reports_doubt_on_the_entry_and_the_result(loop):  # noqa: F811
    for unsure in ({}, {"1_ball": "dim", "9_ball": "dim"}):
        events, _ = loop(pot_the_nine, unsure=unsure)
        entry, result = [e for e in events if e.get("entry")][0], events[-1]
        assert result["pots"] == [9]
        assert bool(entry.get("unsure_yellow")) == bool(result["unsure_yellow"]) == bool(unsure)


def test_no_doubt_is_reported_once_the_score_leaves_one_yellow_ball(loop):  # noqa: F811
    events, _ = loop(pot_the_nine, unsure={"9_ball": "dim"}, remaining=(2, 9))
    assert events[-1]["pots"] == [9] and not events[-1]["unsure_yellow"]


def test_a_doubtful_first_ball_is_not_called_a_first_contact(loop):  # noqa: F811
    def scene(i):
        return [rolling(i), ball("5_ball", 0.7, 0.3),
                ball("9_ball", 0.52 + min(max(i - 18, 0), 8) * 0.01, 0.5), ball("1_ball", 0.4, 0.3)]

    assert loop(scene)[0][-1]["first"] == 9
    assert loop(scene, unsure={"9_ball": "dim"})[0][-1]["first"] is None


# ---------------------------------------------------------------- the operator answers


def test_doubtful_yellow_pot_asks_which_ball(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[9], first=None, unsure_yellow="dim")
    assert answers(d.queue[0]) == [[("1 was potted", [1]), ("9 was potted", [9])]]
    d.post("confirm", ok=False, id=name)
    assert d.match["score"] == [0, 0]
    d.post("shot", resolve=name, kind="Legal", pots=[1])
    assert d.match["score"] == [0, 0] and d.match["shots"][0]["balls"] == "1"


def test_no_question_when_the_score_already_settles_it(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[1])
    d.shot(pots=[9], first=2, unsure_yellow="dim")
    assert d.queue[0]["asks"] == []


def test_both_yellows_potted_needs_no_question(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[1, 9], first=None, unsure_yellow="dim")
    assert d.queue[0]["asks"] == []


def test_one_yellow_down_and_one_on_the_edge_is_one_question(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[1], first=None, edge=[9], unsure_yellow="dim")
    assert answers(d.queue[0]) == [
        [("1 was potted", [1]), ("9 was potted", [9]), ("1 and 9 were potted", [1, 9])]
    ]


def test_doubtful_yellow_on_the_edge_offers_neither(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[], first=None, edge=[9], unsure_yellow="dim")
    assert answers(d.queue[0]) == [
        [("Neither", []), ("1 was potted", [1]), ("9 was potted", [9])]
    ]


def test_unfinished_shot_asks_too(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.begin()
    d.camera(capture_id=name, entry="9_ball", pocket="top_left", time=2, unsure_yellow="dim")
    assert answers(d.queue[0]) == [[("1 was potted", [1]), ("9 was potted", [9])]]
