"""A ball is proposed as potted only when it is clearly down, not hanging on the lip."""

import random

import pytest

from scripts.shot_tracker import ShotTracker

POCKETS = [(x, y) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]


def box(name, x, y, w=0.015, h=0.027, conf=0.9):
    return {"class": name, "conf": conf, "bbox": (x - w / 2, y - h / 2, x + w / 2, y + h / 2)}


def tracker():
    t = ShotTracker()
    t.save = lambda: None
    return t


def cue(i):
    """At rest, then rolling for one second from sample 10, so a shot opens."""
    return box("cue_ball", 0.3 + min(max(i - 10, 0), 10) * 0.02, 0.5)


def play(ball, samples=60, jitter=0.0, seed=0):
    """Run ball(i) -> (x, y) or None through the tracker at ten samples a second."""
    rng, t, events = random.Random(seed), tracker(), []
    for i in range(samples):
        dets = [box("pocket", x, y, 0.035, 0.062) for x, y in POCKETS] + [cue(i)]
        spot = ball(i)
        if spot:
            x, y = spot
            dets.append(
                box("9_ball", x + rng.gauss(0, jitter) / 1920, y + rng.gauss(0, jitter) / 1080)
            )
        events += t.update(dets, i / 10)
    return t, events


def potted(events):
    return [e["ball"] for e in events if e["type"] == "pot"]


def on_lip(depth):
    """A point on the line from the bottom right pocket to the table centre.

    depth is the squared pocket-ellipse distance: 0 is the pocket centre, 1 its edge.
    """
    return 0.82 - 0.035 / 2 * (depth / 2) ** 0.5, 0.8 - 0.062 / 2 * (depth / 2) ** 0.5


@pytest.mark.parametrize("depth", [0.84, 0.96, 1.10, 1.27])  # the four labelled stills
@pytest.mark.parametrize("jitter", [0, 1, 2, 3])
def test_hanging_ball_is_never_potted(depth, jitter):
    for seed in range(25):
        _, events = play(lambda i: on_lip(depth), jitter=jitter, seed=seed)
        # At 3 px the tracker cannot always tell that any ball, on a lip or not, has stopped.
        assert jitter > 2 or any(e["type"] == "shot_end" for e in events)
        assert not [e for e in events if e["type"] in ("pot", "pocket_entry")], (depth, jitter, seed)


@pytest.mark.parametrize("depth", [0.05, 0.3, 0.4])
def test_ball_resting_in_the_pocket_is_potted_while_still_visible(depth):
    def ball(i):
        return (0.7, 0.65) if i < 14 else on_lip(depth)

    for seed in range(25):
        _, events = play(ball, jitter=1.5, seed=seed)
        assert potted(events) == [9], (depth, seed)


# Real detections put a ball on the lip at 0.55-1.04 and a potted ball at 0.08-0.95, depending on
# the model and picture size. In that overlap the picture cannot tell them apart.
@pytest.mark.parametrize("depth", [0.55, 0.63, 0.73, 0.8, 0.95])
def test_ball_that_stops_on_the_edge_is_a_question_and_not_a_pot(depth):
    for seed in range(25):
        t, events = play(lambda i: (0.7, 0.65) if i < 14 else on_lip(depth), jitter=0.3, seed=seed)
        assert not [e for e in events if e["type"] in ("pot", "pocket_entry")], (depth, seed)
        assert t.shots[-1]["edge"] == ["9_ball"], (depth, seed)


@pytest.mark.parametrize("depth", [0.55, 0.63, 0.73, 0.8, 0.95])
def test_ball_that_was_already_on_the_edge_is_not_asked_about_again(depth):
    for seed in range(25):
        t, events = play(lambda i: on_lip(depth), jitter=0.3, seed=seed)
        assert not [e for e in events if e["type"] in ("pot", "pocket_entry")], (depth, seed)
        assert t.shots[-1]["edge"] == [], (depth, seed)


def test_cue_ball_that_stops_on_the_edge_is_a_question_and_not_a_scratch():
    t, events = tracker(), []
    for i in range(60):
        x, y = line((0.6, 0.5), on_lip(0.7), i, 10, 20)
        dets = [box("pocket", a, b, 0.035, 0.062) for a, b in POCKETS]
        events += t.update(dets + [box("cue_ball", x, y), box("5_ball", 0.3, 0.5)], i / 10)
    assert not [e for e in events if e["type"] == "scratch"]
    assert t.shots[-1]["edge"] == ["cue_ball"]


def test_ball_that_drops_out_of_sight_is_potted():
    def ball(i):
        if i < 14:
            return 0.7, 0.65
        return on_lip(0.9) if i < 16 else None

    assert potted(play(ball)[1]) == [9]


def test_ball_that_rolls_back_out_is_not_potted_and_stays_tracked():
    def ball(i):
        if i < 14:
            return 0.7, 0.65
        if i < 16:
            return POCKETS[-1]
        return 0.75, 0.7

    t, events = play(ball)
    assert potted(events) == []
    assert "9_ball" in t.tracks
    assert [e["ball"] for e in events if e["type"] == "pocket_exit"] == ["9_ball"]


def yellow_run(one, nine, seed, labels=lambda i: ("1_ball", "9_ball")):
    """Play a 1 and a 9 along two paths. Returns the tracker and its events."""
    rng, t, events = random.Random(seed), tracker(), []
    for i in range(60):
        dets = [box("pocket", x, y, 0.035, 0.062) for x, y in POCKETS] + [cue(i)]
        for name, spot in zip(labels(i), (one(i), nine(i))):
            if spot:
                dets.append(box(name, spot[0] + rng.gauss(0, 1) / 1920, spot[1] + rng.gauss(0, 1) / 1080))
        events += t.update(dets, i / 10)
    return t, events


def line(a, b, i, start, stop):
    part = min(max((i - start) / (stop - start), 0), 1)
    return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part


def test_nine_rolling_through_the_ones_old_spot_does_not_swap_them():
    def one(i):
        return line((0.64, 0.5), (0.82, 0.8), i, 16, 26) if i < 28 else None

    def nine(i):
        return line((0.67, 0.5), (0.70, 0.68), i, 16, 28)

    for seed in range(100):
        t, events = yellow_run(one, nine, seed)
        assert potted(events) == [1], seed
        assert "9_ball" in t.tracks and "1_ball" not in t.tracks


@pytest.mark.parametrize("mixed", [("9_ball", "1_ball"), ("1_ball", "1_ball"), ("9_ball", "9_ball")])
def test_brief_label_mix_up_between_resting_yellows_keeps_both(mixed):
    def labels(i):
        return mixed if 20 <= i < 24 else ("1_ball", "9_ball")

    t, _ = yellow_run(lambda i: (0.6, 0.4), lambda i: (0.7, 0.6), 1, labels)
    assert t.tracks["1_ball"].pos[0] == pytest.approx(0.6, abs=0.005)
    assert t.tracks["9_ball"].pos[0] == pytest.approx(0.7, abs=0.005)
