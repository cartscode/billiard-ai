"""Choosing, checking and changing a source. Stand-in cameras only: no real one is opened."""

import threading
import types

import cv2
import numpy as np
import pytest

import arena_capture
import matchdesk as desk
import simulation
from desk_config import DEFAULTS, PRESETS
from scripts import source_list
from test_capture_loop import ball, loop  # noqa: F401  (loop is a fixture)
from test_first_path import play, simulated  # noqa: F401  (simulated is a fixture)
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)

CHECK = "/desk/action"


@pytest.fixture(autouse=True)
def no_real_cameras(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("A test tried to open a real camera or file")

    monkeypatch.setattr(source_list.cv2, "VideoCapture", refuse)
    monkeypatch.setattr(desk, "setup_check", None)
    monkeypatch.setattr(desk, "found", dict(busy=False, live=False, items=[]))
    monkeypatch.setattr(desk, "pictures", {})


def wait(name):
    for t in threading.enumerate():
        if t.name == name:
            t.join(20)
            assert not t.is_alive()


# ---------------------------------------------------------------- pictures, not numbers


class FakeCap:
    """Cameras 0 and 2 work, 1 opens but sends nothing, the rest do not exist."""

    closed = []

    def __init__(self, index, *a):
        self.index = index

    def isOpened(self):
        return self.index < 3

    def set(self, *a):
        return True

    def read(self):
        return (self.index != 1), None if self.index == 1 else np.full((1080, 1920, 3), 90, np.uint8)

    def release(self):
        self.closed.append(self.index)


def test_cameras_are_listed_with_a_picture_and_always_closed(monkeypatch):
    FakeCap.closed.clear()
    monkeypatch.setattr(source_list.cv2, "VideoCapture", FakeCap)
    got = list(source_list.cameras(patience=0.05))
    assert [(g["id"], g["width"], bool(g["problem"])) for g in got] == [("0", 1920, False), ("1", None, True), ("2", 1920, False)]
    assert cv2.imdecode(np.frombuffer(got[0]["jpeg"], np.uint8), 1).shape[1] == 480
    assert got[1]["jpeg"] is None
    assert FakeCap.closed == list(range(6))  # stops after three numbers in a row without a camera


def test_a_recording_that_is_only_online_is_not_opened(tmp_path, monkeypatch):
    """Opening it would download the whole file from OneDrive."""
    (tmp_path / "game.mp4").write_bytes(b"x")
    monkeypatch.setattr(source_list, "only_online", lambda path: True)
    got = list(source_list.recordings(tmp_path, ["game.mp4"]))
    assert got[0]["jpeg"] is None and "online" in got[0]["problem"]


def test_only_online_reads_the_windows_mark():
    mark = lambda n: types.SimpleNamespace(stat=lambda: types.SimpleNamespace(st_file_attributes=n))
    assert source_list.only_online(mark(0x400000 | 0x20)) and not source_list.only_online(mark(0x20))


def test_the_page_can_list_simulated_sources_with_pictures(simulated):  # noqa: F811
    r = simulated.post(CHECK, json=dict(op="look", live=False))
    assert r.status_code == 200
    wait("look")
    found = simulated.get("/desk/state").json["found"]
    assert [i["id"] for i in found["items"]] == list(simulation.SCENES) and not found["busy"]
    picture = simulated.get("/desk/source", query_string=dict(id=simulation.CLEAN))
    assert picture.mimetype == "image/jpeg" and len(picture.data) > 1000
    assert simulated.get("/desk/source", query_string=dict(id="nope")).status_code == 204


def test_simulation_never_looks_for_real_cameras(simulated):  # noqa: F811
    assert simulated.post(CHECK, json=dict(op="look", live=True)).status_code == 400


def test_cameras_are_not_opened_while_one_is_in_use(client):  # noqa: F811
    desk.session["running"] = True
    assert client.post(CHECK, json=dict(op="look", live=True)).status_code == 400


# ---------------------------------------------------------------- the check


def test_the_check_uses_the_real_loop_and_records_no_shots(loop):  # noqa: F811
    loop(lambda i: [ball("cue_ball", 0.3, 0.5)], samples=400, diagnostic=True)
    report = loop.config["checker"].report()
    assert {x["key"] for x in report["lines"]} == {"view", "table", "picture", "rate", "light", "speed"}
    assert next(x for x in report["lines"] if x["key"] == "table")["level"] == "green"


def test_the_check_includes_the_work_of_player_analysis(loop):  # noqa: F811
    """A fixed camera is analysed for players on every picture, so the speed has to include it."""
    for people, asked in (("on", True), ("off", False)):
        loop(lambda i: [], samples=400, diagnostic=True, settings=dict(angles="fixed", people=people))
        assert loop.classified is asked


def check(d, scene, **data):
    d.post("diagnostic", sources=[scene], start=0, **data)
    wait("capture")
    return d.state["check"]


def test_a_good_simulated_source_passes(simulated):  # noqa: F811
    r = check(Desk(simulated), simulation.CLEAN)
    assert r["level"] == "green", r["lines"]
    assert r["sources"] == [simulation.CLEAN] and r["live"] is False


def test_dim_light_is_amber_and_a_slow_feed_is_red(simulated):  # noqa: F811
    d = Desk(simulated)
    r = check(d, simulation.DOUBTFUL)
    assert r["level"] == "amber" and [x["key"] for x in r["lines"] if x["level"] != "green"] == ["light"]
    r = check(d, simulation.SLOW)
    assert r["level"] == "red" and [x["key"] for x in r["lines"] if x["level"] == "red"] == ["rate"]


def test_a_red_source_can_only_be_scored_by_hand(simulated):  # noqa: F811
    d = Desk(simulated)
    check(d, simulation.SLOW)
    assert "by hand" in d.post("resume", ok=False, sources=[simulation.SLOW])["error"]
    d.post("shot", kind="Legal", pots=[1])
    play(d, simulation.CLEAN)  # another source is still welcome


def test_a_check_the_operator_stopped_proves_nothing(simulated, monkeypatch):  # noqa: F811
    d = Desk(simulated)
    monkeypatch.setattr(arena_capture, "run", lambda config, stop, *a: stop.set())
    assert check(d, simulation.CLEAN) is None


def test_a_camera_that_cannot_be_opened_gives_a_red_report(client, monkeypatch):  # noqa: F811
    def broken(config, *a):
        config["checker"] = object()  # the loop had started
        raise ValueError("Camera unavailable")

    monkeypatch.setattr(arena_capture, "run", broken)
    d = Desk(client)
    d.post("diagnostic", sources=["0"], live=True)
    wait("capture")
    r = d.state["check"]
    assert r["level"] == "red" and "Camera unavailable" in r["lines"][0]["text"]


# ---------------------------------------------------------------- live cameras need a check


@pytest.fixture
def live(client, monkeypatch):  # noqa: F811
    """A desk whose capture loop only reports what it was started with."""
    started = []
    monkeypatch.setattr(arena_capture, "run", lambda config, *a: started.append(config))
    d = Desk(client)
    d.started = started

    def passed(source="0", level="green", **settings):
        desk.setup_check = dict(level=level, lines=[], offer=None, live=True, sources=[source],
                                settings=desk.performance(DEFAULTS | settings))

    d.passed = passed
    return d


def attach(d, ok=True, source="0", **settings):
    r = d.post("resume", ok=ok, sources=[source], live=True, settings=settings)
    wait("capture")
    return r


def test_a_live_camera_needs_a_check_of_its_own(live):
    assert "setup check" in attach(live, ok=False)["error"]
    live.passed("1")
    attach(live, ok=False)
    live.passed("0", level="red")
    assert "by hand" in attach(live, ok=False)["error"]
    live.passed("0", level="amber")
    attach(live)
    assert len(live.started) == 1


def test_a_check_counts_for_one_start(live):
    """After a dropout the camera may have been moved, so it is checked again."""
    live.passed()
    attach(live)
    attach(live, ok=False)


def test_a_check_with_other_settings_does_not_count(live):
    live.passed(size="960", people="off")
    attach(live, ok=False)
    attach(live, size="960", people="off")


def test_changing_the_source_keeps_the_score_and_the_waiting_calls(live):
    live.shot(1.0, pots=[1], first=1)
    live.shot(5.0, pots=[2], first=2)
    live.post("confirm", id=live.queue[0]["id"])
    before, waiting = live.match, live.queue
    live.passed("1", **PRESETS[2]["settings"])
    attach(live, source="1", **PRESETS[2]["settings"])
    assert {k: live.match[k] for k in ("score", "shots", "remaining")} == {k: before[k] for k in ("score", "shots", "remaining")}
    assert [q["id"] for q in live.queue] == [q["id"] for q in waiting]
    m = desk.load()
    assert m["source"] == ["1"] and m["settings"]["size"] == "960" and m["settings"]["people"] == "off"
    assert live.started[0]["settings"]["size"] == "960"


def test_only_the_performance_settings_change_during_a_match(live):
    live.passed()
    attach(live, move_speed=0.3)
    assert desk.load()["settings"]["move_speed"] == DEFAULTS["move_speed"]


def test_a_new_source_does_not_inherit_the_old_pocket_map(live):
    six = [[x, y] for y in (0.1, 0.5) for x in (0.1, 0.5, 0.9)]
    m = desk.load()
    m.update(source=["0"], calibration=six)
    desk.persist(m)
    live.passed("1")
    attach(live, source="1")
    assert "calibration" not in live.started[0] and desk.load()["calibration"] is None


def test_calls_carry_the_name_the_operator_gave_the_source(live, monkeypatch):
    def one_call(config, stop, publish, record, scan):
        record(dict(pending=True, capture_id="a", time=1.0, source="Camera"))

    monkeypatch.setattr(arena_capture, "run", one_call)
    live.passed()
    live.post("resume", sources=["0"], live=True, names={"0": "Table 1 overhead"})
    wait("capture")
    assert live.queue[0]["origin"] == "Table 1 overhead"


def test_the_page_says_what_kind_of_source_is_running(live, monkeypatch):
    live.post("diagnostic", sources=["0"], live=True)
    assert live.state["source_kind"] == "Live camera"
    wait("capture")
    monkeypatch.setattr(desk, "SIMULATION", True)
    live.post("diagnostic", sources=[simulation.CLEAN])
    assert live.state["source_kind"] == "Simulation"
    wait("capture")


def test_browser_pictures_are_counted_one_by_one(client):  # noqa: F811
    """Their arrival time used to stand in for a count, so a rate could not be measured."""
    desk.session.update(running=True, receiver=desk.BrowserFeed(), token="t")
    jpeg = cv2.imencode(".jpg", np.zeros((9, 16, 3), np.uint8))[1].tobytes()
    for n in (1, 2):
        client.post("/desk/vdo/frame", data=jpeg, headers={"Origin": "http://localhost", "X-Session": "t"}, mimetype="image/jpeg")
        assert desk.session["receiver"].last[0] == n


def test_a_missing_detector_is_not_blamed_on_the_cable(client, monkeypatch):  # noqa: F811
    def blocked():
        raise ValueError("The ball detector cannot run on this computer. Use manual scoring.")

    monkeypatch.setattr(arena_capture, "networks", blocked)
    d = Desk(client)
    d.post("diagnostic", sources=["0"], live=True)
    wait("capture")
    only = d.state["check"]["lines"][0]
    assert "detector cannot run" in only["text"] and "cable" not in only["fix"]
