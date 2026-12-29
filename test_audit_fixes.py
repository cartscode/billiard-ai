"""Gaps the audit SHK-AUD-20261229-23d442f found. The numbers are its problem list."""

import json

import pytest

import matchdesk as desk
import simulation
from test_pot_rule import on_lip, play, potted
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)

# ---------------------------------------------------------------- G18: race length


def test_the_match_ends_at_the_chosen_race(client):  # noqa: F811
    d = Desk(client, race_to=3)
    for _ in range(3):
        assert d.match["winner"] is None
        d.post("play")
        d.post("shot", kind="Legal", pots=[9])
    assert d.match["score"] == [3, 0] and d.match["winner"] == 0


def test_the_race_is_13_unless_chosen_and_viewers_can_see_it(client):  # noqa: F811
    d = Desk(client)
    assert client.get("/desk/public").json["match"]["race_to"] == 13
    d.post("start", confirmed=True, race_to=7, players=[dict(name="Cy"), dict(name="Di")])
    assert client.get("/desk/public").json["match"]["race_to"] == 7


@pytest.mark.parametrize("bad", [0, -1, 26, 9.5, "9", True, None])
def test_a_race_that_makes_no_sense_is_refused(client, bad):  # noqa: F811
    players = [dict(name="Ann"), dict(name="Bea")]
    r = client.post("/desk/action", json=dict(op="start", confirmed=True, players=players, race_to=bad))
    assert r.status_code == 400 and "race" in r.json["error"].lower() and desk.load() is None


# ---------------------------------------------------------------- G17: reopen a match


def second_match(d):
    first = d.key
    d.post("start", confirmed=True, players=[dict(name="Cy"), dict(name="Di")])
    d.key = desk.load()["key"]
    return first


def test_an_unfinished_match_can_be_reopened_with_its_waiting_calls(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[1])
    waiting = d.shot(pots=[2], first=2)
    first = second_match(d)
    listed = {h["key"]: (h["open"], h["current"]) for h in d.state["history"]}
    assert listed == {first: (True, False), d.key: (True, True)}
    d.post("reopen", id=first)
    d.key = first
    assert d.match["key"] == first and d.match["shots"][0]["balls"] == "1"
    d.post("confirm", id=waiting)
    assert [r["balls"] for r in d.match["shots"]] == ["1", "2"]


def test_a_finished_or_unknown_match_cannot_be_reopened(client):  # noqa: F811
    d = Desk(client, race_to=1)
    d.post("shot", kind="Legal", pots=[9])
    first = second_match(d)
    assert not next(h for h in d.state["history"] if h["key"] == first)["open"]
    for wrong in (first, "0" * 32, None, "../profiles"):
        d.post("reopen", ok=False, id=wrong)
        assert desk.current() == d.key


def test_no_match_is_reopened_while_a_feed_runs(client):  # noqa: F811
    d = Desk(client)
    first = second_match(d)
    desk.session["running"] = True
    assert "Stop" in d.post("reopen", ok=False, id=first)["error"]


# ---------------------------------------------------------------- G14, G15: match files


@pytest.mark.parametrize("content", ["", '{"key": "ab', "[]", "{}", '{"date": 1, "players": 2}'])
def test_a_damaged_old_match_is_reported_and_the_desk_keeps_working(client, content):  # noqa: F811
    d = Desk(client)
    first = second_match(d)
    (desk.STORE / (first + ".json")).write_text(content)
    s = d.state
    assert s["match"]["key"] == d.key and [h["key"] for h in s["history"]] == [d.key]
    assert [(f["key"], f["current"]) for f in s["damaged"]] == [(first, False)]
    assert client.get("/desk/career/" + s["match"]["players"][0]["id"]).status_code == 200


def test_a_damaged_current_match_is_named_and_never_overwritten(client):  # noqa: F811
    d = Desk(client)
    path = desk.STORE / (d.key + ".json")
    path.write_text('{"key": "ab')
    assert d.state["match"] is None
    assert [(f["key"], f["current"]) for f in d.state["damaged"]] == [(d.key, True)]
    assert client.get("/desk/public").json["match"] is None
    d.post("shot", ok=False, kind="Legal", pots=[1])
    d.post("start", confirmed=True, players=[dict(name="Cy"), dict(name="Di")])
    assert path.read_text() == '{"key": "ab'


def test_old_matches_are_read_once(client, monkeypatch):  # noqa: F811
    d = Desk(client)
    first = second_match(d)
    d.state
    opened = []
    real = desk.read
    monkeypatch.setattr(desk, "read", lambda path, default: opened.append(path.stem) or real(path, default))
    d.state
    assert first not in opened
    stored = json.loads((desk.STORE / (first + ".json")).read_text(encoding="utf8"))
    desk.save(desk.STORE / (first + ".json"), stored | dict(date="2026-01-01 10:00"))
    assert next(h for h in d.state["history"] if h["key"] == first)["label"].startswith("2026-01-01")


# ---------------------------------------------------------------- G02: the shirt only warns


def test_a_misread_shirt_does_not_change_the_shooter(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[9], first=1, kit="yellow")  # Ann is at the table, Bea wears yellow
    call = d.queue[0]
    assert call["row"]["player"] == "Ann" and call["shirt_of"] == "Bea"
    d.post("confirm", id=name)
    assert d.match["score"] == [1, 0]


def test_a_shirt_that_agrees_gives_no_warning(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[1], first=1, kit="lime")
    assert d.queue[0]["shirt_of"] is None


# ---------------------------------------------------------------- G04: hidden near a pocket


def near(pixels):
    """A point this far from the bottom right pocket, at 1920 pixels wide."""
    return 0.82 - pixels / 1920 * 0.7071, 0.8 - pixels / 1080 * 0.7071


@pytest.mark.parametrize("pixels", [25, 35, 50, 60])
def test_untouched_ball_that_gets_hidden_near_a_pocket_is_a_question(pixels):
    for seed in range(20):
        t, events = play(lambda i: near(pixels) if i < 20 else None, jitter=1.5, seed=seed)
        assert potted(events) == [], (pixels, seed)
        assert t.shots[-1]["lost"] == ["9_ball"], (pixels, seed)


@pytest.mark.parametrize("pixels", [25, 35, 50, 60])
def test_ball_that_stops_near_a_pocket_and_gets_hidden_is_a_question(pixels):
    def ball(i):
        if i < 14:
            return 0.7, 0.65
        return near(pixels) if i < 24 else None

    for seed in range(20):
        t, events = play(ball, jitter=1.5, seed=seed)
        assert potted(events) == [], (pixels, seed)
        assert t.shots[-1]["lost"] == ["9_ball"], (pixels, seed)


@pytest.mark.parametrize("speed", [0.1, 0.3, 0.8])  # frame widths a second
def test_ball_that_rolls_into_a_pocket_and_vanishes_is_still_a_pot(speed):
    steps = 0.12 / (speed / 10)

    def ball(i):
        part = min(max((i - 14) / steps, 0), 1)
        spot = 0.7 + 0.12 * part, 0.65 + 0.15 * part
        return spot if part < 0.8 else None

    t, events = play(ball, samples=90)
    assert potted(events) == [9] and t.shots[-1]["lost"] == []


def test_hidden_ball_has_to_be_answered_before_the_call_counts(client):  # noqa: F811
    d = Desk(client, break_start=False)
    name = d.shot(pots=[], first=1, lost=[9])
    ask = d.queue[0]["asks"][0]
    assert "lost sight" in ask["text"] and [o["pots"] for o in ask["options"]] == [[9], []]
    d.post("confirm", ok=False, id=name)
    d.post("shot", resolve=name, kind="Legal", pots=[])
    assert d.match["score"] == [0, 0] and 9 in d.match["remaining"]


def test_hidden_cue_ball_asks_about_a_scratch(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(pots=[], first=1, lost=[0])
    assert [o["scratch"] for o in d.queue[0]["asks"][0]["options"]] == [True, False]


def loop(monkeypatch, scene):
    """Run the real capture loop on a simulated scene. Returns the finished camera calls."""
    import arena_capture

    monkeypatch.setitem(simulation.SCENES, "test", scene)
    stop, calls = desk.threading.Event(), []
    stop.wait = lambda *_: False
    config = dict(live=False, start=0, sources=["test"], simulation=simulation.Source("test"), labels={},
                  settings=desk.DEFAULTS, remaining=tuple(range(1, 10)))
    with pytest.raises(EOFError):
        arena_capture.run(config, stop, lambda *a: None, calls.append)
    return [c for c in calls if c.get("kind")]


def test_the_question_travels_through_the_whole_capture_loop(monkeypatch):
    moves = [(0, 2, 2.8, (0.36, 0.32)), (0, 2.8, 3.2, (0.42, 0.36)), (1, 2.8, 3.6, (0.5, 0.45)), (9, 3.4, 3.4, None)]
    scene = simulation.Scene({**simulation.SPREAD, 9: near(50)}, moves, 8)
    (call,) = loop(monkeypatch, scene)
    assert call["pots"] == [] and call["lost"] == [9]


# ---------------------------------------------------------------- G09: placing the cue ball by hand

CUE_ONLY = dict(cue_ball=[[1.0, 0.5, 0.5], [1.2, 0.4, 0.5]])


def test_placing_the_cue_ball_after_a_foul_is_not_a_shot(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Scratch", pots=[])
    d.shot(paths=CUE_ONLY)
    assert d.queue == [] and d.match["hand"] and d.match["current"] == 1
    rows = client.get("/desk/record").json["rows"]
    assert rows[-1]["did"] == "placed"  # it can be looked up, so nothing disappears silently


def test_a_shot_after_placing_still_counts(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Scratch", pots=[])
    d.shot(paths=CUE_ONLY)
    d.shot(first=1, paths=CUE_ONLY | {"1_ball": [[1.3, 0.3, 0.3]]})
    assert len(d.queue) == 1


@pytest.mark.parametrize("facts", [dict(scratch=True), dict(edge=[0]), dict(lost=[0]), dict(pots=[3])])
def test_cue_ball_movement_that_changed_something_is_still_a_call(client, facts):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Scratch", pots=[])
    d.shot(**facts, paths=CUE_ONLY)
    assert len(d.queue) == 1


def test_cue_ball_that_hits_nothing_without_ball_in_hand_is_still_a_call(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(paths=CUE_ONLY)
    assert len(d.queue) == 1


def test_a_waiting_scratch_also_means_ball_in_hand(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.shot(scratch=True, first=1)
    d.shot(paths=CUE_ONLY)
    assert len(d.queue) == 1 and d.queue[0]["row"]["foul"] == "Scratch"
