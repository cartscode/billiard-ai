"""The setup check turns ten seconds of pictures into plain green, amber and red lines."""

import numpy as np
import pytest

import desk_config
from scripts.setup_check import SetupCheck

POCKETS = [(x, y) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
CLOTH = (120, 128, 101)


def watch(looks=60, view="top", pockets=POCKETS, cloth=CLOTH, size=(1920, 1080), fps=30, busy=0.05,
          live=True, preset=0, side=None, hidden=0):
    """Feed a check with a steady scene. hidden: looks in which a player covers one pocket."""
    c = SetupCheck(live=live, settings=desk_config.DEFAULTS | desk_config.PRESETS[preset]["settings"])
    frame = np.full((size[1], size[0], 3), cloth, np.uint8)
    for i in range(looks):
        t = i / 10
        seen = pockets[:-1] if i < hidden else pockets
        c.picture(frame, round(t * fps), t, view if isinstance(view, str) else view(i), side)
        if (view if isinstance(view, str) else view(i)) == "top":
            c.look(frame, seen, busy)
    return c.report()


def line(report, key):
    return next(x for x in report["lines"] if x["key"] == key)


def test_a_good_overhead_camera_is_green_with_one_line_per_question():
    r = watch()
    assert r["level"] == "green"
    assert [x["key"] for x in r["lines"]] == ["view", "table", "picture", "rate", "light", "speed"]
    assert not any(x["fix"] for x in r["lines"])


@pytest.mark.parametrize("key, level, scene", [
    ("view", "red", dict(view="side")),
    ("view", "red", dict(view="unknown")),
    ("view", "amber", dict(view=lambda i: "side" if i % 3 == 0 else "top")),
    ("table", "red", dict(pockets=[])),
    ("table", "red", dict(pockets=POCKETS[:4])),
    ("table", "amber", dict(hidden=30)),
    ("table", "red", dict(pockets=[(y, x) for x, y in POCKETS])),  # turned by a quarter
    ("table", "amber", dict(pockets=[(0.5 + (x - 0.5) * 0.6, 0.5 + (y - 0.5) * 0.6) for x, y in POCKETS])),
    ("picture", "amber", dict(size=(640, 360))),
    ("picture", "red", dict(size=(640, 480))),  # not widescreen
    ("rate", "amber", dict(fps=7)),
    ("rate", "red", dict(fps=3)),
    ("light", "amber", dict(cloth=(72, 77, 60))),
    ("light", "amber", dict(cloth=(235, 240, 200))),
    ("light", "amber", dict(cloth=(80, 110, 125))),
    ("speed", "red", dict(busy=0.4)),
    ("speed", "amber", dict(busy=0.18)),
])
def test_each_problem_is_found_and_comes_with_something_to_do(key, level, scene):
    r = watch(**scene)
    bad = line(r, key)
    assert bad["level"] == level and bad["fix"]
    assert r["level"] == max((x["level"] for x in r["lines"]), key=["green", "amber", "red"].index)


def test_a_slow_computer_is_offered_the_next_lighter_setting_then_manual():
    assert watch(busy=0.4)["offer"] == "Balanced"
    assert watch(busy=0.4, preset=1)["offer"] == "Light"
    assert watch(busy=0.4, preset=2)["offer"] == "Manual"
    assert watch()["offer"] is None


def test_a_slow_computer_does_not_block_a_recording():
    """A recording waits for the computer, so no shot is lost."""
    r = watch(busy=0.4, live=False)
    assert line(r, "speed")["level"] == "amber" and r["offer"] == "Balanced"


def test_the_side_camera_is_checked_too():
    assert line(watch(side="side"), "side")["level"] == "green"
    assert line(watch(side="top"), "side")["level"] == "amber"


def test_no_picture_is_red():
    r = SetupCheck(live=True, settings=desk_config.DEFAULTS).report()
    assert r["level"] == "red" and [x["key"] for x in r["lines"]] == ["view"]


def test_one_slow_first_look_does_not_count():
    c = SetupCheck(live=True, settings=desk_config.DEFAULTS)
    frame = np.full((1080, 1920, 3), CLOTH, np.uint8)
    for i in range(40):
        c.picture(frame, i * 3, i / 10, "top")
        c.look(frame, POCKETS, 5.0 if i == 0 else 0.05)
    assert line(c.report(), "speed")["level"] == "green"


def test_it_ends_after_ten_seconds_but_waits_for_enough_looks_on_a_slow_computer():
    c = SetupCheck(live=False, settings=desk_config.DEFAULTS)
    frame = np.full((90, 160, 3), CLOTH, np.uint8)
    assert not c.done(9.9, 5) and c.done(10, 5)
    assert not c.done(2, 12)  # ten seconds have passed on the clock, but nothing was looked at
    for i in range(8):
        c.picture(frame, i, i / 10, "top")
        c.look(frame, POCKETS, 0.4)
    assert c.done(2, 12)
    assert SetupCheck(live=True, settings=desk_config.DEFAULTS).done(3, 30)  # never longer than this


def test_720p_is_enough():
    """On validation stills shrunk to 960 wide the detector found the same balls as at full size."""
    assert line(watch(size=(1280, 720)), "picture")["level"] == "green"
