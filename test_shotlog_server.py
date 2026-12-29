"""The whole logger on its practice table: capture loop, recognition, log and API. No camera, video or network."""

import json
import threading
import time

import pytest

from shotlog import live, server
from shotlog.practice import SCENE

RED_BLUE = [dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")]
W = {"X-Shotlog": "1"}


@pytest.fixture
def app(tmp_path):
    a = server.create(tmp_path / "data", videos=tmp_path / "videos", profiles=tmp_path / "profiles.json", practice=True)
    yield a
    a.live.stop()
    a.book.close()


@pytest.fixture
def web(app):
    return app.test_client()


def post(web, path, data=None, ok=True, method="POST"):
    r = web.open("/api/v1" + path, method=method, json=data or {}, headers=W, base_url="http://127.0.0.1:5030")
    assert (r.status_code < 400) == ok, r.get_json()
    return r.get_json()


def get(web, path):
    r = web.get("/api/v1" + path, base_url="http://127.0.0.1:5030")
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def wait(check, seconds=40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("waited too long")


def teach_all(app, web):
    """Show the picture, point at each person once, and let the logger collect the rest."""
    post(web, "/capture", dict(phase="setup", sources=["practice"], fast=True))
    wait(lambda: len(get(web, "/state")["people"]) == 3)
    for person in get(web, "/state")["people"]:
        who = SCENE.who(person["box"])
        post(web, "/teach", dict(track=person["track"], player=who))
    wait(lambda: get(web, "/state")["shirts"]["counts"] == [24, 24])
    post(web, "/capture/stop")


def play(app, web, **more):
    m = post(web, "/matches", dict(players=RED_BLUE, race=3) | more)["id"]
    teach_all(app, web)
    post(web, "/capture", dict(phase="playing", sources=["practice"], fast=True))
    wait(lambda: not get(web, "/state")["running"])
    return m


def test_a_practice_rack_is_logged_with_the_right_players(app, web):
    m = play(app, web)
    shots = get(web, f"/matches/{m}")["shots"]
    assert [(s["name"], s["result"], [p["ball"] for p in s["pots"]]) for s in shots] == [
        ("Ana", "pot", [1]), ("Ana", "miss", []), ("Ben", "pot", [2]), (None, "miss", []), ("Ana", "pot", [9])]
    assert shots[3]["suggested"] == 1 and shots[3]["check"][0].startswith("Who played?")
    assert [s["break"] for s in shots] == [True, False, False, False, False]
    view = get(web, f"/matches/{m}")
    assert view["score"] == [1, 0] and view["to_check"] == 1
    assert app.live.config["phase"] == "break"  # nothing is logged while the balls are racked
    assert get(web, "/state")["shirts"]["method"] == "taught"


def test_teammates_in_one_shirt_leave_the_player_open(app, web):
    four = RED_BLUE + [dict(name="Cy", shirt="red"), dict(name="Di", shirt="blue")]
    m = play(app, web, players=four)
    first = get(web, f"/matches/{m}")["shots"][0]
    assert first["player"] is None and first["team"] == 0 and "same shirt" in first["check"][0]


def test_corrections_through_the_api_and_undo(app, web):
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    post(web, f"/matches/{m}/shots", dict(player=0, pots=[dict(ball=1)]))
    s = get(web, f"/matches/{m}")["shots"][0]
    post(web, f"/shots/{s['id']}", dict(player=1), method="PATCH")
    assert get(web, f"/matches/{m}")["shots"][0]["name"] == "Ben"
    post(web, f"/matches/{m}/undo")
    assert get(web, f"/matches/{m}")["shots"][0]["name"] == "Ana"
    assert post(web, f"/shots/{s['id']}", dict(player=9), ok=False, method="PATCH")["error"]
    assert len(get(web, f"/matches/{m}/changes")) == 3


def test_a_correction_changes_what_the_camera_looks_for(app, web):
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    app.live.match = m
    app.live.config = dict(phase="playing")
    post(web, f"/matches/{m}/shots", dict(player=0, pots=[dict(ball=3)]))
    assert app.live.config["remaining"] == (1, 2, 4, 5, 6, 7, 8, 9) and app.live.config["breaking"] is False


def test_other_programs_can_follow_the_log(app, web):
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    first = get(web, f"/matches/{m}/shots")
    assert first["shots"] == [] and first["changed"]
    assert get(web, f"/matches/{m}/shots?after={first['revision']}") == dict(revision=first["revision"], changed=False)
    post(web, f"/matches/{m}/shots", dict(player=0))
    assert get(web, f"/matches/{m}/shots?after={first['revision']}")["shots"][0]["player"] == 0
    r = web.get(f"/api/v1/matches/{m}/shots.csv", base_url="http://127.0.0.1:5030")
    assert r.mimetype == "text/csv" and "Ana" in r.get_data(as_text=True)


def test_registered_players_are_read_but_never_changed(app, web, tmp_path):
    source = tmp_path / "profiles.json"
    source.write_text(json.dumps([dict(id="SHK-0001", name="Ana", kit="lime", nickname="Ace", identifier="private")]), encoding="utf8")
    before = source.read_bytes()
    assert get(web, "/players") == dict(players=[dict(id="SHK-0001", name="Ana", nickname="Ace", shirt="lime")], problem="")
    post(web, "/matches", dict(players=[dict(id="SHK-0001", name="Ana", shirt="red"), RED_BLUE[1]]))
    assert source.read_bytes() == before


def test_a_damaged_player_list_does_not_stop_the_logger(web, tmp_path):
    (tmp_path / "profiles.json").write_text("{", encoding="utf8")
    answer = get(web, "/players")
    assert answer["players"] == [] and answer["problem"]


@pytest.mark.parametrize("change", [dict(headers={}), dict(base_url="http://evil.example:5030"),
                                    dict(headers=W | {"Origin": "http://evil.example"}), dict(headers=W | {"Sec-Fetch-Site": "cross-site"})])
def test_other_websites_cannot_change_the_log(web, change):
    r = web.post("/api/v1/matches", json=dict(players=RED_BLUE), **(dict(headers=W, base_url="http://127.0.0.1:5030") | change))
    assert r.status_code == 403 and get(web, "/matches") == []


@pytest.mark.parametrize("bad", [dict(sources=["../secret.mp4"]), dict(sources=["a.mp4", "a.mp4"]), dict(sources=["x"], live=True), dict(sources=[]),
                                 dict(sources=["practice"], phase="other"), dict(sources=["practice"], start=-1), dict(sources=["practice"], settings=dict(fps=999))])
def test_unknown_sources_are_refused(web, bad):
    post(web, "/matches", dict(players=RED_BLUE))
    assert post(web, "/capture", dict(phase="setup") | bad, ok=False)["error"]


def test_logging_needs_a_match_and_only_one_capture_runs(app, web):
    assert "match" in post(web, "/capture", dict(phase="playing", sources=["practice"]), ok=False)["error"]
    post(web, "/matches", dict(players=RED_BLUE))
    post(web, "/capture", dict(phase="setup", sources=["practice"]))
    assert "running" in post(web, "/capture", dict(phase="setup", sources=["practice"]), ok=False)["error"]
    assert "Stop" in post(web, "/matches", dict(players=RED_BLUE), ok=False)["error"]
    post(web, "/capture/stop")
    assert not get(web, "/state")["running"]


def test_the_next_rack_starts_when_all_nine_balls_are_back(app, web):
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    app.live.match, app.live.config = m, dict(phase="playing", start=0)
    post(web, f"/matches/{m}/shots", dict(player=0, pots=[dict(ball=9)]))
    config = app.live.config
    assert config["phase"] == "break"
    for k in range(50):
        config["metrics"] = dict(balls=8, cue=1)  # the old rack: eight balls and no nine
        app.live.publish(b"", {}, None, k / 10, False)
    assert config["phase"] == "break"
    for k in range(50, 90):
        config["metrics"] = dict(balls=9, cue=1)
        app.live.publish(b"", {}, None, k / 10, False)
    assert config["phase"] == "playing"
    post(web, f"/matches/{m}/shots", dict(player=0, pots=[dict(ball=9)]))
    assert config["phase"] == "break"
    post(web, "/rack")
    assert config["phase"] == "playing"


def test_shirts_are_kept_for_a_restart(app, web, tmp_path):
    post(web, "/matches", dict(players=RED_BLUE))
    teach_all(app, web)
    again = server.create(tmp_path / "data", videos=tmp_path, profiles=None, practice=True)
    try:
        s = get(again.test_client(), "/state")
        assert s["match"]["players"][0]["name"] == "Ana" and s["shirts"]["counts"] == [24, 24]
    finally:
        again.book.close()


def test_a_replay_is_kept_for_each_shot_when_asked(app, web):
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    post(web, "/capture", dict(phase="playing", sources=["practice"], fast=True, settings=dict(replay="on")))
    wait(lambda: len(get(web, f"/matches/{m}")["shots"]) >= 1)
    post(web, "/capture/stop")
    s = get(web, f"/matches/{m}")["shots"][0]
    r = web.get(f"/api/v1/shots/{s['id']}/replay/0.jpg", base_url="http://127.0.0.1:5030")
    assert s["clip"] > 5 and r.status_code == 200 and r.data[:2] == b"\xff\xd8"
    assert web.get(f"/api/v1/shots/{s['id']}/replay/{s['clip']}.jpg", base_url="http://127.0.0.1:5030").status_code == 404


def test_a_failing_source_is_reported_in_plain_words(app, web, monkeypatch):
    post(web, "/matches", dict(players=RED_BLUE))
    monkeypatch.setattr(live, "run", lambda *a, **k: (_ for _ in ()).throw(ValueError("Camera unavailable")))
    post(web, "/capture", dict(phase="setup", sources=["practice"]))
    wait(lambda: not get(web, "/state")["running"])
    assert get(web, "/state")["problem"] == "Camera unavailable"



def test_a_recording_is_not_logged_twice(app, web, tmp_path, monkeypatch):
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "a.mp4").write_bytes(b"")
    monkeypatch.setattr(live, "run", lambda *a, **k: None)
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    app.book.add_camera(m, dict(time=40.0, pots=[]), dict(player=0))
    go = dict(phase="playing", sources=["a.mp4"])
    assert "already" in post(web, "/capture", go | dict(start=10), ok=False)["error"]
    post(web, "/capture", go | dict(start=41))
    wait(lambda: not app.live.running)
    post(web, "/capture", go | dict(phase="setup", start=0))  # only looking is always fine


def test_live_times_go_on_after_a_restart(app, web, monkeypatch):
    seen = []
    monkeypatch.setattr(live, "run", lambda config, *a: seen.append(config["start"]))
    monkeypatch.setattr(server, "since", lambda started: 125.4)
    m = post(web, "/matches", dict(players=RED_BLUE))["id"]
    app.book.add_camera(m, dict(time=100.0, pots=[]), dict(player=0))
    post(web, "/capture", dict(phase="playing", sources=["0"], live=True))
    wait(lambda: not app.live.running)
    assert seen == [125.4]
