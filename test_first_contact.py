"""Which ball was hit first, when the looks are a tenth of a second apart."""

import math

from scripts.first_contact import first_contact
from scripts.shot_tracker import ShotTracker

A = 9 / 16
SIZE = 0.0144  # ball diameter in picture widths


def norm(p):
    return [p[0], p[1] / A]


def looks(before, *later):
    """before and later in picture widths; returns what the tracker hands over."""
    start = {n: norm(p) for n, p in before.items()}
    return start, [(0.1 * k, {n: norm(p) for n, p in (before | now).items()}) for k, now in enumerate(later, 1)]


def leaves(ball, towards, far):
    d = math.dist(ball, towards)
    return tuple(a + (b - a) / d * far for a, b in zip(ball, towards))


def test_two_balls_moved_between_looks_the_one_the_cue_ball_could_reach_was_first():
    # Cue hits the 2 straight on, the 2 drives into the 5 behind it.
    before = {"cue_ball": (0.3, 0.28), "2_ball": (0.4, 0.28), "5_ball": (0.5, 0.28)}
    shot = looks(before, {"cue_ball": (0.39, 0.28), "2_ball": (0.485, 0.28), "5_ball": (0.56, 0.28)})
    assert first_contact(*shot, SIZE) == 2


def test_a_thin_hit_counts_before_the_ball_behind_it():
    before = {"cue_ball": (0.3, 0.28), "1_ball": (0.4, 0.2935), "4_ball": (0.5, 0.28)}
    shot = looks(before, {"cue_ball": (0.47, 0.279), "1_ball": (0.4012, 0.2985), "4_ball": (0.55, 0.28)})
    assert first_contact(*shot, SIZE) == 1


def test_a_ball_in_the_way_that_did_not_visibly_move_is_a_question():
    before = {"cue_ball": (0.3, 0.28), "1_ball": (0.4, 0.2935), "4_ball": (0.5, 0.28)}
    shot = looks(before, {"cue_ball": (0.47, 0.279), "4_ball": (0.55, 0.28)})
    assert first_contact(*shot, SIZE) is None


def test_two_balls_that_could_both_have_been_first_are_a_question():
    # Both sit on the cue ball's line of travel at the same moment, one on each side.
    before = {"cue_ball": (0.3, 0.28), "3_ball": (0.4, 0.2872), "6_ball": (0.4, 0.2728)}
    shot = looks(before, {"3_ball": leaves((0.4, 0.2872), (0.5, 0.345), 0.05),
                          "6_ball": leaves((0.4, 0.2728), (0.5, 0.215), 0.05)})
    assert first_contact(*shot, SIZE) is None


def test_one_ball_hit_and_nothing_else_near():
    before = {"cue_ball": (0.3, 0.28), "7_ball": (0.5, 0.35), "8_ball": (0.7, 0.2)}
    shot = looks(before, {"cue_ball": (0.4, 0.31)}, {"7_ball": (0.56, 0.37)})
    assert first_contact(*shot, SIZE) == 7


def test_nothing_moved_is_no_answer():
    before = {"cue_ball": (0.3, 0.28), "7_ball": (0.5, 0.35)}
    assert first_contact(*looks(before, {"cue_ball": (0.4, 0.31)}), SIZE) is None


# ---- the tracker ----


def dets(balls):
    return [{"class": n, "conf": 0.9, "bbox": (x - 0.007, y - 0.0125, x + 0.007, y + 0.0125)}
            for n, (x, y) in balls.items()]


def feed(tracker, frames, t=0.0):
    out = []
    for balls in frames:
        t += 0.1
        out += tracker.update(dets(balls), t)
    return out


def table(tmp_path):
    t = ShotTracker(str(tmp_path / "x.json"))
    t.start_rack()
    return t


def test_a_ball_missed_in_the_last_look_before_the_shot_is_still_known(tmp_path):
    t = table(tmp_path)
    rest = {"cue_ball": (0.3, 0.5), "1_ball": (0.6, 0.5)}
    feed(t, [rest] * 8 + [{"cue_ball": (0.3, 0.5)}] + [rest | {"cue_ball": (0.3 + 0.04 * k, 0.5)} for k in (1, 2, 3)])
    assert t.shot and t.shot["before"]["1_ball"] == [0.6, 0.5]


def test_a_stop_shot_is_noticed_by_the_ball_it_sent_away(tmp_path):
    t = table(tmp_path)
    rest = {"cue_ball": (0.3, 0.5), "1_ball": (0.33, 0.5)}
    sent = [{"cue_ball": (0.3155, 0.5), "1_ball": (0.33 + 0.03 * k, 0.5)} for k in range(1, 9)]
    events = feed(t, [rest] * 8 + sent + [sent[-1]] * 14)
    assert [e["type"] for e in events if e["type"].startswith("shot")] == ["shot_start", "shot_end"]
    assert t.shots[0]["before"]["cue_ball"] == [0.3, 0.5]


def test_a_ball_moved_by_hand_while_the_cue_ball_lies_still_is_no_shot(tmp_path):
    t = table(tmp_path)
    rest = {"cue_ball": (0.3, 0.5), "1_ball": (0.6, 0.5)}
    events = feed(t, [rest] * 8 + [rest | {"1_ball": (0.6 + 0.02 * k, 0.5)} for k in range(9)])
    assert not any(e["type"] == "shot_start" for e in events)


def test_one_missed_look_does_not_restart_the_wait_for_still_balls(tmp_path):
    t = table(tmp_path)
    rest = {"cue_ball": (0.3, 0.5), "1_ball": (0.7, 0.3), "2_ball": (0.7, 0.7)}
    end = rest | {"cue_ball": (0.46, 0.5)}
    flicker = [{n: p for n, p in end.items() if k % 5 or n != "2_ball"} for k in range(16)]
    events = feed(t, [rest] * 8 + [rest | {"cue_ball": (0.3 + 0.04 * k, 0.5)} for k in (1, 2, 3, 4)] + flicker)
    assert any(e["type"] == "shot_end" for e in events)


def test_a_fast_ball_that_vanished_far_from_a_pocket_is_a_question_not_a_miss(tmp_path):
    t = table(tmp_path)
    t.pockets = [(x, y * A) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
    rest = {"cue_ball": (0.3, 0.3), "1_ball": (0.4, 0.4)}
    gone = [{"cue_ball": (0.4 + 0.01 * k, 0.4)} for k in range(3)] + [{"cue_ball": (0.42, 0.4)}] * 20
    feed(t, [rest] * 8 + [rest | {"cue_ball": (0.35, 0.35)}, {"cue_ball": (0.39, 0.39), "1_ball": (0.45, 0.45)},
                          {"cue_ball": (0.395, 0.395), "1_ball": (0.52, 0.5)}] + gone)
    assert t.shots[0]["potted"] == [] and t.shots[0]["lost"] == ["1_ball"]


def test_a_still_ball_hidden_in_the_middle_of_the_table_is_no_question(tmp_path):
    t = table(tmp_path)
    t.pockets = [(x, y * A) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
    rest = {"cue_ball": (0.3, 0.3), "1_ball": (0.4, 0.4), "3_ball": (0.6, 0.6)}
    hidden = {"cue_ball": (0.42, 0.42), "1_ball": (0.55, 0.45)}
    feed(t, [rest] * 8 + [rest | {"cue_ball": (0.34 + 0.04 * k, 0.34 + 0.04 * k)} for k in range(3)] + [hidden] * 25)
    assert t.shots[0]["lost"] == []


def test_a_ball_gone_at_the_moment_of_the_hit_leaves_the_first_ball_open():
    before = {"cue_ball": (0.3, 0.28), "2_ball": (0.4, 0.28), "5_ball": (0.5, 0.36)}
    start, trace = looks(before, {"cue_ball": (0.34, 0.28)}, {"cue_ball": (0.4, 0.29)},
                         {"cue_ball": (0.45, 0.33), "5_ball": (0.53, 0.39)}, {"cue_ball": (0.46, 0.33), "5_ball": (0.56, 0.42)})
    for _, now in trace[1:]:
        del now["2_ball"]
    assert first_contact(start, trace, SIZE) is None


def test_a_ball_potted_before_it_was_seen_moving_is_a_question(tmp_path):
    t = table(tmp_path)
    t.pockets = [(x, y * A) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
    rest = {"cue_ball": (0.3, 0.5), "1_ball": (0.5, 0.65)}
    cue = [(0.38, 0.56), (0.46, 0.62), (0.49, 0.63), (0.5, 0.63)]
    feed(t, [rest] * 8 + [rest | {"cue_ball": cue[0]}, rest | {"cue_ball": cue[1]}]
         + [{"cue_ball": cue[2]}] + [{"cue_ball": cue[3]}] * 22)
    assert t.shots[0]["potted"] == [] and t.shots[0]["lost"] == ["1_ball"]


# ---- rails ----


def quiet_shot(change=None):
    """The 1 is nudged in the middle of the table and nothing reaches a rail: a No rail foul."""
    from arena_capture import rail_hits

    pockets = [(x, y * A) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
    still = {"5_ball": [0.6, 0.6], "6_ball": [0.35, 0.65]}
    before = {"cue_ball": [0.4, 0.5], "1_ball": [0.45, 0.5]} | still
    frames = [(0.1 * k, {"cue_ball": [min(0.4 + 0.02 * k, 0.44), 0.5], "1_ball": [0.45 + min(max(k - 1, 0), 4) * 0.02, 0.5]} | still)
              for k in range(1, 9)]
    if change:
        change(frames)
    paths = {"cue_ball": [[0.1, 0.42, 0.5], [0.2, 0.44, 0.5]], "1_ball": [[0.1 * k, 0.45 + 0.02 * (k - 1), 0.5] for k in range(2, 6)]}
    return rail_hits(dict(before=before, paths=paths, first_moved=1, is_break=False), pockets, frames)


def test_no_rail_is_seen_when_every_ball_is_followed():
    assert quiet_shot() == 0


def test_a_still_ball_missed_for_two_looks_does_not_spoil_the_rail_check():
    def miss(frames):
        del frames[3][1]["5_ball"], frames[4][1]["5_ball"]

    assert quiet_shot(miss) == 0


def test_a_moving_ball_missed_for_a_look_leaves_the_rails_open():
    def miss(frames):
        del frames[3][1]["1_ball"]

    assert quiet_shot(miss) is None


def test_a_still_ball_that_never_came_back_leaves_the_rails_open():
    def miss(frames):
        for _, now in frames[3:]:
            del now["5_ball"]

    assert quiet_shot(miss) is None
