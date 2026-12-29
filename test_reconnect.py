"""A live camera that stops comes back by itself, but only when it shows the same table."""

import types

import pytest

import arena_capture
import matchdesk as desk
from desk_config import DEFAULTS
from test_capture_loop import NAMES, Boxes, ball, picture
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)

POCKETS = [(x, y) for x in (0.18, 0.5, 0.82) for y in (0.2, 0.8)]


@pytest.fixture
def live(monkeypatch):
    """Returns play(state, scene, ...). state(t) is what the camera does: "on", "off" or "frozen"."""

    def play(state, scene, seconds=30, pockets=lambda t: POCKETS, receiver=False, side=None, **config):
        now = dict(t=100.0)
        clock = lambda: now["t"] - 100

        class Stop:
            def is_set(self):
                return clock() >= seconds

            def wait(self, timeout=None):
                now["t"] += max(timeout or 0, 0.01)
                return self.is_set()

        class Feed:
            made = 0

            def __init__(self, *a):
                Feed.made += 1
                self.state = side if a and a[0] == 1 else state
                self.kept, self.count, self.failed = None, 0, None
                self.broken = self.state(clock()) == "off"
                self.failed = "Cannot open camera 0" if self.broken else None

            @property
            def last(self):
                if not self.broken and self.state(clock()) == "off":
                    self.broken, self.failed = not receiver, None if receiver else "Lost camera 0"
                if not self.broken and self.state(clock()) == "on" and (not self.kept or now["t"] > self.kept[1]):
                    self.count += 1
                    self.kept = self.count, now["t"], picture("top")
                return self.kept

            def close(self):
                pass

        class Table:
            names = dict(enumerate(NAMES))
            device = "cpu"

            def __init__(self, *a, **k):
                pass

            def predict(self, frame, conf=None):
                rows = [ball("pocket", x, y, 0.95, 0.035, 0.062) for x, y in pockets(clock())]
                return types.SimpleNamespace(boxes=Boxes(rows + scene(clock())), unsure={})

        monkeypatch.setattr(arena_capture, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
        for name, fake in dict(Detector=Table, Camera=Feed, YOLO=lambda *a: None, Jerseys=lambda *a: None,
                               classify=lambda *a: ([], None)).items():
            monkeypatch.setattr(arena_capture, name, fake)
        events, shown = [], []
        config = dict(live=True, sources=["vdo" if receiver else "0"] + ["1"] * bool(side), start=0, phase="playing",
                      settings=DEFAULTS, **config)
        if receiver:
            config["receiver"] = Feed()
        play.events, play.shown, play.config, play.feed = events, shown, config, Feed

        def publish(frame, crops, aim, t, moving):
            shown.append((clock(), dict(config["metrics"])))

        arena_capture.run(config, Stop(), publish, events.append)
        return events

    return play


def shot_at(*starts):
    """The cue ball rolls to the other side at each of these times and hits the 5 a little."""

    def scene(t):
        n = sum(t >= s for s in starts)
        part = min((t - starts[n - 1]) / 1.0, 1) if n else 1
        a, b = (0.3, 0.5) if n % 2 else (0.5, 0.3)
        x = a + (b - a) * part if n else 0.3
        return [ball("cue_ball", x, 0.5), ball("5_ball", 0.7, 0.3)]

    return scene


def off(start, end, how="off"):
    return lambda t: how if start <= t < end else "on"


def finished(events):
    return [round(e["time"]) for e in events if e.get("kind")]


def camera_notes(events):
    return [(e["camera"], round(e["time"])) for e in events if e.get("camera")]


@pytest.mark.parametrize("how", ["off", "frozen"])
def test_tracking_resumes_after_ten_seconds_without_a_camera(live, how):
    events = live(off(8, 18, how), shot_at(3, 24))
    assert finished(events) == [3, 24]
    (gone, left), (back, returned) = camera_notes(events)
    assert (gone, back) == ("camera lost", "camera back")
    assert 8 <= left <= 12 and 18 <= returned <= 23


def test_the_operator_sees_that_it_is_lost_and_then_when_it_was_away(live):
    live(off(8, 18), shot_at(3))
    states = [m.get("lost") for _, m in live.shown]
    assert [s for i, s in enumerate(states) if i == 0 or s != states[i - 1]] == [None, "lost", "checking", None]
    away = live.shown[-1][1]["away"]
    assert 7 <= away[0] <= 9 and 18 <= away[1] <= 22


def test_a_shot_that_was_running_stays_open_for_the_operator(live):
    events = live(off(3.6, 13), shot_at(3, 20))
    first = next(e for e in events if e.get("pending"))
    assert finished(events) == [20]
    assert not [e for e in events if e.get("kind") and e["capture_id"] == first["capture_id"]]


def test_a_different_view_is_never_scored(live):
    moved = [(x * 0.8 + 0.1, y * 0.8 + 0.12) for x, y in POCKETS]
    with pytest.raises(ValueError, match="different view"):
        live(off(8, 12), shot_at(3, 13), pockets=lambda t: POCKETS if t < 10 else moved)
    assert finished(live.events) == [3]


def test_nothing_is_scored_until_the_table_is_recognised(live):
    events = live(off(8, 12), shot_at(3, 15, 25), seconds=32,
                  pockets=lambda t: POCKETS if t < 10 or t > 20 else POCKETS[:2])
    assert finished(events) == [3, 25]


def test_a_camera_that_never_opened_is_an_error(live):
    with pytest.raises(ValueError, match="Camera unavailable"):
        live(lambda t: "off", shot_at(3))


def test_a_camera_that_stays_away_is_tried_again_and_again_without_ending(live):
    live(off(8, 99), shot_at(3), seconds=60)
    assert 10 <= live.feed.made <= 40
    assert live.shown[-1][1]["lost"] == "lost"


def test_a_browser_feed_that_stalls_picks_up_again(live):
    assert finished(live(off(8, 40), shot_at(3, 46), seconds=52, receiver=True)) == [3, 46]


# ---------------------------------------------------------------- the second camera, which only shows the players


@pytest.mark.parametrize("how", ["off", "frozen"])
def test_the_table_camera_goes_on_alone_while_the_player_camera_is_away(live, how):
    events = live(off(99, 99), shot_at(3, 12, 24), side=off(8, 18, how))
    assert finished(events) == [3, 12, 24]
    assert [e["fallback"] for e in events if e.get("kind")] == [False, True, False]
    (gone, left), (back, returned) = camera_notes(events)
    assert (gone, back) == ("player camera lost", "player camera back")
    assert 8 <= left <= 10 and 18 <= returned <= 23
    alone = [m["fallback"] for _, m in live.shown]
    assert not alone[0] and any(alone) and not alone[-1]
    assert not any(m["lost"] for _, m in live.shown)


def test_a_shot_that_loses_the_player_camera_halfway_says_so(live):
    events = live(off(99, 99), shot_at(8), side=off(8.4, 99))
    assert [e["fallback"] for e in events if e.get("kind")] == [True]


def test_the_table_camera_is_still_needed(live):
    events = live(off(8, 18), shot_at(3, 24), side=off(99, 99))
    assert finished(events) == [3, 24] and [n for n, _ in camera_notes(events)] == ["camera lost", "camera back"]


def test_a_match_does_not_begin_without_the_player_camera_that_was_chosen(live):
    with pytest.raises(ValueError, match="Camera unavailable"):
        live(off(99, 99), shot_at(3), side=lambda t: "off")


def test_the_speed_of_each_part_is_shown(live):
    live(off(99, 99), shot_at(3), side=off(99, 99))
    seen = live.shown[-1][1]
    assert seen["capture_fps"] > 0 and seen["inference_fps"] > 0 and seen["tracking_fps"] > 0
    assert seen["skew_ms"] is not None and seen["skew_ms"] < 150


# ---------------------------------------------------------------- what the desk makes of it


def test_the_desk_hides_a_lost_camera_from_viewers_and_records_it(client, monkeypatch):  # noqa: F811
    d = Desk(client, break_start=False)
    seen = []

    def run(config, stop, publish, record, scan=False):
        for lost in (None, "lost", "checking", None):
            config["metrics"] = dict(lost=lost)
            if lost == "lost":
                record(dict(pending=True, capture_id="x", time=4, source="Camera"))
                record(dict(camera="camera lost", time=5))
            publish(b"", {}, None, 5, lost is None)
            s = d.state
            seen.append((s["status"], client.get("/desk/public").json["running"], [q["live"] for q in s["queue"]]))

    monkeypatch.setattr(arena_capture, "run", run)
    desk.session["running"] = True
    desk.capture(dict(key=d.key, sources=["0"], settings=DEFAULTS), d.key)
    assert seen == [("Tracking", True, []), ("Camera lost", False, [False]), ("Checking the camera", False, [False]),
                    ("Tracking", True, [True])]
    assert client.get("/desk/record").json["rows"][-1]["did"] == "camera lost"
    assert d.match["shots"] == []


def test_an_interrupted_shot_is_not_shown_as_running(client):  # noqa: F811
    d = Desk(client)
    d.begin()
    desk.session.update(running=True, moving=False, metrics={})
    assert d.queue[0]["live"] is False


def test_the_real_camera_thread_is_replaced_after_its_cable_is_pulled(monkeypatch):
    """The real Camera and Connection. Only the driver under them is made up."""
    import time

    import numpy as np

    from scripts import arena_live
    from scripts.reconnect import Connection

    cable = dict(inside=True)

    class Driver:
        def __init__(self, *a):
            self.open = cable["inside"]

        def isOpened(self):
            return self.open

        def read(self):
            time.sleep(0.005)
            self.open = self.open and cable["inside"]
            return self.open, np.zeros((2, 2, 3), np.uint8) if self.open else None

        def set(self, *a):
            pass

        def release(self):
            pass

    def soon(ready):
        end = time.monotonic() + 3
        while not ready() and time.monotonic() < end:
            time.sleep(0.01)
        assert ready()

    monkeypatch.setattr(arena_live.cv2, "VideoCapture", Driver)
    make = lambda k=0: arena_live.Camera(0, 0)
    now = time.monotonic()
    link = Connection([make()], make, now)
    soon(lambda: not link.missing(time.monotonic()))
    first = link.feeds[0]
    cable["inside"] = False
    soon(lambda: link.missing(time.monotonic()))
    assert link.retry(now + 3) == [0] and link.feeds[0] is not first  # tried, still unplugged
    soon(lambda: link.feeds[0].failed)
    assert link.retry(now + 4) == []  # not more often than every two seconds
    cable["inside"] = True
    assert link.retry(now + 6) == [0]
    soon(lambda: not link.missing(time.monotonic()))
    link.feeds[0].close()
