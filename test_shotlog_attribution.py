"""Shots that stayed open although the shooter was plainly in the picture, and what must still stay open."""

import numpy as np
import pytest

from shotlog.shooter import Shooter

FRAME = np.full((400, 640, 3), 90, np.uint8)
TUNING = dict(jersey=0.65, stance=0.5)
ANA, BEN, NONE = [0.05, 0.9, 0.05], [0.05, 0.05, 0.9], [0.9, 0.05, 0.05]
NEAR, FAR, OTHER = (290, 290, 370, 400), (20, 20, 90, 120), (500, 20, 580, 120)
UP = dict(cue=(0.5, 0.6), to=(0.5, 0.4))  # the cue ball is hit away from NEAR


def play(rows, step=0.1, until=3.0, layout="overhead", told=None):
    """rows(n, t) -> [(box, shirt votes, aiming)] for picture n at time t. The stroke is at until.
    told: (picture, box, shirt), what the operator says about somebody."""
    votes = {}

    class Read:
        def votes(self, frame, box, keep=None):
            return votes[tuple(box)]

        def teach(self, *a):
            return False

    def find(frame, t, **k):
        votes.clear()
        out = []
        for box, vote, *aim in rows(round(t / step), t):
            votes[tuple(box)] = vote
            out.append(dict(box=list(box), aim=aim[0] if aim else 0.0))
        return out

    s = Shooter(Read(), find, ("Ana", "Ben"), layout=layout)
    for n in range(int((until + 0.3) / step + 1e-6) + 1):  # pictures just after the start count too
        s(FRAME, None, None, round(n * step, 3), "cpu", None, TUNING)
        if told and n == told[0]:
            s.teach(next(p["track"] for p in s.people if tuple(p["box"]) == told[1]), told[2])
    return s.decide(until, UP if s.above else None)


def test_a_late_player_with_a_clear_shirt_is_named():
    """The shirt was read clearly in three of five pictures. Averaged with the unclear ones it was thrown away."""
    reads = [NONE, ANA, ANA, NONE, ANA]
    call = play(lambda n, t: [(NEAR, reads[n - 10])] if 10 <= n < 15 else [], step=0.2, until=2.8)
    assert call["shirt"] == 0


@pytest.mark.parametrize("reads", [[NONE, ANA, NONE, NONE, ANA], [ANA, BEN, ANA, BEN, ANA], [ANA, ANA, ANA, BEN, BEN]])
def test_two_clear_pictures_or_mixed_ones_are_not_enough(reads):
    call = play(lambda n, t: [(NEAR, reads[n - 10])] if 10 <= n < 15 else [], step=0.2, until=2.8)
    assert call["shirt"] is None


def test_who_left_the_ball_does_not_hold_back_the_next_player():
    """Ben aims until 1.3 s before the stroke, walks off and stays in the picture. Ana plays."""
    def rows(n, t):
        ben = [(NEAR if t <= 1.7 else OTHER if t > 2.0 else (400, 150, 480, 250), BEN)]
        return ben + [((296, 286, 376, 396) if t >= 2.2 else FAR, ANA)]
    call = play(rows)
    assert call["shirt"] == 0


def test_who_left_is_known_by_the_shirt_when_the_track_was_lost():
    """Ben is not found while he gets up. The same shirt is then seen clearly a few steps away."""
    ben = lambda t: [(NEAR, BEN)] if t <= 1.7 else [((440, 210, 520, 310), BEN)] if t >= 2.2 else []
    call = play(lambda n, t: ben(t) + ([((340, 300, 420, 399), ANA)] if t >= 2.0 else [(FAR, ANA)]))
    assert call["shirt"] == 0


def test_who_left_still_counts_when_nobody_took_the_place():
    """Ben leaves and nobody else is seen at the ball: that is no proof for anybody else."""
    call = play(lambda n, t: [(NEAR if t <= 2.5 else OTHER, BEN), (FAR, ANA)])
    assert call["shirt"] != 0


def test_a_player_who_takes_the_place_at_once_is_not_taken_for_the_one_before():
    """Same box, other shirt: one track holds two people. The pictures since the change belong to Ana."""
    call = play(lambda n, t: [(NEAR, BEN if t < 1.6 else ANA), (FAR, ANA if t < 1.6 else BEN)])
    assert call["shirt"] == 0


def test_a_short_change_of_shirt_proves_nothing():
    call = play(lambda n, t: [(NEAR, BEN if t < 2.7 else ANA)])
    assert call["shirt"] is None


def test_somebody_further_back_does_not_count_while_the_player_flickers():
    """The player is not found in every other picture. The one behind on the same line must not win those."""
    behind = (300, 360, 370, 400)
    player = (290, 250, 370, 330)
    call = play(lambda n, t: [(behind, BEN)] + ([(player, ANA)] if n % 3 == 0 else []), step=0.1)
    assert call["shirt"] == 0


def test_the_one_behind_counts_when_the_nearer_one_is_gone_for_good():
    behind, player = (300, 360, 370, 400), (290, 250, 370, 330)
    call = play(lambda n, t: [(behind, BEN)] + ([(player, ANA)] if t < 1.0 else []))
    assert call["shirt"] == 1


def test_an_unclear_picture_belongs_to_whoever_was_just_there():
    """Ben left and Ana took the place. Pictures without a readable shirt went to Ben's old track and held Ana back."""
    call = play(lambda n, t: [(NEAR, BEN if t < 1.8 else NONE if n % 3 == 0 else ANA)], step=0.15)
    assert call["shirt"] == 0


def test_one_misread_picture_right_before_the_stroke_is_not_another_person():
    """Nobody can be replaced at the same spot within one picture."""
    call = play(lambda n, t: [(NEAR, BEN if n == 12 else ANA)], step=0.25)
    assert call["shirt"] == 0


def test_a_second_person_beside_the_player_is_still_a_doubt():
    """Two people stand at the ball together and only one shirt is readable."""
    both = (250, 290, 325, 400)
    call = play(lambda n, t: [(NEAR, ANA), (both, NONE)], step=0.25)
    assert call["shirt"] is None


def test_somebody_else_in_the_same_colour_is_not_the_player_who_left():
    """Ana plays and is hidden for the last second. The referee far away wears her colour; Ben waits beside the line."""
    call = play(lambda n, t: ([(NEAR, ANA)] if t < 2.0 else []) + [(OTHER, ANA), ((220, 330, 300, 400), BEN)])
    assert call["shirt"] != 1


@pytest.mark.parametrize("step, wrong", [(0.1, (5, 14, 27)), (0.2, (3, 7, 12)), (1 / 30, (60, 61, 62)), (0.1, (28, 29, 30))])
def test_a_few_misread_pictures_of_a_stranger_name_nobody(step, wrong):
    """A referee in black is taken for Ana in three pictures. All the others say: another shirt."""
    assert play(lambda n, t: [(NEAR, ANA if n in wrong else NONE)], step=step)["shirt"] is None


@pytest.mark.parametrize("seed", range(20))
def test_random_misread_pictures_of_a_stranger_name_nobody(seed):
    wrong = np.random.default_rng(seed).random(99) < 0.1
    assert play(lambda n, t: [(NEAR, ANA if wrong[n] else NONE)])["shirt"] is None


@pytest.mark.parametrize("layout", ["two", "switched"])
@pytest.mark.parametrize("step, lost, false", [(1 / 30, 0.65, 0.3), (0.1, 0.65, 0.4), (0.2, 0.65, 0.4)])
def test_without_the_stroke_line_a_lost_pose_does_not_mean_that_the_player_left(layout, step, lost, false):
    """From the side only the pose is known. Ana stays where she is, and Ben is taken for aiming for a moment."""
    call = play(lambda n, t: [(NEAR, ANA, 0.9 if t <= 3 - lost else 0.0), (OTHER, BEN, 0.9 if 3 - false <= t <= 3 else 0.0)], step=step, layout=layout)
    assert call["shirt"] != 1


@pytest.mark.parametrize("step", [1 / 30, 0.1, 0.2])
@pytest.mark.parametrize("since", [2.8, 2.9])
def test_who_did_not_move_has_not_left_when_somebody_passes_the_cue_ball(step, since):
    """Ben passes between Ana and the cue ball. Ana never moved."""
    call = play(lambda n, t: [(NEAR, ANA)] + ([((325, 230, 420, 330), BEN)] if since <= t <= 3.01 else []), step=step)
    assert call["shirt"] != 1


def test_a_passer_by_does_not_take_the_shot_from_the_player():
    call = play(lambda n, t: [(NEAR, ANA)] + ([((325, 230, 420, 330), BEN)] if 2.89 <= t <= 3.01 else []))
    assert call["shirt"] == 0


@pytest.mark.parametrize("step", [0.1, 0.2])
def test_what_the_operator_said_is_not_overruled_by_earlier_pictures(step):
    """Read as Ana. The operator says it is Ben."""
    first = round(2.6 / step)
    call = play(lambda n, t: [(NEAR, ANA)] if n >= first else [], step=step, told=(first + 2 if step == 0.1 else first + 1, NEAR, 1))
    assert call["shirt"] != 0


def test_a_change_of_shirt_before_the_operator_spoke_changes_nothing():
    call = play(lambda n, t: [(NEAR, BEN if t <= 1.2 else ANA if n % 2 else NONE)], step=0.2, told=(8, NEAR, 1))
    assert call["shirt"] == 1


@pytest.mark.parametrize("step", [0.1, 0.2])
def test_earlier_pictures_of_somebody_who_does_not_play_name_nobody(step):
    call = play(lambda n, t: [(NEAR, ANA if n % 2 else NONE)], step=step, told=(round(2.6 / step), NEAR, None))
    assert call["shirt"] is None


@pytest.mark.parametrize("left", [2.0, 2.2, 2.4])
def test_a_bystander_in_the_same_colour_does_not_prove_that_the_player_left(left):
    """Ana is hidden. Only then a referee in her colour is seen, far away. Ben waits beside the line."""
    call = play(lambda n, t: ([(NEAR, ANA)] if t <= left else [(OTHER, ANA)]) + [((220, 330, 300, 400), BEN)])
    assert call["shirt"] != 1


def test_the_pictures_of_a_late_player_are_not_given_to_the_one_before():
    """Ben is read clearly at the spot where Ana stood, and nothing of Ana is seen after that."""
    assert play(lambda n, t: [(NEAR, ANA)] if t <= 2.6 else [(NEAR, BEN)] if t >= 3.0 else [], step=0.2)["shirt"] is None


@pytest.mark.parametrize("last", [3.0, 3.1])
def test_a_long_gap_is_not_a_moment(last):
    assert play(lambda n, t: [(NEAR, ANA)] if t <= 2.0 else [(NEAR, BEN)] if 3.0 <= t <= last + 0.01 else [])["shirt"] != 0
