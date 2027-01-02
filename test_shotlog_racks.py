"""Racks: when one ends, who gets the point, when the next begins, and what can go wrong in between."""

import io
import json
import random
import sqlite3
import threading
import time

import pytest

from shotlog import live, server
from shotlog.book import Book, Review
from shotlog.rack import TableWatch, formation
from simulation import RACK, SPREAD
from test_shotlog_book import FOUR, PAIR, camera

W = {"X-Shotlog": "1"}
BASE = "http://127.0.0.1:5030"


@pytest.fixture
def book(tmp_path):
    b = Book(tmp_path / "log.db")
    yield b
    b.close()


def new(book, players=PAIR, **more):
    return book.start(dict(players=players, race=3) | more)


def seven(book, m):
    """Seven shots of rack 1. Ana wins it on the last one."""
    for player, pots in ((0, [1]), (0, [2]), (0, []), (1, [3]), (1, []), (0, [4, 5]), (0, [9])):
        camera(book, m, player, pots, first=min(book.view(m)["remaining"]))


# ---------------------------------------------------------------- closing a rack


def test_a_potted_nine_waits_for_the_operator_and_gives_no_point_yet(book):
    m = new(book)
    seven(book, m)
    v = book.view(m)
    assert v["score"] == [0, 0] and v["stage"] == "end_candidate" and v["waiting_racks"] == [1]
    assert v["racks"][0]["state"] == "candidate" and v["racks"][0]["suggested_winner"] == 0


def test_confirming_gives_exactly_one_point_however_often_it_is_pressed(book):
    m = new(book)
    seven(book, m)
    shot = book.view(m)["racks"][0]["last"]
    for _ in range(3):
        book.close_rack(m, 0, shot)
    v = book.view(m)
    assert v["score"] == [1, 0] and v["stage"] == "rack_closed" and v["waiting_racks"] == []
    assert len(book.changes(m)) == 1 and v["stats"][0]["racks"] == 1


def test_automatic_racks_must_be_chosen_and_only_clear_ones_count(book):
    m = new(book, transitions="auto")
    camera(book, m, 0, [9], first=1)
    camera(book, m, 0, [9])  # nobody saw which ball was hit first
    v = book.view(m)
    assert v["score"] == [1, 0] and v["waiting_racks"] == [2]
    with pytest.raises(ValueError):
        new(book, transitions="guess")


def test_a_match_from_before_this_version_keeps_its_score(book):
    m = new(book)
    camera(book, m, 0, [9], first=1)
    old = {k: v for k, v in book.setup(m).items() if k not in ("transitions", "on_table")}
    with book.db:
        book.db.execute("update match set setup=? where id=?", (json.dumps(old), m))
    assert book.view(m)["score"] == [1, 0]


def test_an_early_nine_is_an_end_and_a_nine_with_a_scratch_is_not(book):
    m = new(book)
    camera(book, m, 0, [9], first=1)
    assert book.view(m)["stage"] == "end_candidate"
    m = new(book)
    camera(book, m, 0, [9], scratch=True)
    v = book.view(m)
    assert v["stage"] == "playing" and v["rack"] == 1 and 9 in v["remaining"]


def test_an_unknown_winner_gets_no_guessed_point_even_after_the_next_break(book):
    m = new(book)
    camera(book, m, None, [9], first=1)
    camera(book, m, 1, [1], first=1)
    v = book.view(m)
    assert v["score"] == [0, 0] and v["waiting_racks"] == [1] and v["rack"] == 2 and v["shots"][1]["break"]
    book.close_rack(m, 1, v["shots"][0]["id"])
    v = book.view(m)
    assert v["score"] == [0, 1] and v["shots"][0]["name"] == "Ben"  # one click names the winner and the last shooter


def test_the_operator_can_refuse_a_rack_end(book):
    m = new(book)
    seven(book, m)
    book.reject_rack(m, book.view(m)["racks"][0]["last"])
    v = book.view(m)
    assert v["rack"] == 1 and v["stage"] == "playing" and v["remaining"] == [6, 7, 8, 9]


def test_a_missed_rack_end_is_repaired_afterwards(book):
    """The 9 was never seen going down, so the next break was logged in the old rack."""
    m = new(book)
    camera(book, m, 0, [1]), camera(book, m, 0, []), camera(book, m, 0, [2])
    second = book.view(m)["shots"][1]["id"]
    with pytest.raises(Review) as asked:
        book.close_rack(m, 0, second, sure=False)
    assert asked.value.effects["moved"] == [3] and asked.value.effects["score_after"] == [1, 0]
    assert book.view(m)["rack"] == 1 and book.changes(m) == []  # nothing was written
    book.close_rack(m, 0, second, sure=True)
    s = book.view(m)["shots"]
    assert [(x["rack"], x["rack_shot"], x["n"], x["break"]) for x in s] == [(1, 1, 1, True), (1, 2, 2, False), (2, 1, 3, True)]


def test_undo_takes_back_a_confirmation(book):
    m = new(book)
    seven(book, m)
    book.close_rack(m, 0)
    book.undo(m)
    assert book.view(m)["score"] == [0, 0] and book.view(m)["stage"] == "end_candidate"


def test_points_stop_at_the_race(book):
    m = new(book, race=1)
    for _ in range(2):
        camera(book, m, 0, [9], first=1)
        book.close_rack(m, 0)
    v = book.view(m)
    assert v["score"] == [1, 0] and v["winner"] == 0 and v["stage"] == "match_complete" and v["stats"][0]["racks"] == 1


# ---------------------------------------------------------------- numbers, history and tables


def test_seven_shots_and_the_next_break_are_eight_rows_with_one_in_the_new_rack(book):
    m = new(book)
    seven(book, m)
    book.close_rack(m, 0)
    camera(book, m, 0, [1], first=1)
    v = book.view(m)
    current = [s for s in v["shots"] if s["rack"] == v["rack"]]
    assert len(v["shots"]) == 8 and len(current) == 1 and v["score"] == [1, 0]
    assert (current[0]["rack_shot"], current[0]["n"], current[0]["match_shot"], current[0]["break"]) == (1, 8, 8, True)
    assert [s["id"] for s in v["shots"]] == sorted(s["id"] for s in v["shots"])


def test_a_break_is_described(book):
    m = new(book)
    camera(book, m, 1, [2, 4], first=1, t=12.0)
    b = book.view(m)["racks"][0]["break_shot"]
    assert (b["player"], b["time"], b["balls"], b["scratch"], b["remaining"], b["outcome"], b["speed"]) == (
        1, 12.0, [2, 4], False, [1, 3, 5, 6, 7, 8, 9], "pot", None)


def test_a_match_joined_in_the_middle_has_no_invented_break(book):
    m = new(book, on_table=[4, 7, 9])
    camera(book, m, 0, [4], first=4)
    v = book.view(m)
    assert not v["shots"][0]["break"] and v["racks"][0]["break_shot"] is None and v["remaining"] == [7, 9] and not v["shots"][0]["check"]
    assert v["stats"][0]["breaks"] == 0
    for bad in ([], [0], [3, 3], "49"):
        with pytest.raises(ValueError):
            new(book, on_table=bad)


@pytest.mark.parametrize("breaks, players, order", [
    ("winner", PAIR, [0, 1, 1]), ("loser", PAIR, [0, 0, 0]), ("alternate", PAIR, [0, 1, 0]), ("alternate", FOUR, [0, 1, 2])])
def test_who_breaks_next(book, breaks, players, order):
    m = new(book, players, breaks=breaks, first=0, race=9)
    seen = []
    for winner in (1, 1, 1):
        seen.append(book.view(m)["next"])
        camera(book, m, winner, [9], first=1)
        book.close_rack(m, winner)
    assert seen == order


def test_partners_take_turns_when_the_losing_team_breaks(book):
    m = new(book, FOUR, breaks="loser", first=0)
    camera(book, m, 0, []), camera(book, m, 1, [9], first=1)
    book.close_rack(m, 1)
    assert book.view(m)["next"] == 2  # Ana had the last turn of her team, so Cy breaks


def test_a_late_correction_asks_before_it_moves_later_shots(book):
    m = new(book)
    seven(book, m)
    book.close_rack(m, 0)
    camera(book, m, 0, [1], first=1)
    nine = book.view(m)["shots"][6]["id"]
    with pytest.raises(Review):
        book.edit(nine, dict(foul="Scratch", rack_end=None), sure=False)
    assert book.view(m)["score"] == [1, 0]
    book.edit(nine, dict(note="nice"), sure=False)  # nothing moves, so nothing is asked


def test_every_table_says_the_same(book):
    import openpyxl

    m = new(book, [dict(name="=1+1", shirt="red"), PAIR[1]])
    seven(book, m)
    book.close_rack(m, 0)
    camera(book, m, 1, [1], first=1)
    v = json.loads(json.dumps(book.export(m)))
    rows = book.csv(m).splitlines()
    sheets = openpyxl.load_workbook(io.BytesIO(book.excel(m)))
    head = rows[0].split(",")
    cells = list(sheets["Shots"].iter_rows(values_only=True))
    assert len(v["shots"]) == len(rows) - 1 == len(cells) - 1 == 8 and head == list(cells[0])
    for k, key in (("Shot", "n"), ("Rack", "rack"), ("Rack shot", "rack_shot"), ("Shot ID", "id")):
        at = head.index(k)
        assert [s[key] for s in v["shots"]] == [int(r.split(",")[at]) for r in rows[1:]] == [c[at] for c in cells[1:]]
    assert cells[1][3] == "'=1+1" and sheets["Racks"]["C2"].value == "'=1+1" and v["changes"]


# ---------------------------------------------------------------- seeing the table


def near(balls, seed=0, by=0.0015):
    rng = random.Random(seed)
    return [(n, x + rng.gauss(0, by), y + rng.gauss(0, by)) for n, (x, y) in balls.items()]


def test_a_rack_is_nine_balls_in_a_diamond_in_either_direction():
    for seed in range(50):
        assert formation(near(RACK, seed), 9 / 16)
        assert formation([(n, y * 9 / 16, x * 16 / 9) for n, x, y in near(RACK, seed)], 9 / 16)
        assert formation(near(RACK, seed)[1:], 9 / 16)  # one ball hidden
    assert not formation(near(RACK)[:7], 9 / 16) and not formation([], 9 / 16)


def test_scattered_balls_are_never_a_rack():
    assert not formation(near(SPREAD), 9 / 16)
    for seed in range(3000):
        rng = random.Random(seed)
        wide = rng.choice([0.6, 0.1, 0.05])
        assert not formation([(n, 0.5 + rng.uniform(-wide, wide) / 2, 0.5 + rng.uniform(-wide, wide)) for n in range(1, 10)], 9 / 16), seed


def watch(looks, step=0.2):
    w, out = TableWatch(), []
    for k, now in enumerate(looks):
        if now is not None:
            out += [(e, round(k * step, 1)) for e in w.update(dict(t=k * step, ready=True, moving=False, pockets=6) | now, 9 / 16)]
    return [e for e, _ in out]


CUE = [(0, 0.3, 0.5)]


def test_a_new_rack_must_stand_still_for_a_while():
    full = dict(balls=near(RACK) + CUE)
    assert watch([full] * 30) == ["formed"]
    assert watch([full] * 10) == []
    assert watch(([full] * 10 + [None] * 8) * 5) == []  # the picture stalls again and again
    assert watch([dict(balls=near(RACK, k, 0.004)) if k % 4 else dict(balls=near(SPREAD)) for k in range(60)]) == []
    assert watch([full | dict(moving=True)] * 60) == []


def test_an_empty_table_needs_a_clear_view_of_the_table():
    empty = dict(balls=[])
    assert watch([empty] * 30) == ["empty"] == watch([dict(balls=CUE)] * 30)
    assert watch([empty | dict(pockets=0)] * 60) == []  # a covered lens or a black picture
    assert watch([empty | dict(ready=False)] * 60) == []


# ---------------------------------------------------------------- the running logger


@pytest.fixture
def app(tmp_path):
    a = server.create(tmp_path / "data", videos=tmp_path, practice=True)
    yield a
    a.live.stop()
    a.book.close()


@pytest.fixture
def web(app):
    c = app.test_client()

    def go(path, data=None, method=None, code=200):
        method = method or ("GET" if data is None else "POST")
        r = c.open("/api/v1" + path, method=method, json=data, headers=W, base_url=BASE)
        assert r.status_code == code, r.get_data(as_text=True)
        return r.get_json() if r.is_json else r.get_data()

    return go


def logging(app, web, **more):
    m = web("/matches", dict(players=PAIR, race=3) | more)["id"]
    app.live.config = dict(phase="playing", start=0, labels={})
    app.live.refresh()
    return m


def show(app, balls, start, seconds=6.0, **more):
    for k in range(int(seconds * 5)):
        t = start + k / 5
        app.live.config["table_now"] = dict(t=t, ready=True, moving=False, pockets=6, balls=balls) | more
        app.live.publish(b"", {}, None, t, False)


def finished(n, t, pots=(), first=1, moved=True, **more):
    paths = {"cue_ball": [[t, 0.6, 0.5]]} | ({"1_ball": [[t, 0.5, 0.4]]} if moved else {})
    return dict(kind="Auto", capture_id=n, time=t, duration=2.0, pots=list(pots), first=first, paths=paths, pocket_entries={},
                rest={"cue_ball": (0.3, 0.5)} | {f"{k}_ball": v for k, v in RACK.items()}) | more


def test_nothing_is_logged_until_the_new_rack_stands(app, web):
    m = logging(app, web)
    app.live.record(finished("a", 5.0, [9]))
    assert app.live.config["phase"] == "break" and web("/state")["stage"] == "end_candidate"
    show(app, near(SPREAD), 10)
    assert app.live.config["phase"] == "break"
    web(f"/matches/{m}/rack", dict(action="close", winner=0, shot=1))
    assert web("/state")["stage"] == "waiting_for_setup"
    show(app, near(RACK), 30)
    assert app.live.config["phase"] == "playing" and web("/state")["stage"] == "ready_for_break"
    app.live.record(finished("b", 40.0, [1]))
    v = web("/state")
    assert v["stage"] == "playing" and v["match"]["shots"][-1]["rack_shot"] == 1 and v["match"]["score"] == [1, 0]


def test_a_full_rack_never_decides_who_won(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, [9]))
    show(app, near(RACK), 10)
    v = web("/state")
    assert app.live.config["phase"] == "playing" and v["match"]["score"] == [0, 0] and v["match"]["waiting_racks"] == [1]


def test_a_new_rack_after_a_missed_nine_starts_rack_two_and_asks_who_won(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, [1]))
    show(app, near(RACK), 10)
    app.live.record(finished("b", 30.0, [2]))
    v = web("/state")["match"]
    assert [(s["rack"], s["rack_shot"]) for s in v["shots"]] == [(1, 1), (2, 1)] and v["score"] == [0, 0] and v["waiting_racks"] == [1]


def test_an_empty_table_only_asks(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, [1]))
    show(app, [], 10)
    v = web("/state")
    assert v["missed"]["kind"] == "empty" and v["match"]["rack"] == 1 and v["match"]["waiting_racks"] == []
    web("/rack", dict(action="dismiss"))
    assert web("/state")["missed"] is None


def test_a_covered_lens_and_a_cleared_break_do_nothing(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, [1]))
    show(app, [], 10, pockets=0)
    show(app, [], 20, ready=False)
    assert web("/state")["missed"] is None and web("/state")["match"]["rack"] == 1


def test_a_nine_that_is_still_on_the_table_is_questioned(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, [9]))
    show(app, [(9, 0.7, 0.7), (4, 0.5, 0.5)], 7.2, 4)
    assert "The 9 is still on the table" in web("/state")["match"]["shots"][0]["check"]


def test_moving_the_cue_ball_before_the_break_is_not_a_shot(app, web):
    logging(app, web)
    app.live.record(finished("a", 5.0, moved=False, first=None))
    s = web("/state")
    assert s["match"]["shots"] == [] and "not logged" in s["notes"][-1]["text"]
    app.live.record(finished("b", 9.0))
    assert web("/state")["match"]["shots"][0]["break"]


def test_the_same_event_is_logged_once(app, web):
    m = logging(app, web)
    for _ in range(3):
        app.live.record(finished("a", 5.0, [1]))
    assert len(web(f"/matches/{m}")["shots"]) == 1


def test_a_failed_write_is_tried_again_and_reported(app, web, monkeypatch):
    m = logging(app, web)
    real, broken = app.book.add_camera, [True]

    def sometimes(*a):
        if broken[0]:
            raise sqlite3.OperationalError("disk full")
        return real(*a)

    monkeypatch.setattr(app.book, "add_camera", sometimes)
    app.live.record(finished("a", 5.0, [1]))
    app.live.record(finished("b", 9.0, [2], first=2))
    assert web(f"/matches/{m}")["shots"] == [] and "could not be saved" in web("/state")["problem"]
    broken[0] = False
    app.live.publish(b"", {}, None, 10, False)
    assert [s["time"] for s in web(f"/matches/{m}")["shots"]] == [5.0, 9.0] and web("/state")["problem"] == ""


def test_a_restart_between_racks_still_waits_for_the_balls(app, web, tmp_path, monkeypatch):
    logging(app, web)
    app.live.record(finished("a", 5.0, [9]))
    monkeypatch.setattr(live, "run", lambda config, stop, *a: stop.wait(20))
    again = server.create(tmp_path / "data", videos=tmp_path, practice=True)
    try:
        r = again.test_client().post("/api/v1/capture", json=dict(phase="playing", sources=["0"], live=True), headers=W, base_url=BASE)
        assert r.status_code == 200
        s = again.live.state()
        assert s["phase"] == "break" and s["stage"] == "end_candidate" and again.book.view(again.live.match)["waiting_racks"] == [1]
    finally:
        again.live.stop()
        again.book.close()


def test_rack_buttons_through_the_api(app, web):
    m = logging(app, web)
    app.live.record(finished("a", 5.0, [9]))
    app.live.record(finished("b", 25.0, [1]))
    first = web(f"/matches/{m}")["shots"][0]["id"]
    assert web(f"/matches/{m}/rack", dict(action="close", winner=1, shot=first))["score"] == [0, 1]
    r = web(f"/matches/{m}/rack", dict(action="reject", shot=first), code=409)
    assert r["review"]["moved"] == [2] and "rack" in r["error"]
    assert web(f"/matches/{m}/rack", dict(action="reject", shot=first, sure=True))["rack"] == 1
    for bad in (dict(action="close", winner=4), dict(action="steal"), dict(action="close", winner=0, shot=999)):
        web(f"/matches/{m}/rack", bad, code=400)
    assert web(f"/matches/{m}/undo", {}, code=409)["review"]["moved"] == [2]
    assert web(f"/matches/{m}/undo", dict(sure=True))["score"] == [0, 1]
    for name in ("shots.csv", "shots.xlsx", "export.json"):
        assert web(f"/matches/{m}/{name}")


def test_shirts_stay_taught_through_a_new_rack(app, web):
    logging(app, web)
    for shirt in (0, 1):
        for k in range(6):
            app.live.shooter.shirts.teach(shirt, [shirt, 1 - shirt] + [0] * 25)
    app.live.record(finished("a", 5.0, [9]))
    show(app, near(RACK), 10)
    assert app.live.shooter.shirts.counts() == [6, 6]


# ---------------------------------------------------------------- two racks through the real loop


@pytest.mark.parametrize("fps, players", [(30, PAIR), (12, PAIR), (50, FOUR)])
def test_two_whole_racks_through_the_capture_loop(tmp_path, monkeypatch, fps, players):
    import arena_capture
    from qa.shotlog_film import film

    film.install(monkeypatch.setattr, arena_capture)
    monkeypatch.setattr(film.Film, "FPS", fps)
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "two-racks.mp4").write_bytes(b"")
    app = server.create(tmp_path / "d", videos=tmp_path / "v")
    try:
        c = app.test_client()
        send = lambda p, **d: c.post("/api/v1" + p, json=d, headers=W, base_url=BASE)
        m = send("/matches", players=players, race=3).get_json()["id"]
        film.teach(app.live.shooter.shirts)
        assert send("/capture", phase="playing", sources=["two-racks.mp4"], fast=True).status_code == 200
        for _ in range(2400):
            if not app.live.running:
                break
            time.sleep(0.02)
        assert app.live.problem == "" and not app.live.running
        v = app.book.view(m)
        if players is FOUR:  # partners in one shirt: the team is right, and the player is asked for
            assert [(s["rack"], s["rack_shot"], s["name"], s["team"]) for s in v["shots"]] == [(r, n, None, "Ana Ben".split().index(who)) for r, n, who, *_ in film.TRUTH]
            assert all("wear the same shirt" in s["check"][0] for s in v["shots"])
            return
        assert [(s["rack"], s["rack_shot"], s["name"], s["result"], s["break"]) for s in v["shots"]] == film.TRUTH
        assert v["waiting_racks"] == [1, 2] and v["score"] == [0, 0]
        for r in v["racks"][:2]:
            app.book.close_rack(m, r["suggested_winner"], r["last"])
        assert app.book.view(m)["score"] == film.SCORE
    finally:
        app.live.stop()
        app.book.close()


def test_a_long_match_stays_quick_and_never_shows_an_old_view(book):
    m = new(book, race=50)
    path = {f"{n}_ball": [[k / 10, 0.5, 0.5] for k in range(150)] for n in range(1, 8)}
    for n in range(150):
        book.add_camera(m, dict(time=float(n), pots=[9] if n % 8 == 7 else [], first=1, paths=path), dict(player=n % 2, score=1))
    book.view(m)
    start = time.perf_counter()
    for _ in range(20):
        book.view(m)
    assert time.perf_counter() - start < 0.5
    first = book.view(m)["shots"][7]["id"]
    with pytest.raises(Review):
        book.reject_rack(m, first, sure=False)
    assert book.view(m)["shots"][8]["rack"] == 2
    book.reject_rack(m, first, sure=True)
    assert book.view(m)["shots"][8]["rack"] == 1
    book.undo(m)
    assert book.view(m)["shots"][8]["rack"] == 2


def test_a_locked_log_does_not_stop_the_camera(app, web, monkeypatch):
    m = logging(app, web)
    app.live.record(finished("a", 5.0, [1]))
    real = app.book.close_rack
    monkeypatch.setattr(app.book, "close_rack", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    show(app, near(RACK), 10)
    assert web(f"/matches/{m}")["rack"] == 1 and "could not be saved" in web("/state")["problem"]
    monkeypatch.setattr(app.book, "close_rack", real)
    show(app, near(RACK), 16, 1)
    assert web(f"/matches/{m}")["rack"] == 2 and web("/state")["problem"] == ""


def test_placement_during_racking_and_real_break(app, web):
    logging(app, web, first=0)
    positions = {"cue_ball": [.7893, .5689], "8_ball": [.3469, .5148], "9_ball": [.3341, .5033],
                 "1_ball": [.3589, .503], "2_ball": [.309, .5046], "3_ball": [.3216, .5163],
                 "7_ball": [.3466, .4906], "5_ball": [.3342, .4788], "4_ball": [.3215, .4915], "6_ball": [.3348, .5292]}
    event = finished("place", 412.6, first=None)
    event.update(rest=positions, paths={"cue_ball": [[412.7,.7274,.5449],[412.8,.6975,.5339],[412.9,.6762,.5225],[413,.664,.5129]],
                                        "6_ball": [[413.1,.3338,.5046],[413.2,.3345,.5291]]})
    app.live.record(event)
    assert not web("/state")["match"]["shots"]
    app.live.record(finished("break", 421.5, [1]))
    assert web("/state")["match"]["shots"][0]["break"]


def test_hand_placement_preserves_turn_and_clean_miss_counts(app, web):
    logging(app, web, first=0)
    app.live.record(finished("scratch", 1, scratch=True))
    assert web("/state")["detection"]["hand"]
    event = finished("put", 6, first=None, moved=False)
    event["rest"] = {"cue_ball": [.3,.5], "2_ball": [.8,.4]}
    event["paths"]["cue_ball"] = [[6,.33,.5],[6.1,.36,.5]]
    app.live.record(event)
    assert web("/state")["match"]["next"] == 1
    app.live.record(event | dict(capture_id="miss", aim=1, time=10))
    state = web("/state")
    assert not state["detection"]["hand"] and state["match"]["next"] == 0
    assert len(state["match"]["shots"]) == 2


def test_manual_detection_and_false_shot_undo(app, web):
    m = logging(app, web, first=0)
    for mode in ("hand", "rack"):
        web("/detection", dict(mode=mode))
        app.live.record(finished(mode, 2))
        assert not web("/state")["match"]["shots"]
    web("/detection", dict(mode="ready"))
    app.live.record(finished("false", 4, first=None, moved=False))
    state = web("/state")
    assert state["detection"]["mode"] == "auto"
    shot = state["match"]["shots"][0]["id"]
    web(f"/shots/{shot}/false", {})
    state = web("/state")
    assert state["detection"]["examples"] == 1 and not state["match"]["shots"]
    web(f"/matches/{m}/undo", {})
    state = web("/state")
    assert state["detection"]["examples"] == 0 and len(state["match"]["shots"]) == 1


def test_smart_review_preserves_turn_and_learns_across_matches(app, web):
    m = logging(app, web, first=0)
    app.live.record(finished("first", 10, [1]))
    before = web("/state")["match"]
    event = finished("six", 189.3, moved=False, first=None)
    event["rest"] = {"cue_ball": [.7226, .7417], "2_ball": [.1, .5]}
    event["paths"]["cue_ball"] = [[189.4,.7711,.6499],[189.5,.7786,.6236],
                                  [189.6,.7821,.6043],[189.7,.7837,.5916],[189.9,.7861,.579]]
    app.live.record(event)
    after = web("/state")["match"]
    for field in ("next", "score", "stats", "shots", "racks", "remaining"):
        assert after[field] == before[field]
    shot = after["movements"][0]["id"]
    assert web(f"/shots/{shot}")["paths"] == event["paths"]
    web(f"/movements/{shot}", dict(decision="valid"))
    assert web("/state")["match"]["next"] == 1
    web(f"/movements/{shot}", dict(decision="placement"), code=400)
    web(f"/matches/{m}/undo", {})
    web(f"/movements/{shot}", dict(decision="placement"))
    assert not web("/state")["match"]["movements"]
    logging(app, web, first=0)
    assert web("/state")["detection"]["examples"] == 1
    app.live.record(finished("first2", 10, [1]))
    app.live.record(event | dict(capture_id="repeat"))
    assert not web("/state")["match"]["movements"]
    web("/placement/reset", dict(confirm=True))
    assert not web("/state")["detection"]["examples"]


def test_local_glove_and_cue_tip_evidence():
    import cv2
    import numpy as np
    from shotlog.placement import CueWatch
    watch = CueWatch()
    blank = np.full((240, 400, 3), (100, 120, 90), np.uint8)
    dets = [{"class":"cue_ball", "bbox":[.485,.475,.515,.525]}]
    watch.observe(blank, dets, 1)
    assert watch.hand_at < 0
    hand = blank.copy()
    cv2.rectangle(hand,(208,110),(230,130),(220,220,220),-1)
    watch.observe(hand,dets,2)
    assert watch.hand_at == 2
    for t, x in [(3,180),(3.1,192)]:
        frame = blank.copy()
        cv2.line(frame,(130,120),(x,120),(20,20,20),3)
        watch.observe(frame,dets,t)
    assert watch.strike_at == 3.1


def test_pickup_without_previous_foul_and_settling(app, web):
    logging(app, web, first=1)
    def see(t, balls):
        app.live.observe_cue(dict(t=t, balls=balls, ready=True, pockets=6))
    see(0, [(0, .2, .4)])
    app.live.overlap_at = .15
    see(.2, [])
    assert app.live.placing
    see(.5, [(0, .55, .6)])
    assert app.live.pickup_at == .5
    see(.6, [(0, .55, .6)])
    see(1.2, [(0, .55, .6)])
    assert not app.live.placing
    state = web("/state")["match"]
    assert state["next"] == 1 and not state["shots"]
