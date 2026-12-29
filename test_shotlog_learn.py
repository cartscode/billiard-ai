"""Predictions, the correction log, and what a correction teaches. Shirts are numbers here; no camera or network."""

import json
import sqlite3

import numpy as np
import pytest

from shotlog import server
from shotlog.book import Book
from shotlog.shirts import look
from test_shotlog_book import FOUR, PAIR, camera
from test_shotlog_hard import AT_CUE, BLUE, GREEN, RED, dressed, shirts
from test_shotlog_server import W

BASE = "http://127.0.0.1:5030"


@pytest.fixture
def book(tmp_path):
    b = Book(tmp_path / "log.db")
    yield b
    b.close()


def new(book, players=PAIR, **more):
    return book.start(dict(players=players, race=3) | more)


def unknown(book, m, t, guess=None, pots=(), team=None, **who):
    facts = dict(capture_id=f"u{t}", time=float(t), pots=list(pots), first=min(book.view(m)["remaining"]), who=dict(code="shirt", why="unclear", guess=guess) | who)
    return book.add_camera(m, facts, dict(player=None, team=team, score=0, why="unclear"))


def last(book, m):
    return book.view(m)["shots"][-1]


# ---------------------------------------------------------------- what is seen, expected, predicted and confirmed


def test_the_turn_is_a_prediction_and_not_a_detection(book):
    m = new(book)
    camera(book, m, 0, [1]), unknown(book, m, 50)
    s = last(book, m)
    assert (s["player"], s["seen"], s["expected"], s["status"]) == (None, None, 0, "predicted")
    assert s["predicted"] == dict(player=0, source="rules only", why="Ana made a ball and goes on", support=None)
    v = book.view(m)
    assert v["stats"][0]["shots"] == 1 and v["unknown_shots"] == 1 and v["predicted_shots"] == 1  # it counts for nobody
    book.edit(s["id"], dict(player=0))
    s = last(book, m)
    assert s["status"] == "confirmed" and s["predicted"] is None and book.view(m)["stats"][0]["shots"] == 2


def test_a_prediction_never_leads_to_the_next_one(book):
    m = new(book)
    camera(book, m, 0, [1]), unknown(book, m, 50), unknown(book, m, 60)
    a, b = book.view(m)["shots"][1:]
    assert a["predicted"]["player"] == 0 and b["predicted"] is None and b["status"] == "unknown" and "unclear" in b["check"][0]


def test_a_guess_from_the_pictures_and_the_turn_agree_or_are_shown_as_a_conflict(book):
    m = new(book)
    camera(book, m, 0, [1])
    see = lambda p: dict(player=p, source="shirt history", why="The same person showed this shirt 2.0 s before", support=0.7, track=3)
    unknown(book, m, 50, see(0))
    s = last(book, m)
    assert s["predicted"]["source"] == "combined" and "2.0 s" in s["predicted"]["why"] and "goes on" in s["predicted"]["why"] and s["predicted"]["support"] == 0.7
    book.edit(s["id"], dict(player=0, pots=[]))
    unknown(book, m, 60, see(0))
    s = last(book, m)
    assert s["predicted"] is None and s["status"] == "unknown" and any("suggest Ana" in c and "Ben" in c for c in s["check"])


def test_a_guess_without_a_known_turn_keeps_its_own_source(book):
    m = new(book)
    unknown(book, m, 50, dict(player=1, source="motion", why="x", support=0.5, track=1))
    assert last(book, m)["predicted"]["source"] == "motion"


def test_a_shot_in_doubt_does_not_settle_the_turn(book):
    m = new(book)
    camera(book, m, 0, [1], unsure_yellow="dim")
    assert book.view(m)["shots"][0]["check"]
    unknown(book, m, 50)
    assert last(book, m)["predicted"] is None and last(book, m)["expected"] == 0


def test_after_a_push_out_nobody_is_predicted(book):
    m = new(book)
    camera(book, m, 0, [1]), camera(book, m, 0, [])
    book.edit(last(book, m)["id"], dict(result="push"))
    unknown(book, m, 50)
    s = last(book, m)
    assert s["expected"] is None and s["predicted"] is None and book.view(m)["stats"][0]["misses"] == 0


def test_a_foul_passes_the_turn(book):
    m = new(book)
    camera(book, m, 0, [1], scratch=True), unknown(book, m, 50)
    assert last(book, m)["predicted"]["player"] == 1 and "fouled" in last(book, m)["predicted"]["why"]


def test_partners_in_one_shirt_get_the_team_and_a_predicted_partner(book):
    m = new(book, FOUR, order="turns")
    camera(book, m, 0, []), camera(book, m, 1, []), camera(book, m, 2, []), camera(book, m, 3, [])
    unknown(book, m, 50, team=0)
    s = last(book, m)
    assert s["team"] == 0 and s["player"] is None and s["predicted"]["player"] == 0 and s["predicted"]["source"] == "combined"
    unknown(book, m, 60, team=1)
    assert last(book, m)["predicted"] is None  # the shot before is only predicted


def test_an_unknown_partner_is_not_predicted(book):
    m = new(book, FOUR, order="turns")
    camera(book, m, 0, [])
    unknown(book, m, 50)
    s = last(book, m)
    assert s["predicted"] is None and s["status"] == "unknown"  # nobody knows who starts for the other team


@pytest.mark.parametrize("breaks, player", [("winner", 0), ("loser", 1), ("alternate", 1)])
def test_who_breaks_next_is_predicted_from_the_rule(book, breaks, player):
    m = new(book, breaks=breaks, first=0)
    camera(book, m, 0, [9])
    book.close_rack(m, 0)
    unknown(book, m, 50)
    assert last(book, m)["predicted"]["player"] == player and "break" in last(book, m)["predicted"]["why"]


def test_a_predicted_player_never_wins_a_rack(book):
    m = new(book, transitions="auto")
    camera(book, m, 0, [1]), unknown(book, m, 50, pots=[9])
    v = book.view(m)
    assert v["shots"][-1]["predicted"]["player"] == 0 and v["score"] == [0, 0] and v["waiting_racks"] == [1]


def test_the_tables_show_the_four_answers_apart(book):
    m = new(book)
    camera(book, m, 0, [1]), unknown(book, m, 50)
    head, *rows = [r.split(",") for r in book.csv(m).splitlines()]
    row = dict(zip(head, rows[1]))
    assert (row["Player status"], row["Seen by camera"], row["Expected by rules"], row["Predicted"], row["Predicted from"]) == ("predicted", "", "Ana", "Ana", "rules only")
    s = book.export(m)["shots"][1]
    assert s["predicted"]["player"] == 0 and s["seen"] is None and "predicted_first" in s


# ---------------------------------------------------------------- older logs


def test_an_older_log_is_upgraded_and_a_copy_is_kept(tmp_path):
    file = tmp_path / "shotlog.db"
    db = sqlite3.connect(file)
    db.executescript("""create table match (id text primary key, started text, setup text);
        create table shot (id integer primary key autoincrement, match text, pos real, source text, camera text, now text);
        create table change (id integer primary key autoincrement, match text, shot integer, at text, kind text, before text, after text, undone integer default 0);""")
    setup = dict(players=[dict(p, id="") for p in PAIR], race=3, order="shots", breaks="winner", first=None)
    now = dict(player=0, team=None, score=1, why="", pots=[dict(ball=1, pocket=None)], foul=None, result=None, note="", checked=False, deleted=False, again=[])
    db.execute("insert into match values ('m','2026-12-01T10:00:00',?)", (json.dumps(setup),))
    db.execute("insert into shot (match,pos,source,camera,now) values ('m',1,'camera',?,?)", (json.dumps(dict(facts=dict(time=3.0, first=1), first=now)), json.dumps(now)))
    db.execute("insert into change (match,shot,at,kind,before,after) values ('m',1,'2026-12-01T10:01:00','edit',?,?)", (json.dumps(now | dict(player=1)), json.dumps(now)))
    db.commit(), db.close()
    for _ in range(2):  # opening twice changes nothing more
        book = Book(file)
        v = book.view("m")
        assert v["shots"][0]["name"] == "Ana" and v["opening"]["decided"] and v["left_out"] == []
        assert [c["kind"] for c in book.corrections("m")] == ["player"] and book.corrections("m")[0]["changed"] == dict(player=[1, 0])
        book.close()
    copies = list(tmp_path.glob("shotlog.version-*"))
    assert len(copies) == 1
    db = sqlite3.connect(copies[0])
    assert db.execute("select count(*) from shot").fetchone() == (1,) and "uid" not in [r[1] for r in db.execute("pragma table_info(change)")]
    db.close()


def test_a_newer_log_is_not_opened(tmp_path):
    Book(tmp_path / "a.db").close()
    db = sqlite3.connect(tmp_path / "a.db")
    db.execute("pragma user_version=99"), db.close()
    with pytest.raises(ValueError, match="newer"):
        Book(tmp_path / "a.db")


# ---------------------------------------------------------------- through the page's API


@pytest.fixture
def app(tmp_path):
    a = server.create(tmp_path / "d", videos=tmp_path / "v")
    yield a
    a.live.stop()
    a.book.close()


@pytest.fixture
def web(app):
    def call(path, ok=True, method=None, headers={}, **d):
        r = app.test_client().open("/api/v1" + path, method=method or ("POST" if d else "GET"), json=d or None, headers=W | headers, base_url=BASE)
        assert (r.status_code < 400) == ok, r.get_json()
        return r.get_json()

    return call


def match(app, web, *colors, **more):
    m = web("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")], race=3, **more)["id"]
    colors = colors or (RED, BLUE)
    app.live.shooter.shirts = shirts(*colors)
    app.live.shooter.layout = "overhead"
    app.live.choose()
    app.live.config = dict(start=0, shown=["0"])
    return m


def shot(app, m, t, color, player=None, lean=None, line=True, layout="overhead", **more):
    who = dict(code="" if player is not None else "shirt", why="", sample=dressed(color).round(4).tolist() if color else None, line=line, layout=layout, lean=lean, track=4,
               box=[0.1, 0.1, 0.2, 0.2], shares={})
    left = app.book.view(m)["remaining"]
    return app.book.add_camera(m, dict(capture_id=f"s{t}", time=float(t), pots=[], first=min(left), who=who, session="game.mp4", recording="game.mp4") | more,
                               dict(player=player, team=None, score=0.8 if player is not None else 0, why=""))


def test_a_correction_with_a_clear_picture_helps_at_once(app, web):
    m = match(app, web)
    s = shot(app, m, 5, RED)
    before = len(app.live.shooter.shirts.rows[0])
    r = web(f"/shots/{s}", method="PATCH", player=0, reason="light was bad", headers={"X-Operator": "Robin%20S"})
    assert r["lesson"]["used"] and "Ana" in r["lesson"]["why"] and len(app.live.shooter.shirts.rows[0]) == before + 1
    row, = web("/corrections?match=" + m)
    assert row["by"] == "Robin S" and row["note"] == "light was bad" and row["kind"] == "player" and row["player"] == "Ana" and row["camera"] == "overhead"
    assert row["seen"] is None and row["was"] == "unknown" and row["event"] == "s5" and row["evidence"]["track"] == 4 and row["samples"][0]["state"] == "waiting"
    assert row["changed"]["player"] == [None, 0] and row["replay"] is False and (row["rack"], row["rack_shot"], row["n"], row["time"]) == (1, 1, 1, 5.0)


def test_the_picture_of_the_wrong_person_is_not_learned(app, web):
    """The camera boxed the one in blue. The operator says that Ana, in red, played."""
    m = match(app, web)
    s = shot(app, m, 5, BLUE, player=1)
    r = web(f"/shots/{s}", method="PATCH", player=0)
    assert not r["lesson"]["used"] and "somebody else" in r["lesson"]["why"] and app.book.samples(m) == [] and r["shots"][0]["name"] == "Ana"


def test_a_correction_from_another_angle_is_kept_but_not_used_now(app, web):
    m = match(app, web)
    r = web(f"/shots/{shot(app, m, 5, RED, layout='two')}", method="PATCH", player=0)
    assert not r["lesson"]["used"] and "angle" in r["lesson"]["why"] and len(app.book.samples(m)) == 1


def test_undo_takes_the_sample_out_everywhere_and_the_history_stays(app, web):
    m = match(app, web)
    s, before = shot(app, m, 5, RED), app.live.shooter.shirts.dump()
    web(f"/shots/{s}", method="PATCH", player=0)
    uid = app.book.samples(m)[0]["uid"]
    app.book.set_state(uid, "approved"), app.book.set_state(uid, "in dataset", "v1")
    web(f"/matches/{m}/undo", sure=True)
    assert app.live.shooter.shirts.dump() == before
    one, = app.book.samples(m)
    assert [h["state"] for h in one["history"]] == ["waiting", "approved", "in dataset", "withdrawn"]
    kinds = [(c["kind"], c["undone"]) for c in web("/corrections?match=" + m)]
    assert kinds == [("taken back", False), ("player", True)]
    assert "taken back" in web(f"/samples/{uid}", ok=False, state="approved")["error"]
    web(f"/shots/{s}", method="PATCH", player=0)  # and once more: the same sample, not a second one
    assert len(app.book.samples(m)) == 1 and app.book.samples(m)[0]["state"] == "waiting"


def test_correcting_twice_never_makes_two_samples_or_keeps_the_wrong_one(app, web):
    m = match(app, web)
    s = shot(app, m, 5, RED)
    for _ in range(3):
        web(f"/shots/{s}", method="PATCH", player=0)
    assert len(app.book.samples(m)) == 1 and len(web("/corrections?match=" + m)) == 1
    web(f"/shots/{s}", method="PATCH", player=1)
    assert [x["state"] for x in app.book.samples(m)] == ["withdrawn"] and not any("fix:" in str(p) for p in app.live.shooter.shirts.spots[0])


def test_similar_shots_are_only_suggested_and_go_back_together(app, web):
    m = match(app, web)
    ids = [shot(app, m, t, c) for t, c in ((5, RED), (15, RED), (25, BLUE), (35, RED))]
    r = web(f"/shots/{ids[0]}", method="PATCH", player=0)
    assert [x["n"] for x in r["lesson"]["similar"]] == [2, 4] and [s["name"] for s in r["shots"]] == ["Ana", None, None, None]
    look_first = web(f"/shots/{ids[0]}/similar", ok=False, shots=[ids[1], ids[3]])
    assert "review" in look_first and [s["name"] for s in web(f"/matches/{m}")["shots"]] == ["Ana", None, None, None]
    web(f"/shots/{ids[0]}/similar", ok=False, shots=[ids[2]], sure=True)
    r = web(f"/shots/{ids[0]}/similar", shots=[ids[1], ids[3]], sure=True)
    assert [s["name"] for s in web(f"/matches/{m}")["shots"]] == ["Ana", "Ana", None, "Ana"]
    web(f"/matches/{m}/undo", sure=True)
    assert [s["name"] for s in web(f"/matches/{m}")["shots"]] == ["Ana", None, None, None]


def test_only_confirmed_shots_are_put_in_line_and_only_once(app, web):
    m = match(app, web)
    shot(app, m, 5, RED, player=0)  # seen, not confirmed
    shot(app, m, 15, RED)  # predicted or unknown
    ok = shot(app, m, 25, RED, player=0)
    app.book.edit(ok, dict(checked=True))
    assert app.live.lessons.stage() == 1 and app.live.lessons.stage() == 0
    assert [(s["shot"], s["state"]) for s in app.book.samples(m)] == [(ok, "waiting")]


def test_the_log_can_be_searched(app, web):
    m = match(app, web)
    a, b = shot(app, m, 5, RED), shot(app, m, 15, None)
    web(f"/shots/{a}", method="PATCH", player=0), web(f"/shots/{b}", method="PATCH", player=1), web(f"/shots/{b}", method="PATCH", foul="Scratch", reason="ball in the corner")
    find = lambda q: len(web(f"/corrections?match={m}&{q}"))
    assert find("") == 3 and find("player=Ben") == 2 and find("reason=foul") == 1 and find("text=CORNER") == 1 and find("rack=1") == 3 and find("rack=2") == 0
    assert find("training=waiting") == 1 and find("training=none") == 2 and find("camera=overhead") == 3 and find("camera=two") == 0
    web("/corrections?what=1", ok=False), web("/corrections?rack=x", ok=False)


def test_a_shirt_can_be_marked_in_the_replay(app, web, tmp_path):
    import cv2

    from test_shotlog_hard import H, body, floor

    m = match(app, web)
    s = shot(app, m, 5, BLUE, player=1, clip="abc", clip_times=[5.0])
    frame = floor()
    body(frame, AT_CUE, BLUE), body(frame, (600, 210, 700, 330), RED)
    (tmp_path / "d" / "replays" / "abc").mkdir(parents=True)
    cv2.imwrite(str(tmp_path / "d" / "replays" / "abc" / "0.jpg"), frame)
    assert web(f"/shots/{s}", method="PATCH", player=0)["lesson"]["region"]
    where = lambda box: [box[0] / 960, box[1] / H, box[2] / 960, box[3] / H]
    assert "another player" in web(f"/shots/{s}/learn/region", ok=False, picture=0, region=where(AT_CUE), player=0)["error"]
    assert web(f"/shots/{s}/learn/region", picture=0, region=where((605, 215, 695, 325)), player=0)["used"]
    assert app.book.samples(m)[0]["origin"] == "region" and app.book.samples(m)[0]["facts"]["picture"] == 0
    other = shot(app, m, 15, BLUE, player=1)
    web(f"/shots/{other}", method="PATCH", player=0)
    assert "not recorded" in web(f"/shots/{other}/learn/region", ok=False, picture=0, region=where(AT_CUE), player=0)["error"]


def test_the_review_accepts_only_what_it_may(app, web):
    m = match(app, web)
    web(f"/shots/{shot(app, m, 5, RED)}", method="PATCH", player=0)
    uid = app.book.samples(m)[0]["uid"]
    assert web(f"/samples/{uid}", state="rejected", reason="blurred")["state"] == "rejected" and web(f"/samples/{uid}", state="approved")["state"] == "approved"
    web(f"/samples/{uid}", ok=False, state="trained"), web("/samples/none", ok=False, state="approved")
    assert app.book.samples(m)[0]["history"][1]["note"] == "blurred"


# ---------------------------------------------------------------- the next match


def person(color):
    return dict(track=1, box=[0, 0, 9, 9], look=dressed(color), votes=[0, 1], samples=9, shirt=None, aim=0, crop="")


def test_the_next_match_offers_the_old_jersey_only_if_it_fits(app, web, monkeypatch):
    match(app, web)
    for s in app.live.shooter.shirts.spots:
        app.live.shooter.shirts.spots[s] = [str(k % 3) for k in range(8)]
    assert app.live.shooter.shirts.ready()
    app.live.lessons.remember(), app.live.lessons.remember()
    assert len(app.live.lessons.jerseys) == 2  # one version per player and match
    app.live.config = {}
    web("/matches", players=[dict(name="Ana", shirt="red"), dict(name="Ben", shirt="green")], race=3)
    live = app.live
    live.shooter.shirts.view = live.shooter.shirts.taught = live.shooter.layout = "overhead"
    monkeypatch.setattr(type(live), "running", True)
    live.shooter.people = [person(GREEN)]
    assert [(o["name"], o["fits"]) for o in live.lessons.offers()] == [("Ana", False), ("Ben", False)] and "Nobody" in live.lessons.offers()[0]["why"]
    with pytest.raises(ValueError, match="blue then"):
        live.lessons.use(1)
    live.shooter.people = [person(RED)]
    live.lessons.use(0)
    assert live.shooter.shirts.counts() == [8, 0] and [o["name"] for o in live.lessons.offers()] == ["Ben"]
    live.shooter.shirts.view = "two"
    assert live.lessons.offers() == []


def test_areas_and_the_referee_choice_through_the_page(app, web, monkeypatch):
    m = match(app, web)
    row = dict(kind="screen", points=[[0, 0], [0.3, 0], [0.3, 0.3]])
    assert "Show the picture" in web("/areas", ok=False, rows=[row])["error"]
    monkeypatch.setattr(type(app.live), "running", True)
    app.live.shooter.shape = (540, 960)
    app.live.config["live"] = True
    app.live.config["table_now"] = dict(table=[(x, y) for y in (0.2, 0.8) for x in (0.2, 0.5, 0.8)])
    r = web("/areas", rows=[row])
    assert r["version"] == 1 and len(r["rows"]) == 1 and app.live.shooter.areas.rows and app.live.config["outside"]([0.1, 0.05, 0.12, 0.07]) is False
    for t in range(5):
        app.live.check_view(dict(t=t, table=[(x * 0.8, y) for y in (0.2, 0.8) for x in (0.2, 0.5, 0.8)]))
    assert app.live.state()["areas"]["moved"] is True
    web("/areas", rows=[row])  # checked and saved again
    assert app.live.state()["areas"]["moved"] is False and app.live.state()["areas"]["version"] == 2
    web("/areas", ok=False, rows=[dict(row, kind="x")])
    assert web("/referee", alone=True)["alone"] is True and app.live.shooter.shirts.dump()["alone"] is True
    web("/referee", ok=False, alone="yes")
