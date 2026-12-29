"""Too few looks a second means missed shots, so the desk stops suggesting and says so."""

import pytest

from scripts.pace import Pace
from test_capture_loop import ball, loop, rolling  # noqa: F401  (loop is a fixture)
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)
import matchdesk as desk


def run(times):
    p = Pace()
    return [p.look(t) for t in times]


@pytest.mark.parametrize("rate, slow", [(1, True), (3, True), (4, True), (5, False), (10, False), (30, False)])
def test_steady_rates(rate, slow):
    assert run([i / rate for i in range(rate * 6)])[-1] is slow


def test_nothing_is_judged_before_three_seconds():
    assert not any(run([0, 1, 2]))


def test_one_short_hitch_is_forgiven_and_a_long_stall_is_not():
    ten = [i / 10 for i in range(60)]
    assert not any(run([t if t < 3 else t + 0.6 for t in ten]))
    assert any(run([t if t < 3 else t + 2 for t in ten]))


def test_it_recovers_within_three_good_seconds():
    slow = [i / 2 for i in range(10)]
    after = run(slow + [5 + i / 10 for i in range(40)])
    assert after[10] is True and after[10 + 30] is False


def test_a_camera_cut_starts_a_new_measurement_but_keeps_the_verdict():
    p = Pace()
    for i in range(12):
        p.look(i / 2)
    assert p.slow
    p.cut()
    assert p.look(20) is True  # not judged again yet
    p = Pace()
    for i in range(40):
        p.look(i / 10)
    p.cut()
    assert p.look(20) is False  # the time spent on the other camera is not a stall


def pot_the_three(i):
    return [rolling(i), ball("3_ball", *((0.7, 0.65) if i < 14 else (0.82, 0.8)))]


def test_slow_analysis_makes_no_suggestions_and_reports_it(loop):  # noqa: F811
    events, _ = loop(lambda i: [ball("cue_ball", 0.3 + min(max(i - 12, 0), 5) * 0.05, 0.5)], fps=3)
    assert events == [] and loop.metrics["slow"] is True and loop.metrics["looks"] == 3.0
    events, _ = loop(pot_the_three)
    assert events[-1]["pots"] == [3] and loop.metrics["slow"] is False


def test_unfinished_shot_is_shown_as_interrupted_while_calls_are_paused(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.begin()
    desk.session.update(running=True, metrics=dict(slow=False))
    assert d.queue[0]["live"] is True
    desk.session.update(metrics=dict(slow=True))
    assert d.queue[0]["live"] is False


def test_a_very_slow_switched_feed_is_reported_too(loop):  # noqa: F811
    # Gaps this long also restart the camera-view check, which must not hide the problem.
    loop(lambda i: [ball("cue_ball", 0.3, 0.5)], samples=10, fps=1)
    assert loop.metrics["slow"] is True
