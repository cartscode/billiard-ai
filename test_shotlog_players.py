"""Which player took the shot: shirts taught on the spot, then who was aiming before the cue ball moved."""

import numpy as np
import pytest

from scripts.player_tracks import PlayerTracks
from shotlog.shirts import House, Named, Shirts, groups, look
from shotlog.shooter import Shooter

RED, BLUE, NAVY, BLACK, WHITE, GREEN = (40, 40, 200), (200, 80, 30), (70, 25, 15), (22, 22, 22), (225, 225, 225), (60, 150, 40)
BOX = (100, 60, 200, 300)


def person(color, light=1.0, seed=0, frame=None, box=BOX):
    """A plain figure: head, shirt, trousers, on a dark floor, with picture noise."""
    rng = np.random.default_rng(seed)
    frame = np.full((400, 640, 3), 35, float) if frame is None else frame.astype(float)
    l, t, r, b = box
    h, w = b - t, r - l
    frame[t : t + h // 7, l + w // 3 : r - w // 3] = (120, 150, 190)
    frame[t + h // 7 : t + h * 11 // 20, l + w // 8 : r - w // 8] = color
    frame[t + h * 11 // 20 : b, l + w // 5 : r - w // 5] = (60, 50, 45)
    return np.clip(frame * light + rng.normal(0, 5, frame.shape), 0, 255).astype(np.uint8)


def taught(*colors):
    shirts = Shirts()
    for i, color in enumerate(colors):
        for n in range(6):
            shirts.teach(i, look(person(color, 0.85 + 0.05 * n, n), BOX))
    return shirts


@pytest.mark.parametrize("pair", [(RED, BLUE), (BLACK, WHITE), (NAVY, RED), (GREEN, BLUE), (NAVY, BLUE), (BLACK, RED)])
@pytest.mark.parametrize("light", [0.7, 1.0, 1.15])
def test_taught_shirts_are_told_apart_in_other_light(pair, light):
    shirts = taught(*pair)
    for i, color in enumerate(pair):
        votes = shirts.votes(person(color, light, 99), BOX)
        assert np.argmax(votes) == i + 1 and votes[i + 1] >= 0.65


def test_a_shirt_nobody_taught_is_not_a_player():
    votes = taught(RED, BLUE).votes(person(GREEN), BOX)
    assert votes[0] > 0.65


def test_a_taught_official_is_not_a_player():
    shirts = taught(RED, BLUE)
    for n in range(6):
        shirts.teach(None, look(person(BLACK, 1, n), BOX))
    assert np.argmax(shirts.votes(person(BLACK, 0.9, 50), BOX)) == 0


def test_a_player_without_samples_is_never_named():
    shirts = Shirts(2)
    for n in range(6):
        shirts.teach(0, look(person(RED, 1, n), BOX))
    assert shirts.votes(person(BLUE), BOX)[2] == 0


def test_similar_shirts_are_reported_before_the_match():
    assert taught(RED, BLUE).closest() is None
    assert taught(RED, (45, 45, 190)).closest() == (0, 1)


def test_samples_survive_saving():
    shirts = taught(RED, BLUE)
    again = Shirts.load(shirts.dump())
    assert np.allclose(again.votes(person(RED), BOX), shirts.votes(person(RED), BOX), atol=1e-3)


def test_house_shirts_come_from_the_trained_model():
    house = House(["yellow", "lime"])
    row = house.net.x[house.net.y == 2][0]
    votes = house.of(row)
    assert votes[1] > 0.65 and len(votes) == 3  # yellow is the first player here


def test_a_named_colour_works_without_samples_but_teammates_share_it():
    votes = Named(["red", "blue"]).votes(person(RED), BOX)
    assert votes[1] == 1
    assert groups(["Red", "blue", " red", ""]) == [0, 1, 0, 2]


# ---------------------------------------------------------------- who was aiming


class Fixed:
    """Shirt votes by the left edge of the box."""

    def __init__(self, table):
        self.table = table

    def votes(self, frame, box):
        return self.table[box[0]]


A, B, UNSURE = [0.05, 0.95, 0], [0.05, 0, 0.95], [0.5, 0.25, 0.25]
FRAME = np.zeros((400, 640, 3), np.uint8)


def shooter(rows, table, until=2.0):
    """rows(t) -> [(left edge, aiming score)]"""
    s = Shooter(Fixed(table), lambda frame, t, **k: [dict(box=[x, 50, x + 90, 300], aim=a) for x, a in rows(t)])
    tracks = PlayerTracks()
    for k in range(int(until * 10) + 1):
        s(FRAME, None, tracks, k / 10, "cpu", None, dict(jersey=0.65, stance=0.5))
    return s


def test_the_aiming_player_is_the_shooter():
    call = shooter(lambda t: [(10, 0.9), (300, 0.0)], {10: A, 300: B}).decide(2.0)
    assert call["shirt"] == 0 and call["score"] > 0.7 and call["why"] == ""


def test_nobody_aiming_is_not_guessed():
    call = shooter(lambda t: [(10, 0.1), (300, 0.0)], {10: A, 300: B}).decide(2.0)
    assert call["shirt"] is None and "aiming" in call["why"]


def test_two_players_aiming_is_not_guessed():
    call = shooter(lambda t: [(10, 0.9), (300, 0.9)], {10: A, 300: B}).decide(2.0)
    assert call["shirt"] is None and "Two" in call["why"]


def test_an_unclear_shirt_is_not_guessed():
    call = shooter(lambda t: [(10, 0.9)], {10: UNSURE}).decide(2.0)
    assert call["shirt"] is None and "shirt" in call["why"]


def test_the_player_who_stood_up_earlier_does_not_win():
    """Ana practises her stroke, walks off, and Ben plays."""
    rows = lambda t: [(10, 0.9 if t < 1 else 0.0), (300, 0.9 if t >= 1.4 else 0.0)]
    assert shooter(rows, {10: A, 300: B}, 3).decide(3.0)["shirt"] == 1


def test_old_evidence_does_not_count():
    s = shooter(lambda t: [(10, 0.9)], {10: A})
    assert s.decide(9.0)["shirt"] is None


def test_no_player_camera_is_said_plainly():
    s = Shooter(Fixed({}), lambda *a, **k: [])
    assert s.decide(1.0)["why"] == "Player recognition did not run on this source"
    for k in range(10):
        s(FRAME, None, None, k / 10, "cpu", None, dict(jersey=0.65, stance=0.5))
    assert s.decide(0.9)["why"] == "Nobody was visible before the shot"


def test_a_taught_person_is_followed_for_more_samples():
    s = Shooter(Shirts(2), lambda frame, t, **k: [dict(box=list(BOX), aim=0)])
    tracks = PlayerTracks()
    look_at = lambda k: s(person(RED, 1, k), None, tracks, k / 10, "cpu", None, dict(jersey=0.65, stance=0.5))
    look_at(0)
    s.teach(s.people[0]["track"], 0)
    for k in range(1, 60):
        look_at(k)
    assert s.shirts.counts()[0] == 24
    assert s.people[0]["shirt"] is None or s.people[0]["shirt"] == 0
    with pytest.raises(ValueError):
        s.teach(999, 0)


def test_memory_expires_and_is_not_transferred_to_another_shirt():
    from shotlog.shooter import Tracks
    tracks = Tracks()
    def see(t, votes, crop=False):
        return tracks.update([dict(box=BOX, votes=votes, aim=0, crop=crop)], t)[0]
    red, blue, hidden = [0, 1, 0], [0, 0, 1], [1, 0, 0]
    see(0, red)
    original = see(0.2, red)
    assert see(1, hidden, True)["identity"] == 1
    assert "identity" not in see(2.3, hidden, True)
    see(3, red)
    known = see(3.2, red)
    assert see(5.5, red)["track"] == known["track"]
    assert see(5.6, blue)["track"] != known["track"]


def test_verified_shot_can_be_learned_after_all_positions_are_full():
    shirts = Shirts(2)
    for i in range(4):
        shirts.teach(0, [i], i)
    shirts.teach(0, [9], "shot 1")
    shirts.teach(0, [9], "shot 1")
    assert len(shirts.rows[0]) == 5
