"""From the preview to the logging without touching the video, the lag, pauses, and looking at a part again."""

import json
import threading
import time

import numpy as np
import pytest

import arena_capture
import shotlog.live
from qa.shotlog_film import BLUE, RED, Balls, Film, Finder, film, rack
from shotlog import server
from simulation import RACK, Scene
from test_shotlog_server import W, wait

AT = 137.4  # the moment that "Start logging" is pressed
BASE = "http://127.0.0.1:5030"
SHIFT = 120


class Tape(Film):
    """A recording: strokes at 122, 129, 136 and 143 seconds (first rack), and a second rack from 166 on."""

    opened, read, closed, press = [], [], [], None
    LENGTH = SHIFT + 73

    def __init__(self, path, start=0):
        super().__init__()
        Film.now_open = self  # the drawn ball detector answers for this tape
        self.begin = start
        self.opened.append(start)

    def sample(self, t):
        place = self.begin + t
        if place >= self.LENGTH:
            raise EOFError("Recording ended")
        self.read.append((round(place * self.fps), place))
        for at, do in list(self.press or {}).copy() if isinstance(self.press, list) else ():
            if place >= at:
                self.press.remove((at, do))
                do()
        self.now = place - SHIFT
        return round(t * self.fps), t, self.picture()

    def people(self, t):
        return super().people(self.now)

    def close(self):
        self.closed.append(self.begin)


class LiveTape(Tape):
    """A camera: it goes on by itself and numbers its pictures. It cannot go back."""

    LENGTH = 1e9
    ALL = []

    def __init__(self, *a):
        super().__init__("camera")
        self.failed, self.began, self.ids = False, time.monotonic(), []
        self.ALL.append(self)

    @property
    def last(self):
        now = time.monotonic()
        self.now = now - self.began
        if not self.ids or self.ids[-1] != int(self.now * 30):
            self.ids.append(int(self.now * 30))
        return self.ids[-1], now, self.picture()


@pytest.fixture
def desk(tmp_path, monkeypatch):
    film.install(monkeypatch.setattr, arena_capture)
    Tape.opened, Tape.read, Tape.closed, Tape.press, LiveTape.ALL = [], [], [], [], []
    monkeypatch.setattr(arena_capture, "Clip", Tape)
    monkeypatch.setattr(arena_capture, "Camera", LiveTape)
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "game.mp4").write_bytes(b"")
    app = server.create(tmp_path / "d", videos=tmp_path / "v")
    app.send = lambda path, ok=True, method="post", **d: answer(getattr(app.test_client(), method)("/api/v1" + path, json=d, headers=W, base_url=BASE), ok)
    app.state = lambda: app.test_client().get("/api/v1/state", base_url=BASE).get_json()
    yield app
    app.live.stop()
    app.book.close()


def answer(r, ok):
    assert (r.status_code < 400) == ok, r.get_json()
    return r.get_json()


def match(app, **more):
    m = app.send("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")], race=3, **more)["id"]
    film.teach(app.live.shooter.shirts)
    return m


def show(app, start=130, phase="setup", **more):
    return app.send("/capture", phase=phase, sources=["game.mp4"], start=start, fast=True, **more)


def begin(app, **more):
    """The page's button; with a start time, as an older page would send it."""
    return lambda: show(app, phase="playing", **more) if more else app.send("/capture/log", fast=True)


def done(app):
    wait(lambda: not app.live.running, 60)
    assert app.live.problem == "", app.live.problem
    return app.book.view(app.live.match)


def times(v):
    return [s["time"] for s in v["shots"]]


# ---------------------------------------------------------------- one run from the preview to the log


def test_logging_starts_in_the_running_picture(desk):
    """Preview at 130 s, start at 137.4 s: the next stroke, at 143 s, is the first shot. Nothing is opened, sought or read twice."""
    m = match(desk)
    before = {}

    def press():
        before.update(session=desk.live.session, thread=desk.live.thread, shooter=desk.live.shooter, seen=len(desk.live.shooter.seen), n=len(Tape.read))
        before["answer"] = desk.live.start("playing", dict(live=False, start=130, sources=desk.live.config["sources"], layout="overhead", settings=desk.live.identity[3]), True)

    Tape.press = [(AT, press)]
    show(desk)
    v = done(desk)
    ids = [i for i, _ in Tape.read]
    assert Tape.opened == [130] and Tape.closed == [130]
    assert ids == sorted(set(ids)) and ids[0] == 130 * 30  # every picture once, never back, never from zero
    assert before["seen"] > 20 and desk.live.shooter is before["shooter"] and desk.live.session == before["session"]
    switch = desk.live.switches[0]
    assert switch["mode"] == "official" and AT - 0.1 <= switch["time"] <= AT + 0.1 and before["answer"]["changed"]
    assert times(v)[0] == pytest.approx(143, abs=0.4)
    assert all(t > AT for t in times(v)) and len(set(times(v))) == len(times(v))
    assert v["shots"][0]["name"] == "Ben"


def test_who_stood_there_before_the_start_still_counts(desk):
    """Started a third of a second before the stroke: all pictures of the player are from the preview."""
    match(desk)
    stroke = SHIFT + 23
    Tape.press = [(stroke - 0.35, begin(desk, start=0))]
    show(desk)
    s = done(desk)["shots"][0]
    assert s["time"] == pytest.approx(stroke, abs=0.4) and s["name"] == "Ben" and s["seen"] == 1


def test_a_stroke_that_is_already_running_waits_for_the_operator(desk):
    m = match(desk)
    Tape.press = [(SHIFT + 16.7, begin(desk))]
    show(desk)
    v = done(desk)
    assert [round(t) for t in times(v)][0] == SHIFT + 23 and len(v["left_out"]) == 1
    left = v["left_out"][0]
    assert "already running" in left["reason"] and left["time"] == pytest.approx(SHIFT + 16, abs=0.4) and left["pots"] == [2]
    v = desk.send(f"/matches/{m}/left-out", id=left["id"], log=True, sure=True)
    assert v["shots"][0]["time"] == left["time"] and v["shots"][0]["name"] == "Ben" and v["left_out"] == []  # in its place, with who played it
    desk.send(f"/matches/{m}/left-out", ok=False, id=left["id"], log=True, sure=True)
    v = desk.send(f"/matches/{m}/undo", sure=True)
    assert round(times(v)[0]) == SHIFT + 23 and len(v["left_out"]) == 1


def test_pressing_twice_or_many_times_changes_nothing(desk):
    match(desk)

    def often():
        out = []
        crowd = [threading.Thread(target=lambda: out.append(show(desk, phase="playing"))) for _ in range(6)]
        [c.start() for c in crowd], [c.join() for c in crowd]
        assert sum(r["changed"] for r in out) == 1

    Tape.press = [(AT, often)]
    show(desk)
    v = done(desk)
    assert Tape.opened == [130] and len(desk.live.switches) == 1 and len(set(times(v))) == len(v["shots"])


def test_a_rack_that_already_stands_is_known_at_the_start(desk):
    """The match goes on between two racks. The balls were racked during the preview."""
    m = match(desk)
    for n in range(2):
        desk.send(f"/matches/{m}/shots", player=0, pots=[dict(ball=9)] if n else [])
    desk.send(f"/matches/{m}/rack", action="close", winner=0)
    desk.live.open(m)
    film.teach(desk.live.shooter.shirts)
    assert desk.live.stage() == "waiting_for_setup"
    Tape.press = [(SHIFT + 41.5, begin(desk))]
    show(desk, start=SHIFT + 30)
    v = done(desk)
    first = v["shots"][2]
    assert first["time"] == pytest.approx(SHIFT + 46, abs=0.5) and first["break"] and first["rack"] == 2 and first["rack_shot"] == 1


def test_a_pause_keeps_the_picture_and_the_table(desk):
    match(desk)
    pause = lambda on: lambda: desk.send("/capture/pause", on=on)
    Tape.press = [(SHIFT + 7, pause(True)), (SHIFT + 7.1, pause(True)), (SHIFT + 13, pause(False))]
    show(desk, start=SHIFT, phase="playing")
    v = done(desk)
    assert [round(t - SHIFT) for t in times(v)][:3] == [2, 16, 23] and Tape.opened == [SHIFT] and desk.live.skipped == 1
    assert [s["mode"] for s in desk.live.switches] == ["paused", "official"]


def test_a_recording_can_stand_still_and_start_from_there(desk):
    match(desk)
    show(desk)
    wait(lambda: desk.live.seconds > 131)
    desk.send("/capture/freeze", on=True)
    time.sleep(0.3)
    place, n = desk.live.seconds, len(Tape.read)
    show(desk, phase="playing")
    time.sleep(0.3)
    assert len(Tape.read) == n and desk.live.seconds == place
    desk.send("/capture/freeze", on=False)
    v = done(desk)
    ids = [i for i, _ in Tape.read]
    assert {b - a for a, b in zip(ids, ids[1:])} == {3} and Tape.opened == [130] and all(t > place for t in times(v))


def test_a_logged_part_is_not_logged_a_second_time(desk):
    match(desk)
    show(desk, start=SHIFT, phase="playing")
    n = len(done(desk)["shots"])
    assert n == 8 and "already" in desk.send("/capture", ok=False, phase="playing", sources=["game.mp4"], start=SHIFT, fast=True)["error"]
    refused = []
    Tape.press = [(SHIFT + 10, lambda: refused.append(desk.send("/capture", ok=False, phase="playing", sources=["game.mp4"], fast=True)["error"]))]
    show(desk, start=SHIFT)
    assert len(done(desk)["shots"]) == n and "already" in refused[0]


# ---------------------------------------------------------------- a live camera


def live(app, phase, *cameras, **more):
    return app.send("/capture", phase=phase, sources=list(cameras or ("0",)), live=True, **more)


def test_a_live_camera_is_opened_once_and_never_waits(desk):
    m = match(desk)
    live(desk, "setup")
    wait(lambda: desk.live.shooter.stages["looks"] > 5)
    camera, start = LiveTape.ALL[0], desk.live.config["start"]
    wait(lambda: camera.ids[-1] >= 4.5 * 30)
    live(desk, "playing"), live(desk, "playing")
    desk.send("/capture/pause", on=True)
    a = len(camera.ids)
    time.sleep(0.5)
    assert len(camera.ids) > a + 3  # the picture goes on while nothing is scored
    desk.send("/capture/pause", on=False)
    wait(lambda: len(desk.book.view(m)["shots"]) == 1, 20)
    s = desk.book.view(m)["shots"][0]
    assert len(LiveTape.ALL) == 1 and camera.ids == sorted(set(camera.ids)) and desk.live.config["start"] == start
    assert s["time"] - start == pytest.approx(9, abs=0.6) and s["name"] == "Ana"


def test_another_camera_is_taken_only_on_request_and_the_other_one_stays_open(desk):
    match(desk)
    live(desk, "setup", "0", "1", layout="two")
    wait(lambda: desk.live.shooter.stages["looks"] > 2)
    first = LiveTape.ALL[0]
    assert "Stop it first" in live(desk, "setup", "0", "2", layout="two", ok=False)["error"]
    live(desk, "setup", "0", "2", layout="two", switch=True)
    wait(lambda: desk.live.shooter.stages["looks"] > 2)
    assert len(LiveTape.ALL) == 3 and desk.live.config["open"][0] is first and Tape.closed == [0]  # only camera 1 was closed


# ---------------------------------------------------------------- what is not a shot


def test_the_same_picture_again_is_a_replay_not_a_shot(desk):
    m = match(desk)
    desk.live.config, desk.live.mode = dict(start=0, phase="playing"), "official"
    rest = {"cue_ball": (0.3, 0.5), "2_ball": (0.6, 0.35), "3_ball": (0.3, 0.65), "9_ball": (0.7, 0.68)}
    shot = lambda n, t, rest, **more: desk.live.record(dict(kind="Auto", capture_id=n, time=t, duration=1.0, pots=[], first=2, scratch=False, pocket_entries={}, rest=rest,
                                                            paths={"cue_ball": [[t, 0.4, 0.5]], "2_ball": [[t, 0.6, 0.3]]}) | more)
    shot("a", 5, rest | {"1_ball": (0.4, 0.4)}), shot("b", 20, rest), shot("replay", 40, rest)
    v = desk.book.view(m)
    assert len(v["shots"]) == 2 and "replay" in v["left_out"][0]["reason"]
    shot("foul", 60, rest | {"2_ball": (0.5, 0.3)}, scratch=True)
    shot("hand", 70, rest | {"cue_ball": (0.5, 0.6)}, first=None, paths={"cue_ball": [[70, 0.4, 0.5]]})
    v = desk.book.view(m)
    assert len(v["shots"]) == 3 and "by hand" in v["left_out"][1]["reason"]


def test_a_cut_during_a_shot_keeps_what_was_seen(desk):
    m = match(desk)
    show(desk, start=SHIFT, phase="playing")
    wait(lambda: desk.live.seconds > SHIFT + 16.8)
    Tape.press = [(0, desk.live.halt.set)]
    done(desk)
    v = desk.book.view(m)
    assert all("stopped" in x["reason"] for x in v["left_out"]) and len(v["shots"]) + len(v["left_out"]) <= 8


# ---------------------------------------------------------------- the lag

class Lag(Tape):
    """Two balls are lagged, then the balls are racked and the match begins."""

    LENGTH = SHIFT + 45

    @staticmethod
    def place(t):
        """The two lag balls: up the table and back, 1.5 seconds apart. The lower one stops nearer the rail."""
        out = []
        for y, start, stop in ((0.35, 3, 0.12), (0.65, 4.5, 0.06)):
            part = min(1, max(0, (t - start) / 1.6))
            along = 0.24 + (0.96 - 0.24) * part
            if t > start + 1.6:
                along = 0.96 + (stop - 0.96) * min(1, (t - start - 1.6) / 2.4)
            out.append((0.18 + 0.64 * along, y))
        return out

    def people(self, t):
        t = self.now
        if t < 12:
            return [(0, (60, 300, 210, 450)), (1, (60, 630, 210, 780))]
        return Film.people(self, t) if t >= 20 else []

    def predict(self, frame, conf=None):
        r = super().predict(frame, conf) if self.now >= 15 else None
        t = self.now
        if t >= 15:  # the rack stands
            return r
        self.now = 40  # only the pockets of this picture are used
        r = super().predict(frame, conf)
        self.now = t
        keep = r.boxes.cls == 10
        from types import SimpleNamespace as N

        balls = np.float32([[x - 0.008, y - 0.014, x + 0.008, y + 0.014] for x, y in self.place(t)]) if t < 12 else np.zeros((0, 4), np.float32)
        return N(unsure={}, boxes=N(xyxyn=np.vstack([r.boxes.xyxyn[keep], balls]), conf=np.full(int(keep.sum()) + len(balls), 0.9),
                                        cls=np.concatenate([r.boxes.cls[keep], np.full(len(balls), 9)])))


Lag.SCENE = Scene(RACK, rack(20, 0), 60)


@pytest.fixture
def lagged(desk, monkeypatch):
    monkeypatch.setattr(arena_capture, "Clip", Lag)
    match(desk, opening="lag")
    return desk


def test_the_lag_is_watched_the_operator_decides_and_then_rack_one_begins(lagged):
    m = lagged.live.match
    seen = {}

    def decide():
        s = lagged.state()
        seen.update(step=s["step"], lag=s["match"]["opening"]["lag"], shots=len(s["match"]["shots"]), score=s["match"]["score"])
        lagged.send("/lag", winner=1, breaker=0)
        seen["after"] = lagged.state()["step"]

    Tape.press = [(SHIFT + 1, begin(lagged)), (SHIFT + 13, decide)]
    show(lagged, start=SHIFT)
    v = done(lagged)
    assert seen["step"] == "confirm_breaker" and seen["shots"] == 0 and seen["score"] == [0, 0]
    assert seen["lag"]["best"] == 1 and seen["lag"]["player"] == 1 and [r["player"] for r in seen["lag"]["runs"]] == [0, 1]
    assert seen["after"] == "rack_preparation" and Tape.opened == [SHIFT]
    assert v["opening"]["winner"] == 1 and v["opening"]["breaker"] == 0
    assert (v["shots"][0]["rack"], v["shots"][0]["rack_shot"], v["shots"][0]["break"], v["shots"][0]["expected"]) == (1, 1, True, 0)
    assert round(times(v)[0]) == SHIFT + 22 and all(s["time"] > SHIFT + 20 for s in v["shots"])


def test_the_lag_can_be_done_again_or_skipped(lagged):
    m = lagged.live.match
    show(lagged, start=SHIFT, phase="playing")
    assert lagged.state()["mode"] == "lag"
    wait(lambda: lagged.book.view(m)["opening"]["lag"])
    lagged.send("/lag", again=True)
    v = lagged.book.view(m)
    assert v["opening"]["lag"] is None and not v["opening"]["decided"] and lagged.live.mode == "lag"
    assert "breaks" in lagged.send("/lag", ok=False, winner=0)["error"]
    lagged.send("/lag", breaker=1)
    v = lagged.book.view(m)
    assert v["opening"]["decided"] and v["first"] == 1 and v["next"] == 1 and lagged.live.mode == "official" and v["shots"] == []


def test_without_the_choice_a_match_starts_as_before(desk):
    match(desk)
    show(desk, start=SHIFT, phase="playing")
    assert desk.state()["mode"] == "official" and desk.state()["step"] in ("break_armed", "playing")


# ---------------------------------------------------------------- looking again


def checked(app, a, b):
    app.send("/recheck", start=a, end=b)
    wait(lambda: not app.live.recheck.running, 40)
    assert app.live.recheck.problem == ""
    return {r["kind"]: r for r in app.live.recheck.rows}


def test_looking_again_only_compares_and_the_operator_chooses(desk):
    m = match(desk)
    Tape.press = [(SHIFT + 32, desk_freeze(desk))]
    show(desk, start=SHIFT, phase="playing")
    wait(lambda: desk.live.config.get("frozen"))
    s = desk.book.view(m)["shots"]
    assert len(s) == 4
    desk.book.edit(s[1]["id"], dict(deleted=True))  # as if the camera had missed it
    with desk.book.db:  # as if the camera had read it wrong
        now = desk.book.db.execute("select now, camera from shot where id=?", (s[2]["id"],)).fetchone()
        wrong, camera = json.loads(now[0]) | dict(pots=[]), json.loads(now[1])
        desk.book.db.execute("update shot set now=?, camera=? where id=?", (json.dumps(wrong), json.dumps(camera | dict(first=wrong)), s[2]["id"]))
    before = desk.book.view(m)
    rows = checked(desk, SHIFT, SHIFT + 21)
    assert desk.book.view(m)["shots"] == before["shots"] and len(desk.live.recheck.rows) == 2  # nothing changed by itself
    assert rows["add"]["now"]["player"] == "Ana" and rows["change"]["now"]["balls"] == [2] and rows["change"]["was"]["balls"] == []
    keys = [r["key"] for r in rows.values()]
    r = desk.test_client().post("/api/v1/recheck", json=dict(keys=keys), headers=W, base_url=BASE)
    assert r.status_code == 409 and "score_after" in r.get_json()["review"]
    v = desk.send("/recheck", keys=keys, sure=True)
    assert [round(t - SHIFT) for t in times(v)] == [2, 9, 16, 23] and [p["ball"] for p in v["shots"][2]["pots"]] == [2]
    v = desk.send(f"/matches/{m}/undo", sure=True)
    assert [x["pots"] for x in v["shots"]] == [x["pots"] for x in before["shots"]]  # one undo takes all of it back


def test_looking_again_leaves_what_the_operator_said_and_never_takes_a_name_away(desk):
    m, again = match(desk), desk.live.recheck
    desk.live.config, desk.live.mode = dict(start=0, phase="playing"), "official"
    for n, t in (("a", 5), ("b", 20)):
        desk.live.record(dict(kind="Auto", capture_id=n, time=t, duration=1.0, pots=[], first=1, scratch=False, pocket_entries={}, rest={"cue_ball": (0.3 + t / 100, 0.5)}, paths={}))
    a, b = desk.book.view(m)["shots"]
    desk.book.edit(a["id"], dict(player=1))
    nobody = lambda t, pots: (dict(time=t, pots=pots, scratch=False, pocket_entries={}), dict(player=None, who={}))
    again.match, again.part = m, (0, 30)
    again.found = [nobody(5, [3]), nobody(20, [])]
    again.rows = again.differences()
    assert [(r["n"], r["locked"], r["now"]["player"]) for r in again.rows] == [(1, True, "Ben")]  # and shot 2, seen the same but without a name, is no difference
    with pytest.raises(ValueError, match="corrected yourself"):
        again.apply([again.rows[0]["key"]], sure=True)
    assert desk.book.view(m)["shots"][0]["pots"] == []


def desk_freeze(app):
    return lambda: app.send("/capture/freeze", on=True)


def test_a_part_cannot_be_checked_while_the_video_runs_or_for_a_camera(desk):
    match(desk)
    assert "Show it first" in desk.send("/recheck", ok=False, start=1, end=5)["error"]
    show(desk, start=SHIFT, phase="playing")
    assert "stand still" in desk.send("/recheck", ok=False, start=SHIFT, end=SHIFT + 5)["error"]
    done(desk)
    for a, b in ((5, 1), (0, 5000), ("x", 5), (None, 5)):
        desk.send("/recheck", ok=False, start=a, end=b)


def test_the_page_can_ask_at_any_moment(desk):
    """Also while a source starts, runs and ends."""
    match(desk)
    problems, end = [], threading.Event()

    def ask():
        while not end.is_set():
            r = desk.test_client().get("/api/v1/state", base_url=BASE)
            if r.status_code != 200:
                problems.append(r.status_code)

    askers = [threading.Thread(target=ask) for _ in range(3)]
    [a.start() for a in askers]
    for n in range(12):
        show(desk, start=SHIFT + 71, phase=("setup", "playing")[n % 2])
        time.sleep(0.15)
        desk.live.stop()
    end.set()
    [a.join() for a in askers]
    assert problems == []
