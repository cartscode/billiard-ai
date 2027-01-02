"""One fixed camera above the table: are people looked for, is the shooter found from the stroke, and why not."""

import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import arena_capture
from desk_config import DEFAULTS
from shotlog import server
from shotlog.shirts import Named, Shirts, look, usable
from shotlog.shooter import Shooter, find_people
from test_shotlog_players import BLUE, FRAME, RED, Fixed, person

A, B, UNSURE = [0.05, 0.95, 0], [0.05, 0, 0.95], [0.5, 0.25, 0.25]
TUNING = dict(jersey=0.65, stance=0.5)
W = {"X-Shotlog": "1"}
BASE = "http://127.0.0.1:5030"


class NoWait(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


# ---------------------------------------------------------------- 1. the route from a source to the person networks


@pytest.fixture
def route(tmp_path, monkeypatch):
    """Start a source through the API and count how often people are looked for. Only the networks are replaced."""
    from simulation import SPREAD, Scene, Source

    calls = []

    class Film(Source):
        def __init__(self, *a):
            import random

            self.scene, self.start, self.now, self.rng = Scene(SPREAD, [], 3), 0, 0, random.Random(1)
            self.fps = 30
            self.failed, self.n = None, 0
            self.begun = time.monotonic()

        @property
        def last(self):  # a live camera
            self.n += 1
            if self.n > 40:
                raise EOFError
            return self.n, time.monotonic(), self.picture()

    monkeypatch.setattr(arena_capture, "networks", lambda: None)
    monkeypatch.setattr(arena_capture, "YOLO", lambda path: str(path))
    monkeypatch.setattr(arena_capture, "Detector", lambda **k: Film())
    monkeypatch.setattr(arena_capture, "Clip", Film)
    monkeypatch.setattr(arena_capture, "Camera", Film)
    monkeypatch.setattr("shotlog.live.find_people", lambda frame, t, **k: calls.append(k["stance"]) or [dict(box=[10, 10, 90, 200], aim=0)])
    (tmp_path / "v").mkdir()
    for name in ("a.mp4", "b.mp4"):
        (tmp_path / "v" / name).write_bytes(b"")
    app = server.create(tmp_path / "d", videos=tmp_path / "v")
    web = app.test_client()
    send = lambda path, **d: web.post("/api/v1" + path, json=d, headers=W, base_url=BASE)
    send("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")])

    def go(**d):
        calls.clear()
        r = send("/capture", **(dict(phase="playing", sources=["a.mp4"], fast=True) | d))
        if r.status_code == 200:
            for _ in range(600):
                if not app.live.running:
                    break
                time.sleep(0.02)
        return r, len(calls)

    go.app, go.calls = app, calls
    yield go
    app.live.stop()
    app.book.close()


@pytest.mark.parametrize("phase", ["setup", "playing"])
@pytest.mark.parametrize("source", [dict(), dict(sources=["0"], live=True), dict(settings=dict(angles="auto"))])
def test_one_camera_above_the_table_looks_for_people(route, phase, source):
    """The field failure: the page asked for "auto", and a recording then never reached the person networks."""
    r, looks = route(phase=phase, **source)
    assert r.status_code == 200 and looks > 5
    assert route.app.live.shooter.stages["looks"] == looks and route.app.live.shooter.stages["people"] == looks


@pytest.mark.parametrize("choice, model", [(dict(), "arena-stance.pt"), (dict(layout="angled"), "arena-stance-side.pt"),
                                           (dict(layout="two", sources=["a.mp4", "b.mp4"]), "arena-stance-side.pt")])
def test_each_camera_place_gets_the_player_model_that_was_better_there(route, choice, model):
    """The retrained model is better from the side. On overhead pictures it was not, so those keep the earlier one."""
    r, looks = route(**choice)
    assert r.status_code == 200 and looks and {Path(c).name for c in route.calls} == {model}


def test_a_switched_program_looks_for_people_only_in_the_side_view(route):
    r, looks = route(layout="switched")
    assert r.status_code == 200 and looks == 0
    assert route.app.live.state()["diagnostics"]["advice"].startswith("People were never looked for")


@pytest.mark.parametrize("wrong", [dict(layout="two"), dict(layout="overhead", sources=["a.mp4", "b.mp4"]), dict(layout="switched", sources=["a.mp4", "b.mp4"]),
                                   dict(layout="sideways")])
def test_the_camera_layout_must_fit_the_sources(route, wrong):
    r, _ = route(**wrong)
    assert r.status_code == 400


def test_slow_recordings_look_at_people_in_every_picture(route):
    _, looks = route(settings=dict(fps=5))
    assert looks >= 14


# ---------------------------------------------------------------- 2. what the networks report


class Net:
    def __init__(self, rows):
        import torch

        self.data = torch.tensor(rows, dtype=torch.float32).reshape(-1, 6)

    def predict(self, frame, conf=0, **k):
        import types

        rows = self.data[self.data[:, 4] >= conf]
        return [types.SimpleNamespace(boxes=types.SimpleNamespace(data=rows, xyxy=rows[:, :4], conf=rows[:, 4]))]


def test_staff_cannot_reenter_through_the_general_person_model():
    stance = Net([[100, 100, 200, 300, .93, 2], [500, 100, 600, 300, .4, 2]])
    general = Net([[105, 100, 200, 300, .95, 0], [170, 100, 270, 300, .92, 0],
                   [500, 100, 600, 300, .95, 0]])
    people = find_people(FRAME, 0, stance, "cpu", general, TUNING)
    assert [p.get("reject") for p in people[2:]] == ["staff overlap", None, None]


def test_every_rejected_box_has_a_reason():
    stance = Net([[100, 100, 200, 300, 0.9, 1], [300, 100, 400, 300, 0.8, 2], [5, 5, 9, 9, 0.9, 0]])
    general = Net([[102, 100, 200, 300, 0.9, 0], [500, 100, 600, 300, 0.7, 0], [700, 100, 800, 300, 0.2, 0]])
    found = find_people(FRAME, 0, stance, "cpu", general, TUNING)
    assert [(p["box"][0], p.get("reject")) for p in found] == [
        (100, None), (300, "staff"), (5, "too small"), (102, "same person"), (500, None), (700, "too uncertain")]


# ---------------------------------------------------------------- 3. the shooter from one camera above the table


def overhead(rows, table, until=3.0, step=0.1, stroke=None, start=None):
    """rows(t) -> [(box, aim)] in a 640 x 400 picture."""
    s = Shooter(Fixed(table), lambda frame, t, **k: [dict(box=list(b), aim=a) for b, a in rows(t)], layout="overhead")
    tracks, t = object(), 0.0
    while t <= until + 1e-6:
        s(FRAME, None, tracks, round(t, 3), "cpu", None, TUNING)
        t += step
    return s.decide(until if start is None else start, stroke)


NEAR, FAR = (290, 290, 370, 400), (20, 20, 90, 120)  # below the cue ball, and in the far corner
UP = dict(cue=(0.5, 0.6), to=(0.5, 0.4))  # the cue ball is hit away from NEAR
TABLE = {290: A, 20: B, 300: B}


def test_the_player_behind_the_stroke_is_the_shooter_without_any_posture():
    call = overhead(lambda t: [(NEAR, 0), (FAR, 0)], TABLE, stroke=UP)
    assert call["shirt"] == 0 and call["line"] and call["score"] > 0.6


def test_a_player_in_front_of_the_stroke_is_not_the_shooter():
    call = overhead(lambda t: [(NEAR, 0)], TABLE, stroke=dict(cue=(0.5, 0.6), to=(0.5, 0.8)))
    assert call["shirt"] is None and call["code"] == "nobody_at_cue"


def test_posture_that_the_stroke_contradicts_stays_open():
    call = overhead(lambda t: [(NEAR, 0), (FAR, 0.9)], TABLE, stroke=UP)
    assert call["shirt"] is None and call["code"] == "conflict" and call["lean"] == 0


def test_the_nearer_of_two_players_on_the_line_wins():
    behind = (300, 395, 370, 400)
    call = overhead(lambda t: [((290, 250, 370, 330), 0), (behind, 0)], TABLE, stroke=UP)
    assert call["shirt"] == 0


def test_who_aimed_and_stepped_back_does_not_get_the_next_stroke():
    """Ana lines up and walks off. Ben then plays the stroke."""
    rows = lambda t: [(NEAR if t < 1.5 else FAR, 0)] + ([((300, 280, 380, 400), 0)] if t > 1.8 else [])
    call = overhead(rows, {290: A, 20: A, 300: B}, until=4, stroke=UP)
    assert call["shirt"] == 1


def test_a_player_hidden_just_before_the_stroke_is_still_known():
    call = overhead(lambda t: [(NEAR, 0)] if t < 2.4 else [], TABLE, stroke=UP)
    assert call["shirt"] == 0


def test_nobody_in_the_picture_is_said_plainly():
    call = overhead(lambda t: [], TABLE, stroke=UP)
    assert call["shirt"] is None and call["code"] == "nobody" and "visible" in call["why"]


def test_recognition_that_never_ran_is_not_called_an_empty_picture():
    call = Shooter(Fixed({}), lambda *a, **k: [], layout="overhead").decide(3)
    assert call["code"] == "not_run" and "did not run" in call["why"]


@pytest.mark.parametrize("step", [0.05, 0.1, 0.2, 0.4])
def test_the_answer_does_not_depend_on_the_picture_rate(step):
    assert overhead(lambda t: [(NEAR, 0), (FAR, 0)], TABLE, step=step, stroke=UP)["shirt"] == 0


def test_evidence_from_before_the_last_shot_ended_does_not_count():
    s = Shooter(Fixed(TABLE), lambda frame, t, **k: [dict(box=list(NEAR), aim=0.9)] if t < 2 else [], layout="overhead")
    for k in range(31):
        s(FRAME, None, None, k / 10, "cpu", None, TUNING)
    assert s.decide(3.0, UP)["shirt"] == 0
    s.floor = 2.2
    assert s.decide(3.0, UP)["shirt"] is None


def test_a_long_shot_keeps_the_evidence_from_before_it():
    s = Shooter(Fixed(TABLE), lambda frame, t, **k: [dict(box=list(NEAR if t < 3 else FAR), aim=0)], layout="overhead")
    for k in range(600):
        s(FRAME, None, None, k / 10, "cpu", None, TUNING)
        if k == 30:
            s.hold(3.0)
    assert s.decide(3.0, UP)["shirt"] == 0


# ---------------------------------------------------------------- 4. shirts


def test_a_shirt_seen_from_above_is_taken_from_the_middle_of_the_person():
    frame = np.full((400, 640, 3), 60, np.uint8)
    frame[150:250, 250:350] = RED  # shoulders, lying across the picture
    flat = look(frame, (200, 140, 400, 260), "overhead")
    assert np.linalg.norm(flat - look(person(RED), (100, 60, 200, 300))) < 0.4


@pytest.mark.parametrize("change, why", [(lambda f: f * 0, "too dark"), (lambda f: f * 0 + 255, "glare")])
def test_useless_pictures_are_not_learned(change, why):
    frame = person(RED, seed=3)
    assert usable(frame, (100, 60, 200, 300)) == ""
    assert usable(change(frame).astype(np.uint8), (100, 60, 200, 300)) == why
    assert usable(frame, (100, 60, 106, 70)) == "too small"


def test_a_walking_person_is_not_learned():
    s = Shooter(Shirts(2), lambda frame, t, **k: [dict(box=[100 + int(400 * t), 60, 200 + int(400 * t), 300], aim=0)], layout="two")
    s(person(RED), None, None, 0, "cpu", None, TUNING)
    s.teach(0, 0)
    for k in range(1, 8):
        s(person(RED), None, None, k / 5, "cpu", None, TUNING)
    assert s.shirts.counts()[0] == 1


def test_a_person_who_left_is_no_longer_followed():
    s = Shooter(Shirts(2), lambda frame, t, **k: [dict(box=[100, 60, 200, 300], aim=0)] if t < 0.5 else [], layout="two")
    s(person(RED), None, None, 0, "cpu", None, TUNING)
    s.teach(0, 0)
    for k in range(1, 30):
        s(person(RED), None, None, k / 10, "cpu", None, TUNING)
    assert s.following == {}


def test_only_the_approved_weights_are_used_and_only_unchanged(tmp_path):
    import hashlib, json

    weights, choice = tmp_path / "new.pt", tmp_path / "player_model.json"
    weights.write_bytes(b"weights")
    assert server.player_model(choice) is None
    choice.write_text(json.dumps(dict(weights=str(weights), sha256=hashlib.sha256(b"weights").hexdigest())))
    app = server.create(tmp_path / "d", videos=tmp_path, model=choice)
    assert app.live.weights() == str(weights)
    weights.write_bytes(b"changed")
    assert app.live.weights() is None
    app.book.close()


def test_a_shirt_is_learned_again_in_another_place():
    shirts = Shirts(2)
    row = look(person(RED), (100, 60, 200, 300))
    for _ in range(40):
        shirts.teach(0, row, "left")
    assert shirts.counts()[0] == 24
    for _ in range(40):
        shirts.teach(0, row, "right")
    assert shirts.counts()[0] == 48 and shirts.places()[0] == 2


def test_the_readiness_check_finds_shirts_that_get_mixed_up():
    def shirts(*colors):
        s = Shirts(len(colors))
        for i, c in enumerate(colors):
            for n in range(12):
                s.teach(i, look(person(c, 0.85 + 0.02 * n, n), (100, 60, 200, 300)), n % 3)
        return s.check()

    good, bad = shirts(RED, BLUE), shirts(RED, (45, 45, 190))
    assert good["ready"] and good["right"] == [100, 100]
    assert not bad["ready"] and bad["warnings"]


def test_shirts_taught_from_another_angle_are_not_used():
    shirts = Shirts(2, "two")
    for i, c in enumerate((RED, BLUE)):
        for n in range(6):
            shirts.teach(i, look(person(c, 1, n), (100, 60, 200, 300)))
    assert shirts.ready()
    shirts.view = "overhead"
    assert not shirts.ready()


@pytest.mark.parametrize("names, color, right", [(["red", "blue"], RED, 1), (["red", "blue"], BLUE, 2), (["black", "white"], (225, 225, 225), 2),
                                                 (["red", "blue"], (60, 150, 40), 0), (["yellow", "lime"], (40, 200, 215), 1), (["yellow", "lime"], (45, 215, 150), 2)])
def test_colour_names_choose_between_the_shirts_of_this_match(names, color, right):
    votes = Named(names).votes(person(color), (100, 60, 200, 300))
    assert int(np.argmax(votes)) == right and max(votes) >= 0.65
