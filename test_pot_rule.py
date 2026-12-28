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


@pytest.mark.parametrize("depth", [0.05, 0.3, 0.6])
def test_ball_resting_in_the_pocket_is_potted_while_still_visible(depth):
    def ball(i):
        return (0.7, 0.65) if i < 14 else on_lip(depth)

    for seed in range(25):
        _, events = play(ball, jitter=1.5, seed=seed)
        assert potted(events) == [9], (depth, seed)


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
