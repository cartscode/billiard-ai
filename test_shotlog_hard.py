"""Difficult recognition: parts of a shirt, screens, the referee, crossed and hidden people. All pictures are drawn."""

import cv2
import numpy as np
import pytest

from shotlog.lag import LagWatch, closer
from shotlog.officials import Officials, gloves
from shotlog.shirts import FIX, Shirts, look
from shotlog.shooter import Shooter
from shotlog.zones import Areas, Screens, Zones, clean, moved

RED, BLUE, BLACK, GREEN, WHITE = (45, 45, 205), (205, 95, 35), (25, 25, 25), (60, 150, 40), (235, 235, 235)
CLOTH = (150, 90, 20)
W, H = 960, 540
TABLE = [(x, y) for y in (0.25, 0.75) for x in (0.2, 0.5, 0.8)]
STROKE = dict(cue=(0.5, 0.5), to=(0.7, 0.5))
AT_CUE, WAITING = (330, 210, 430, 330), (40, 400, 140, 520)  # behind the cue ball, and in a corner


def floor(seed=1):
    frame = np.random.default_rng(seed).integers(40, 60, (H, W, 3), np.uint8)
    cv2.rectangle(frame, (int(0.2 * W), int(0.25 * H)), (int(0.8 * W), int(0.75 * H)), CLOTH, -1)
    return frame


def body(frame, box, color, light=1.0):
    l, t, r, b = map(int, box)
    paint = tuple(int(min(255, c * light)) for c in color)
    cv2.rectangle(frame, (l, t), (r, b), paint, -1)
    cv2.circle(frame, ((l + r) // 2, (t + b) // 2), 9, (120, 150, 190), -1)


def shirts(*colors, staff=()):
    s = Shirts(len(colors), "overhead")
    for who, color in [*enumerate(colors), *((None, c) for c in staff)]:
        for n in range(8):
            frame = floor(n)
            body(frame, AT_CUE, color, 0.85 + 0.04 * n)
            s.teach(who, look(frame, AT_CUE, "overhead"), n % 2)
    return s


class Scene:
    """People as [(name, box, color, aim)] over time, looked at ten times a second."""

    def __init__(self, reader, layout="overhead"):
        self.now = []
        self.s = Shooter(reader, lambda frame, t, **_: [dict(box=list(b), aim=a) for _, b, _, a in self.now], ["A", "B"][: reader.count], layout)
        self.t = 0.0

    def go(self, seconds, *people, draw=None):
        self.now = [(*p, 0.0)[:4] for p in people]
        for _ in range(round(seconds * 10)):
            frame = floor(int(self.t * 10))
            for name, box, color, _ in self.now:
                body(frame, box, color)
            if draw:
                draw(frame)
            self.s(frame, None, None, self.t, "cpu", None, dict(jersey=0.65, stance=0.5))
            self.t = round(self.t + 0.1, 2)
        return self

    def shot(self, stroke=STROKE):
        self.s.hold(self.t)
        return self.s.decide(self.t, stroke)


# ---------------------------------------------------------------- parts of a shirt


@pytest.mark.parametrize("who", [0, 1])
def test_a_sleeve_and_a_shoulder_are_enough(who):
    """Most of the player is hidden behind the lamp. Only a strip of the shirt is left."""
    reader, color = shirts(RED, BLUE), (RED, BLUE)[who]
    frame = floor()
    body(frame, AT_CUE, color)
    cv2.rectangle(frame, (355, 210), (430, 330), (70, 75, 78), -1)  # something grey in front
    votes = reader.votes(frame, AT_CUE)
    assert np.argmax(votes) == who + 1 and 0.65 <= votes[who + 1] <= 0.85  # sure enough, but never as sure as a whole shirt


def test_a_small_coloured_spot_proves_nothing():
    reader, frame = shirts(RED, BLUE), floor()
    body(frame, AT_CUE, (70, 75, 78))
    cv2.rectangle(frame, (335, 215), (350, 228), RED, -1)
    assert max(reader.votes(frame, AT_CUE)[1:]) < 0.65


def test_two_colours_in_one_box_name_nobody():
    reader, frame = shirts(RED, BLUE), floor()
    body(frame, AT_CUE, (70, 75, 78))
    cv2.rectangle(frame, (330, 210), (355, 330), RED, -1)
    cv2.rectangle(frame, (405, 210), (430, 330), BLUE, -1)
    assert max(reader.votes(frame, AT_CUE)[1:]) < 0.65


@pytest.mark.parametrize("front", [BLUE, BLACK])
@pytest.mark.parametrize("part", [0.5, 0.65, 0.8, 0.9])
def test_a_covered_player_does_not_get_the_name_of_the_one_in_front(part, front):
    l, t, r, b = AT_CUE
    aside = round((r - l) * (1 - part))
    scene = Scene(shirts(RED, BLUE, staff=[BLACK])).go(2, ("A", AT_CUE, RED), ("other", (l + aside, t, r + aside, b), front))
    hidden = next(p for p in scene.s.people if p["track"] == 0)
    assert hidden["shirt"] in (0, None) and hidden["votes"][2] < 0.65
    if part <= 0.65:
        assert hidden["shirt"] == 0  # what is left of the shirt is enough


def test_seen_from_the_side_the_one_in_front_keeps_the_whole_shirt():
    behind, front = (330, 150, 430, 390), (350, 160, 450, 420)
    scene = Scene(shirts(RED, BLUE), "two").go(2, ("A", behind, RED), ("B", front, BLUE))
    assert max(next(p for p in scene.s.people if p["track"] == 1)["votes"]) > 0.9


def test_the_cloth_is_not_a_shirt():
    """A grey player leans over blue cloth, and the other player wears blue-ish: the cloth must not name them."""
    scene = Scene(shirts(RED, GREEN))
    scene.s.rack_table(dict(t=0, balls=[], moving=False, table=TABLE))
    scene.go(1, ("x", AT_CUE, (70, 75, 78)))
    assert scene.s.cloth and scene.shot()["shirt"] is None


# ---------------------------------------------------------------- screens

LED = [dict(kind="screen", points=[[0, 0], [0.3, 0], [0.3, 0.4], [0, 0.4]])]
FIGURE = (60, 40, 180, 180)


def test_a_figure_on_a_screen_is_nobody():
    scene = Scene(shirts(RED, BLUE))
    scene.s.find_areas = lambda shape: Areas(LED)
    scene.go(3, ("figure", FIGURE, RED, 0.9), ("player", AT_CUE, BLUE))
    assert [p["reject"] for p in scene.s.rejected] == ["screen"] and scene.shot(STROKE)["shirt"] == 1


def test_without_the_area_the_figure_would_have_been_taken_for_a_player():
    """The control: this is what the area prevents."""
    scene = Scene(shirts(RED, BLUE), "two").go(3, ("figure", FIGURE, RED, 0.9))
    assert scene.shot(None)["shirt"] == 0


def test_a_real_player_in_front_of_a_screen_is_not_thrown_away():
    scene = Scene(shirts(RED, BLUE))
    scene.s.find_areas = lambda shape: Areas(LED)
    for x in range(400, 90, -25):  # walks from the table to the front of the screen
        scene.go(0.1, ("player", (x, 60, x + 100, 180), RED))
    assert len(scene.s.people) == 1 and scene.s.people[0]["crop"] == "screen"


def test_the_screen_pixels_do_not_count_for_a_shirt():
    """Half of the player stands in front of a red screen. Only the blue half may be read."""
    scene = Scene(shirts(RED, BLUE))
    scene.s.find_areas = lambda shape: Areas([dict(kind="screen", points=[[0, 0], [0.38, 0], [0.38, 1], [0, 1]])])
    scene.go(1.5, ("player", AT_CUE, BLUE), draw=lambda f: cv2.rectangle(f, (300, 200), (int(0.38 * W), 340), RED, -1))
    assert scene.s.people[0]["shirt"] == 1


def test_areas_are_checked_and_kept_per_view(tmp_path):
    z = Zones(tmp_path / "z.json")
    key = z.key("cam", "overhead", "people", (1080, 1920))
    assert z.put(key, LED, TABLE)["version"] == 1 and z.put(key, LED, TABLE)["version"] == 2
    again = Zones(tmp_path / "z.json")
    assert again.get(key)["rows"][0]["kind"] == "screen" and again.get("other")["rows"] == []
    for bad in ([dict(kind="tv", points=LED[0]["points"])], [dict(kind="screen", points=[[0, 0], [1, 1]])], [dict(kind="screen", points=[[0, 0], [2, 0], [1, 1]])], "x"):
        with pytest.raises(ValueError):
            clean(bad)
    assert Areas(LED).outside([0.5, 0.5, 0.52, 0.52]) and not Areas(LED).outside([0.1, 0.1, 0.12, 0.12])


def test_a_moved_camera_is_noticed():
    assert moved(TABLE, TABLE) is False and moved(TABLE, []) is None
    assert moved(TABLE, [(x * 0.9 + 0.08, y) for x, y in TABLE]) is True


def test_a_moved_camera_stops_learning_by_itself():
    scene = Scene(Shirts(2, "overhead"))
    scene.go(0.3, ("player", AT_CUE, RED))
    scene.s.teach(scene.s.people[0]["track"], 0)
    scene.s.unsure = True
    scene.go(3, ("player", AT_CUE, RED))
    assert scene.s.shirts.counts() == [1, 0]


def test_a_bright_changing_screen_and_a_poster_are_proposed_but_not_the_table():
    find, rng = Screens(), np.random.default_rng(3)
    poster = [0.8, 0.02, 0.9, 0.22]
    for k in range(120):
        frame = floor(k)
        cv2.rectangle(frame, (40, 20), (240, 110), tuple(int(v) for v in rng.integers(90, 255, 3)), -1)
        find.update(frame, k * 0.25, [(1, poster), (2, [0.4 + 0.01 * (k % 3), 0.4, 0.5, 0.6])], TABLE)
    kinds = sorted(p["kind"] for p in find.found)
    screen = next(p for p in find.found if p["kind"] == "screen")
    xs, ys = zip(*screen["points"])
    assert kinds == ["poster", "screen"]
    assert abs(min(xs) - 40 / W) < 0.03 and abs(max(xs) - 240 / W) < 0.03 and abs(max(ys) - 110 / H) < 0.04


# ---------------------------------------------------------------- the referee


def work(officials, seconds, start=0.0, person=(0.6, 0.4, 0.75, 0.6), step=0.02, **more):
    """Balls are carried around inside this person's reach."""
    for k in range(round(seconds * 10)):
        balls = [(n, 0.65 + step * ((k + n) % 3), 0.5) for n in range(1, 5)]
        officials.table(dict(t=start + k / 10, balls=balls, moving=False) | more, [(7, list(person)), (8, [0.1, 0.1, 0.2, 0.3])])


def dressed(color):
    frame = floor()
    body(frame, AT_CUE, color)
    return look(frame, AT_CUE, "overhead")


@pytest.mark.parametrize("color, hands, handles, likely", [
    (BLACK, 1, True, True),  # the usual referee
    (BLACK, 0, True, True),  # without gloves
    (BLACK, 0, False, False),  # a player in a black shirt
    (BLACK, 1, False, False),  # black with a glove, but only plays
    (RED, 0, True, False),  # a player who helps with the rack
    (RED, 1, False, False),  # a player with a white glove
])
def test_only_clothes_and_actions_together_make_a_likely_referee(color, hands, handles, likely):
    o = Officials()
    for _ in range(20):
        o.person(7, dressed(color), hands)
    if handles:
        work(o, 5)
    assert o.of(7)[0] is likely and o.of(8)[0] is False


def test_balls_that_roll_in_a_stroke_are_not_handled_by_anybody():
    o = Officials()
    for _ in range(20):
        o.person(7, dressed(BLACK), 1)
    work(o, 5, moving=True)
    assert o.of(7) == (False, ["dark clothes", "white gloves"])


def test_balls_carried_to_the_rack_count_although_they_move():
    o = Officials()
    for _ in range(20):
        o.person(7, dressed(BLACK), 1)
    work(o, 5, moving=True, racking=True)
    assert o.of(7)[0] is True


def test_whoever_took_a_shot_is_not_proposed():
    o = Officials()
    for _ in range(20):
        o.person(7, dressed(BLACK), 1)
    work(o, 5)
    o.played(7)
    assert o.of(7)[0] is False


def test_white_gloves_are_seen_and_a_white_shirt_is_not_a_glove():
    frame = floor()
    body(frame, AT_CUE, BLACK)
    assert gloves(frame, AT_CUE) == 0
    for x in (336, 412):
        cv2.rectangle(frame, (x, 300), (x + 12, 316), WHITE, -1)
    assert gloves(frame, AT_CUE) == 2
    body(frame, AT_CUE, WHITE)
    assert gloves(frame, AT_CUE) == 0


def test_not_a_player_counts_at_once_and_for_more_than_one_person():
    scene = Scene(shirts(RED, BLUE)).go(1, ("ref", AT_CUE, BLACK), ("second", WAITING, BLACK))
    for p in list(scene.s.people):
        scene.s.teach(p["track"], None)
    scene.go(0.2, ("ref", AT_CUE, BLACK), ("second", WAITING, BLACK))
    assert scene.s.people == [] and [p["reject"] for p in scene.s.rejected] == ["not a player"] * 2


def test_a_referee_in_the_colour_of_a_player_never_becomes_that_player():
    scene = Scene(shirts(BLACK, BLUE)).go(1, ("ref", AT_CUE, BLACK))
    scene.s.teach(scene.s.people[0]["track"], None)
    scene.go(3, ("ref", AT_CUE, BLACK))
    assert scene.shot()["shirt"] is None


def test_a_fan_in_a_players_colour_only_counts_as_a_doubt_when_out_of_sight():
    fan, player = ("fan", WAITING, BLUE), ("Ben", AT_CUE, BLUE)
    scene = Scene(shirts(RED, BLUE)).go(1, fan)
    scene.s.teach(scene.s.people[0]["track"], None)
    scene.go(3, fan)
    assert scene.go(3, fan, player).shot()["shirt"] == 1  # the fan is followed and left out, so this is Ben
    scene.go(2.5)  # both are gone for a while: from now on it could be either of them
    assert scene.go(3, player).shot()["shirt"] is None


def test_a_black_player_and_a_black_referee_are_not_guessed_apart():
    r = Scene(shirts(BLACK, BLUE, staff=(BLACK,))).go(3, ("someone", AT_CUE, BLACK)).shot()
    assert r["shirt"] is None and r["guess"] is None


# ---------------------------------------------------------------- hidden, crossed, gone

GREY = (70, 75, 78)


def test_an_earlier_clear_shirt_is_only_a_guess():
    scene = Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED)).go(4, ("p", AT_CUE, GREY))
    r = scene.shot()
    assert r["shirt"] is None and r["guess"]["shirt"] == 0 and r["guess"]["source"] == "shirt history" and "before" in r["guess"]["why"]
    assert 0 < r["guess"]["support"] < 0.9


def test_a_player_hidden_at_the_stroke_is_guessed_for_a_short_time_only():
    r = Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED)).go(3.2).shot()
    assert r["shirt"] is None and r["guess"]["shirt"] == 0 and r["guess"]["source"] == "motion"
    assert Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED)).go(5).shot().get("guess") is None


def test_no_guess_after_two_people_crossed():
    """They meet at the ball, and afterwards one of them stays with an unreadable shirt."""
    near = tuple(v + 20 for v in AT_CUE)
    scene = Scene(shirts(RED, BLUE)).go(2, ("a", AT_CUE, RED), ("b", WAITING, BLUE))
    scene.go(0.6, ("a", AT_CUE, GREY), ("b", near, GREY)).go(3.2, ("a", AT_CUE, GREY))
    r = scene.shot()
    assert r["shirt"] is None and r["guess"] is None


def test_no_guess_across_a_cut_and_none_from_before_the_rack():
    scene = Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED))
    scene.s.cut()
    assert scene.go(3.2, ("p", AT_CUE, GREY)).shot()["guess"] is None
    scene = Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED))
    scene.s.floor = scene.t
    assert scene.go(3.2, ("p", AT_CUE, GREY)).shot()["guess"] is None


def test_somebody_who_walked_away_is_not_guessed():
    scene = Scene(shirts(RED, BLUE)).go(3, ("p", AT_CUE, RED))
    for x in range(330, 40, -30):
        scene.go(0.1, ("p", (x, 400, x + 100, 520), RED))
    assert scene.go(2.5, ("p", WAITING, RED)).shot()["guess"] is None


def test_what_the_operator_said_holds_until_that_person_crosses_another():
    scene = Scene(shirts(RED, BLUE)).go(1, ("p", AT_CUE, GREY))
    scene.s.teach(scene.s.people[0]["track"], 1)
    scene.s.shirts.rows, scene.s.shirts.spots, scene.s.following = shirts(RED, BLUE).rows, {}, {}
    scene.go(3, ("p", AT_CUE, GREY))
    assert scene.shot()["shirt"] == 1
    scene.go(0.5, ("p", AT_CUE, GREY), ("q", tuple(v + 20 for v in AT_CUE), GREY)).go(3.5, ("p", AT_CUE, GREY))
    assert scene.shot()["shirt"] is None


def test_an_angled_camera_also_uses_the_line_of_the_stroke():
    s = Shirts(2, "angled")
    for who, color in enumerate((RED, BLUE)):
        for n in range(8):
            frame = floor(n)
            body(frame, AT_CUE, color, 0.85 + 0.04 * n)
            s.teach(who, look(frame, AT_CUE, "angled"), n % 2)
    r = Scene(s, "angled").go(3, ("a", AT_CUE, RED), ("b", WAITING, BLUE)).shot()
    assert r["shirt"] == 0 and r["line"]


# ---------------------------------------------------------------- shirts that come from corrections


def test_a_corrected_sample_can_be_taken_back():
    s, row = shirts(RED, BLUE), dressed(RED)
    before = len(s.rows[0])
    s.add("one", 0, row), s.add("one", 0, row)
    assert len(s.rows[0]) == before + 1 and s.places()[0] == 2  # it does not count as another place
    assert Shirts.load(s.dump()).spots[0][-1] == FIX + "one"
    s.withdraw("one")
    assert len(s.rows[0]) == before


def test_the_picture_of_the_other_player_does_not_fit():
    s = shirts(RED, BLUE)
    assert s.fits(0, dressed(RED)) is True and s.fits(0, dressed(BLUE)) is False and s.fits(1, dressed(GREEN)) is False
    assert Shirts(2).fits(0, dressed(RED)) is None


# ---------------------------------------------------------------- the lag


def lag(runs, seconds=14, rules=None):
    """runs: [(lane, start second, where it turns, where it stops, drift)] on a table that lies across the picture."""
    watch, out = LagWatch(rules), None
    for k in range(int(seconds * 10)):
        t, balls = k / 10, []
        for lane, start, turn, stop, drift in runs:
            up, down = 2.0, 2.5
            part = min(1, max(0, (t - start) / up))
            along = 0.2 + (turn - 0.2) * part
            if t > start + up:
                along = turn + (stop - turn) * min(1, (t - start - up) / down)
            balls.append((0, 0.2 + 0.6 * along, 0.25 + 0.5 * (lane + drift * part)))
        out = watch.update(dict(t=t, balls=balls, table=TABLE, ready=True, moving=False), 9 / 16) or out
    return out


def test_the_ball_nearer_the_head_rail_is_suggested():
    r = lag([(0.3, 1, 0.97, 0.10, 0), (0.7, 2.5, 0.97, 0.05, 0)])
    assert r["best"] == 1 and [x["lane"] for x in r["runs"]] == [0, 1] and r["runs"][1]["started"] > r["runs"][0]["started"]


def test_a_close_or_faulty_lag_is_left_to_the_operator():
    assert lag([(0.3, 1, 0.97, 0.10, 0), (0.7, 1, 0.97, 0.105, 0)])["best"] is None
    r = lag([(0.3, 1, 0.97, 0.05, 0.3), (0.7, 1, 0.97, 0.10, 0)])
    assert r["best"] == 1 and "middle" in r["runs"][0]["wrong"][0]
    assert closer(dict(wrong=["x"], rest=0), dict(wrong=["y"], rest=0))["best"] is None


def test_one_ball_alone_or_a_warm_up_stroke_is_no_lag():
    assert lag([(0.3, 1, 0.97, 0.10, 0)]) is None
    assert lag([(0.3, 1, 0.6, 0.4, 0), (0.7, 1, 0.5, 0.3, 0)]) is None
