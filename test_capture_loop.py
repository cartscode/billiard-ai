"""Run the real capture loop on a synthetic table, with the neural networks replaced."""

import threading
import types

import cv2
import numpy as np
import pytest

import arena_capture
import matchdesk as desk
from desk_config import DEFAULTS

NAMES = [f"{n}_ball" for n in range(1, 10)] + ["cue_ball", "pocket"]


class Boxes:
    def __init__(self, rows):
        self.xyxyn = np.array([r[1] for r in rows], float).reshape(-1, 4)
        self.conf = np.array([r[2] for r in rows], float)
        self.cls = np.array([NAMES.index(r[0]) for r in rows])


def ball(name, x, y, conf=0.9, w=0.015, h=0.027):
    return name, (x - w / 2, y - h / 2, x + w / 2, y + h / 2), conf


def picture(kind):
    """A frame that scripts.view_check reads as the overhead or the end-rail camera."""
    frame = np.full((180, 320, 3), 60, np.uint8)
    frame[:, 60:260] = 140
    if kind == "side":
        frame[:, 60:110] = frame[:, 210:260] = 60
    return frame


class NoWait(threading.Event):
    """The loop paces itself to real time through stop.wait."""

    def wait(self, timeout=None):
        return self.is_set()


@pytest.fixture
def loop(monkeypatch):
    """Returns play(scene, views=None, **config) -> (recorded events, detector confidences)."""

    def play(scene, samples=70, views=lambda i: "top", settings=None, unsure=None, fps=10, side_ends=None, start=0,
             **config):
        asked, events = [], []

        class Table:
            names = dict(enumerate(NAMES))
            device = "cpu"

            def __init__(self, *a, **k):
                pass

            def predict(self, frame, conf=None):
                asked.append(conf)
                rows = [ball("pocket", x, y, 0.95, 0.035, 0.062)
                        for x in (0.18, 0.5, 0.82) for y in (0.2, 0.8)]
                return types.SimpleNamespace(boxes=Boxes(rows + scene(clock["i"])), unsure=unsure or {})

        clock = dict(i=-1)

        class Film:
            def __init__(self, path, *a):
                self.side = path == "side"

            def sample(self, t):
                if self.side:
                    if clock["i"] >= side_ends:
                        raise EOFError
                    return clock["i"], t, picture("side")
                clock["i"] += 1
                if clock["i"] >= samples:
                    raise EOFError
                return clock["i"], t, picture(views(clock["i"]))

            def close(self):
                pass

        monkeypatch.setattr(arena_capture, "Detector", Table)
        play.networks = []
        monkeypatch.setattr(arena_capture, "YOLO", play.networks.append)
        monkeypatch.setattr(arena_capture, "Jerseys", lambda *a: None)
        Film.fps = fps
        monkeypatch.setattr(arena_capture, "Clip", Film)
        play.classified = False

        def classify(*a):
            play.classified = True
            return [], None

        monkeypatch.setattr(arena_capture, "classify", classify)
        config = dict(live=False, sources=["film"] + ["side"] * bool(side_ends), start=start, phase="playing",
                      settings=DEFAULTS | (settings or {}), **config)
        run = lambda: arena_capture.run(config, NoWait(), lambda *a, **k: None, events.append)
        if config.get("diagnostic"):  # ends by itself before the film does
            run()
        else:
            with pytest.raises(EOFError):
                run()
        play.config = config
        play.metrics = config["metrics"]
        return events, asked

    return play


def rolling(i):
    return ball("cue_ball", 0.3 + min(max(i - 10, 0), 10) * 0.02, 0.5)


def test_ball_confidence_slider_reaches_the_detector(loop):
    assert set(loop(lambda i: [rolling(i)], settings=dict(confidence=0.2))[1]) == {0.2}


def test_finished_shot_is_recorded_with_its_pot(loop):
    def scene(i):
        return [rolling(i)] + ([ball("3_ball", 0.7, 0.65)] if i < 14 else [])[:1] + (
            [ball("3_ball", 0.82, 0.8)] if i >= 14 else []
        )

    events, _ = loop(scene)
    assert [e.get("entry") for e in events] == [None, "3_ball", None]
    assert events[-1]["pots"] == [3]


def test_ball_that_rolls_back_out_withdraws_its_entry(loop):
    def scene(i):
        spot = (0.7, 0.65) if i < 14 else (0.82, 0.8) if i < 16 else (0.75, 0.7)
        return [rolling(i), ball("3_ball", *spot)]

    events, _ = loop(scene)
    assert [(e["entry"], e["pocket"]) for e in events if "entry" in e] == [
        ("3_ball", "bottom_right"), ("3_ball", None),
    ]
    assert events[-1]["pots"] == []


def test_camera_cuts_in_a_recording_do_not_make_shots(loop):
    """The cue ball seems to jump when the picture changes to the end-rail camera."""

    def views(i):
        return "side" if 20 <= i < 40 else "top"

    def scene(i):
        return [ball("cue_ball", *((0.3, 0.5) if views(i) == "top" else (0.6, 0.7))),
                ball("5_ball", *((0.7, 0.4) if views(i) == "top" else (0.4, 0.6)))]

    assert loop(scene, views=views)[0] == []
    assert loop(scene, views=views, settings=dict(angles="fixed"))[0] != []


def test_potted_ball_still_on_the_table_raises_one_alarm(loop):
    def scene(i):
        return [ball("cue_ball", 0.3, 0.5), ball("4_ball", 0.6, 0.5), ball("5_ball", 0.7, 0.3)]

    kept = (1, 2, 3, 5, 6, 7, 8, 9)
    events, _ = loop(scene, remaining=kept, watched={4: None})
    assert [e["seen_again"] for e in events] == [4]
    assert loop(scene, remaining=kept, watched={})[0] == []
    assert loop(scene, remaining=kept, watched={4: 0.5})[0] == []  # the watch had ended


def test_potted_ball_visible_inside_its_pocket_is_no_alarm(loop):
    def scene(i):
        return [ball("cue_ball", 0.3, 0.5), ball("4_ball", 0.818, 0.795)]

    assert loop(scene, remaining=(1, 2, 3, 5, 6, 7, 8, 9), watched={4: None})[0] == []


def test_a_briefly_locked_match_file_is_retried(tmp_path, monkeypatch):
    real, calls = desk.os.replace, []

    def locked_twice(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real(a, b)

    monkeypatch.setattr(desk.os, "replace", locked_twice)
    desk.save(tmp_path / "m.json", dict(a=1))
    assert desk.read(tmp_path / "m.json", None) == {"a": 1}


def test_a_match_file_that_stays_locked_is_reported(tmp_path, monkeypatch):
    def locked(a, b):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(desk.os, "replace", locked)
    monkeypatch.setattr(desk.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        desk.save(tmp_path / "m.json", dict(a=1))


# ---------------------------------------------------------------- a second recording that shows the players


def replay_sizes(folder):
    return [cv2.imread(str(f)).shape[1::-1] for f in sorted(folder.glob("*/*.jpg"), key=lambda f: int(f.stem))]


def test_a_replay_shows_both_angles(loop, tmp_path):
    events, _ = loop(lambda i: [rolling(i)], media_root=tmp_path, side_ends=999, start=30,
                     settings=dict(replay="on"))
    call = next(e for e in events if e.get("kind"))
    assert set(replay_sizes(tmp_path)) == {(1536, 432)}
    assert call["fallback"] is False and call["clip_times"][0] == pytest.approx(call["time"], abs=0.3)


def test_the_table_recording_goes_on_after_the_player_recording_ends(loop, tmp_path):
    events, _ = loop(lambda i: [rolling(i)], media_root=tmp_path, side_ends=5, settings=dict(replay="on"))
    assert [e["fallback"] for e in events if e.get("kind")] == [True]
    assert set(replay_sizes(tmp_path)) == {(768, 432)}
