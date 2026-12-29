"""Three whole matches through the real capture loop: normal play, difficult recognition, and failures.

The film is drawn and the networks are replaced (qa/shotlog_film.py), so this shows how the logger behaves and not how
well a camera sees. Each test prints what the camera did alone, apart from what the operator added.
"""

import csv
import io
import json

import arena_capture
import cv2
import pytest

from qa.shotlog_film import BLACK, BLUE, PILE, SECOND, Film, film, rack
from shotlog import server
from simulation import RACK, Scene
from test_shotlog_continuity import BASE, SHIFT, Lag, Tape, answer, begin, desk, done, show  # noqa: F401
from test_shotlog_server import W, wait

RESULT = lambda s: (s["rack"], s["rack_shot"], s["name"], s["result"], s["break"])


def later(by):
    """The whole two-rack film, moved so that something else can come first."""
    return [(n, a + by, b + by, to) for n, a, b, to in Film.SCENE.moves], [(p, a + by, b + by) for p, a, b in Film.TURNS]


def report(title, v, truth):
    named = {(round(s["time"]) - SHIFT, s["name"]) for s in v["shots"] if s["name"]}
    right = sum((round(t), n) in named for t, n in truth)
    line = dict(shots=len(v["shots"]), of=len(truth), right=right, wrong=len(named) - right,
                predicted=sum(bool(s["predicted"]) for s in v["shots"]), unknown=sum(s["player"] is None for s in v["shots"]), score=v["score"])
    print(title, line)
    return line


# ---------------------------------------------------------------- 1. a normal match


class Normal(Lag):
    LENGTH = SHIFT + 95


MOVES, Normal.TURNS = later(20)
Normal.SCENE = Scene(RACK, MOVES, 100)


def test_cycle_1_a_normal_match(desk, monkeypatch):
    monkeypatch.setattr(arena_capture, "Clip", Normal)
    m = desk.send("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")], race=3, opening="lag")["id"]
    film.teach(desk.live.shooter.shirts)
    steps, alone = [], {}

    def look(name):
        return lambda: steps.append((name, desk.state()["step"]))

    def first_rack():
        s = desk.state()
        steps.append(("nine down", s["step"]))
        alone.update(s["match"])
        desk.send(f"/matches/{m}/rack", action="close", winner=1, shot=s["match"]["shots"][-1]["id"])

    Tape.press = [(SHIFT + 1, begin(desk)), (SHIFT + 2, look("before the lag")), (SHIFT + 12.5, look("after the lag")), (SHIFT + 13, lambda: desk.send("/lag", winner=0, breaker=0)),
                  (SHIFT + 20.5, look("rack stands")), (SHIFT + 34, look("in the rack")), (SHIFT + 47, first_rack), (SHIFT + 52, look("racking")), (SHIFT + 63.5, look("second rack stands"))]
    show(desk, start=SHIFT)
    v = done(desk)
    assert steps == [("before the lag", "lag"), ("after the lag", "confirm_breaker"), ("rack stands", "break_armed"), ("in the rack", "playing"),
                     ("nine down", "rack_review"), ("racking", "rack_preparation"), ("second rack stands", "break_armed")]
    truth = [(t + 20, n) for t, n in ((2, "Ana"), (9, "Ana"), (16, "Ben"), (23, "Ben"), (46, "Ben"), (53, "Ben"), (60, "Ana"), (67, "Ana"))]
    r = report("cycle 1, camera alone:", v, truth)
    assert (r["shots"], r["right"], r["wrong"]) == (8, 8, 0) and Tape.opened == [SHIFT]
    assert [RESULT(s) for s in v["shots"]] == Film.TRUTH and alone["score"] == [0, 0] and v["score"] == [0, 1]
    v = desk.send(f"/matches/{m}/rack", action="close", winner=0, shot=v["shots"][-1]["id"])
    assert v["score"] == [1, 1] and len(v["shots"]) == 8 and v["shots"][0]["time"] > SHIFT + 20  # no lag shot in the log


# ---------------------------------------------------------------- 2. a difficult match


SCREEN = (1660, 10, 1910, 330)


class Hard(Tape):
    """Cora in black, Ben in blue, a referee in black with white gloves, a fan in blue and a screen that shows both players."""

    LENGTH, lost = SHIFT + 73, False
    SEEN = {0: BLACK, 1: BLUE, "referee": BLACK, "fan": BLUE, "screen 0": BLACK, "screen 1": BLUE}

    def people(self, t):
        t, out = self.now, []
        at = next((p for p, a, b in self.TURNS if a <= t < b), None)
        for who, box in Film.people(self, t):
            if who == "staff":
                continue
            if who != at and 26 <= t:  # the players change places and cross on the way
                part = min(1, (t - 26) / 4)
                y = round(120 + 740 * (part if who == 0 else 1 - part))
                box = (80, y, 230, y + 150)
            if who == 0 and 8.3 <= t < 9.6:
                continue  # gone just before the stroke
            out.append((who, box))
        near = min(1, max(0, min(t - 30, 45 - t) / 3))  # on the way to the rack and back
        x, y = round(1500 - 370 * near), round(880 - 480 * near)
        if not (self.lost and 43 <= t < 47):
            out.append(("referee", (x, y, x + 150, y + 150)))
        out.append(("fan", (900, 930, 1050, 1080)))
        step = round(60 * abs((t * 0.7) % 2 - 1))
        return out + [("screen 0", (1680, 40 + step, 1780, 140 + step)), ("screen 1", (1790, 180 - step, 1890, 280 - step))]

    def picture(self):
        frame = super(Film, self).picture()
        l, u, r, b = SCREEN
        cv2.rectangle(frame, (l, u), (r, b), (200, 160 + int(40 * (self.now % 2)), 90), -1)
        for who, (l, u, r, b) in self.people(self.now):
            c = (l + r) // 2, (u + b) // 2
            cv2.ellipse(frame, c, (62, 50), 0, 0, 360, self.SEEN[who], -1, cv2.LINE_AA)
            cv2.circle(frame, c, 14, (120, 150, 190), -1, cv2.LINE_AA)
            if who == "referee":
                for x in (l + 6, r - 24):
                    cv2.rectangle(frame, (x, b - 40), (x + 18, b - 20), (235, 235, 235), -1)
            if who == 1 and 13 <= self.now < 17:  # behind the lamp: a strip of the shirt is left
                cv2.rectangle(frame, (l + 45, u), (r, b), (70, 75, 78), -1)
        return frame


by_hand = [(n, 30, 30, PILE[n]) for n in PILE] + [(n, 31 + 0.7 * n, 32 + 0.7 * n, RACK[n]) for n in PILE] + [(0, 37, 37, (0.3, 0.5))]
Hard.SCENE = Scene(RACK, rack(0, 0) + by_hand + rack(SECOND, 0), SECOND + 29)  # nobody racks nine balls in two seconds


@pytest.mark.parametrize("lost", [False, True])
def test_cycle_2_a_difficult_match(desk, monkeypatch, lost):
    """lost: the referee, who wears the same black as Cora, leaves the picture for four seconds after the racking."""
    monkeypatch.setattr(arena_capture, "Clip", Hard)
    monkeypatch.setattr(Hard, "lost", lost)
    m = desk.send("/matches", players=[dict(name="Cora", shirt="black"), dict(name="Ben", shirt="blue")], race=3)["id"]
    l, u, r, b = (v / (1920, 1080)[i % 2] for i, v in enumerate(SCREEN))
    asked, problems = {}, []

    def who(name):
        """The box the operator clicks: the one over this person in the picture."""
        box = dict(Hard.people(Film.now_open, 0))[name]
        return next(p["track"] for p in desk.state()["people"] if abs(p["box"][0] - box[0]) < 40 and abs(p["box"][1] - box[1]) < 40)

    def screen():
        desk.send("/areas", rows=[dict(kind="screen", points=[[l, u], [r, u], [r, b], [l, b]])], view="people")

    def referee():
        s = desk.state()
        likely = [p for p in s["people"] if p["referee"]]
        asked["referee"] = [(p["track"], p["signs"]) for p in likely]
        for p in likely:
            desk.send("/teach", track=p["track"], player=None)

    def nobody_on_the_screen():
        problems.extend(p for p in desk.state()["people"] if p["box"][0] > SCREEN[0] and p["box"][3] < SCREEN[3])

    Tape.press = [(SHIFT - 9.5, screen), (SHIFT - 9, lambda: desk.send("/teach", track=who("fan"), player=None)), (SHIFT - 8.5, lambda: desk.send("/teach", track=who(0), player=0)),
                  (SHIFT - 8, lambda: desk.send("/teach", track=who(1), player=1)), (SHIFT - 0.5, begin(desk)), *((SHIFT + t, nobody_on_the_screen) for t in (5, 15, 30, 50)), (SHIFT + 41, referee)]
    show(desk, start=SHIFT - 10)
    v = done(desk)
    truth = [(t, n) for t, n in ((2, "Cora"), (9, "Cora"), (16, "Ben"), (23, "Ben"), (46, "Ben"), (53, "Ben"), (60, "Cora"), (67, "Cora"))]
    for s in v["shots"]:
        print("   ", round(s["time"] - SHIFT), s["status"], s["name"], s["predicted"] and (s["predicted"]["player"], s["predicted"]["source"]), s["who"].get("code"), s["who"].get("why"))
    r = report(f"cycle 2, referee {'lost for a while' if lost else 'always in view'}, camera alone:", v, truth)
    assert not problems and r["shots"] == 8 and r["wrong"] == 0 and r["right"] >= (5 if lost else 7)
    assert len(asked["referee"]) == 1 and "white gloves" in asked["referee"][0][1]
    assert all(s["confirmed"] is None for s in v["shots"]) and v["score"] == [0, 0]
    # the operator closes what is open, and one undo takes one step back
    names = {n: i for i, n in enumerate(("Cora", "Ben"))}
    fixes = 0
    for s, (_, name) in zip(v["shots"], truth):
        if s["player"] is None:
            desk.send(f"/shots/{s['id']}", method="patch", player=names[name], reason="seen on the video")
            fixes += 1
    v = desk.book.view(m)
    r = report(f"cycle 2, after {fixes} answers of the operator:", v, truth)
    assert r["right"] == 8 and r["unknown"] == 0
    kept = desk.book.samples(m)
    assert len({(s["shot"], s["kind"]) for s in kept}) == len(kept)  # nothing twice
    if fixes:
        desk.send(f"/matches/{m}/undo", sure=True)
        assert sum(s["player"] is None for s in desk.book.view(m)["shots"]) == 1
    print("cycle 2, the referee was proposed because of:", asked["referee"][0][1])


# ---------------------------------------------------------------- 3. failures


class Side(Tape):
    LENGTH = SHIFT + 73
    broken = None

    def sample(self, t):
        if self.broken and self.begin + t >= self.broken[0]:
            raise ValueError(self.broken.pop() and "The camera stopped answering")
        return super().sample(t)


def tables(app, m):
    """Match number, rack, shot in the rack and player from the page, CSV, Excel and JSON."""
    import openpyxl

    web = app.test_client()
    get = lambda f: web.get(f"/api/v1/matches/{m}/{f}", base_url=BASE)
    names = lambda n: n or "Unknown"
    page = [(s["n"], s["rack"], s["rack_shot"], names(s["name"])) for s in app.book.view(m)["shots"]]
    pick = lambda rows, head: [(int(r[head.index("Shot")]), int(r[head.index("Rack")]), int(r[head.index("Rack shot")]), names(r[head.index("Player")])) for r in rows]
    rows = list(csv.reader(io.StringIO(get("shots.csv").get_data(as_text=True).lstrip("\ufeff"))))
    cells = list(openpyxl.load_workbook(io.BytesIO(get("shots.xlsx").data))["Shots"].iter_rows(values_only=True))
    out = json.loads(get("export.json").data)
    return page, pick(rows[1:], rows[0]), pick(cells[1:], list(cells[0])), [(s["n"], s["rack"], s["rack_shot"], names(s["name"])) for s in out["shots"]]


def test_cycle_3_failures_and_another_angle(desk, monkeypatch, tmp_path):
    monkeypatch.setattr(arena_capture, "Clip", Side)
    m = desk.send("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")], race=3)["id"]
    film.teach(desk.live.shooter.shirts)
    quiet = dict(settings=dict(replay="off"))
    Side.broken = [SHIFT + 12]
    show(desk, start=SHIFT, phase="playing", **quiet)
    wait(lambda: not desk.live.running, 60)
    assert "stopped answering" in desk.live.problem and len(desk.book.view(m)["shots"]) == 2  # said in words, and nothing is lost
    # again from there; then the program ends right after the 9, before anybody confirmed the rack
    Side.broken = [SHIFT + 27]
    show(desk, start=SHIFT + 12, phase="playing", **quiet)
    wait(lambda: not desk.live.running, 60)
    v = desk.book.view(m)
    assert len(v["shots"]) == 4 and v["score"] == [0, 0] and v["racks"][0]["state"] == "candidate"
    desk.live.stop()
    desk.book.close()

    app = server.create(tmp_path / "d", videos=tmp_path / "v")
    app.send = lambda path, ok=True, method="post", **d: answer(getattr(app.test_client(), method)("/api/v1" + path, json=d, headers=W, base_url=BASE), ok)
    app.state = lambda: app.test_client().get("/api/v1/state", base_url=BASE).get_json()
    try:
        Side.broken = None
        assert app.book.view(m)["racks"][0]["state"] == "candidate" and app.book.view(m)["score"] == [0, 0]  # still asked after the restart
        # the camera now stands at a corner: old shirts of the view from above are not used for it
        show(app, start=SHIFT + 27, phase="playing", layout="angled", **quiet)
        v = done(app)
        assert len(v["shots"]) == 8 and [(s["rack"], s["rack_shot"]) for s in v["shots"]] == [t[:2] for t in Film.TRUTH]
        truth = [(t, n) for t, n in ((2, "Ana"), (9, "Ana"), (16, "Ben"), (23, "Ben"), (46, "Ben"), (53, "Ben"), (60, "Ana"), (67, "Ana"))]
        r = report("cycle 3, camera alone:", v, truth)
        assert r["wrong"] == 0
        for _ in range(2):  # pressed twice
            app.send(f"/matches/{m}/rack", action="close", winner=1, shot=v["shots"][3]["id"])
        assert app.book.view(m)["score"] == [0, 1] and len(app.book.view(m)["shots"]) == 8
        assert not any(s["clip"] for s in v["shots"]) and not list((tmp_path / "d" / "replays").rglob("*.jpg"))  # recording was off
        a, *others = tables(app, m)
        assert len(a) == 8 and all(o == a for o in others)
    finally:
        app.live.stop()
        app.book.close()
