"""Who may see and change what, on this computer and over the venue network."""

import json
import secrets

import pytest

import access
import App
import matchdesk as desk
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)

HOST = "192.168.7.20:5020"
ORIGIN = "https://" + HOST


def pin():
    """A throwaway test PIN, never the same twice."""
    while True:
        p = "".join(secrets.choice("0123456789") for _ in range(8))
        if access.pin_problem(p) is None:
            return p


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(access, "network", None)
    access.forget()
    yield
    access.forget()


class Browser:
    """One browser. network=True means it came in through the venue address."""

    def __init__(self, network=False, ip="192.168.7.31"):
        self.c, self.network, self.ip = App.app.test_client(), network, ip

    def call(self, method, path, body=None, **headers):
        extra = {}
        if self.network:
            extra = dict(base_url=ORIGIN, environ_overrides={"sharks.network": True, "REMOTE_ADDR": self.ip})
            headers.setdefault("Origin", ORIGIN)
        return self.c.open(path, method=method, json=body, headers={k: v for k, v in headers.items() if v}, **extra)

    def get(self, path, **h):
        return self.call("GET", path, **h)

    def post(self, path, body=None, **h):
        return self.call("POST", path, body or {}, **h)

    def status(self):
        return self.get("/desk/access/status").json

    def sign_in(self, name, code):
        who = next(o["id"] for o in self.status()["operators"] if o["name"] == name)
        return self.post("/desk/access/sign-in", dict(operator=who, pin=code))


@pytest.fixture
def venue(client, monkeypatch):  # noqa: F811
    """A desk with one operator, Ana, signed in on the desk computer, and the network switched on."""
    v = type("Venue", (), {})()
    v.pin, v.local = pin(), Browser()
    assert v.local.post("/desk/access/operator", dict(name="Ana", pin=v.pin)).status_code == 200
    assert v.local.sign_in("Ana", v.pin).status_code == 200
    monkeypatch.setattr(access, "network", dict(host=HOST, url=ORIGIN))

    def device(role, name="Tablet", ip="192.168.7.31"):
        b = Browser(True, ip)
        assert b.post("/desk/access/ask", dict(name=name)).status_code == 200
        asked = v.local.get("/desk/access/devices").json["asking"][-1]
        assert v.local.post("/desk/access/device", dict(id=asked["id"], role=role)).status_code == 200
        return b

    v.device = device
    return v


def start(browser):
    r = browser.post("/desk/action", dict(op="start", confirmed=True, sources=[], settings={}, break_start=False,
                                          players=[dict(name="Ann", kit="lime"), dict(name="Bea", kit="yellow")]))
    assert r.status_code == 200, r.data
    return desk.load()["key"]


def shot(browser, key, pots=(1,), **more):
    return browser.post("/desk/action", dict(op="shot", key=key, kind="Legal", pots=list(pots), **more))


# ---------------------------------------------------------------- without operators nothing changes


def test_a_desk_without_operators_works_as_before_on_this_computer(client):  # noqa: F811
    b = Browser()
    key = start(b)
    assert shot(b, key).status_code == 200
    assert desk.load()["events"][-1]["decision"]["by"] == "This computer"


def test_the_network_is_closed_until_it_is_switched_on(client):  # noqa: F811
    for path in ("/", "/desk/public", "/desk/broadcast", "/sign-in", "/desk/access/status"):
        assert Browser(True).get(path).status_code == 403


# ---------------------------------------------------------------- every route, by who asks

PUBLIC_VIEW = {"desk.broadcast", "desk.public_score", "desk.photo", "desk.program"}
OPEN = {"access.page", "access.status", "access.ask", "access.sign_in", "access.sign_out", "access.view"}
HERE_ONLY = {
    "access.operator", "access.remove_operator", "access.devices", "access.device", "access.link",
    "ai_stats.ai_stats", "ai_stats.state", "desk.set_vdo", "desk.receive", "desk.advice", "desk.training_info",
    "desk.training_status", "desk.start_training", "status", "dataset", "start", "legacy_dashboard", "frame", "api_control",
    "desk.recording", "sba.index", "sba.sessions", "sba.session_data", "sba.image", "sba.video", "sba.review",
}


def routes():
    for rule in App.app.url_map.iter_rules():
        path = rule.rule
        for old, new in {"<path:name>": "a.jpg", "<path:filename>": "guide.css", "<key>": "a" * 32, "<clip>": "b" * 32,
                         "<int:index>": "0", "<name>": "frame", "<pid>": "x", "<token>": "wrong", "<session>": "s",
                         "<int:frame>": "0"}.items():
            path = path.replace(old, new)
        assert "<" not in path, rule
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            yield rule.endpoint, method, path


def test_every_route_refuses_a_stranger_on_the_network(venue):
    for endpoint, method, path in routes():
        if endpoint not in OPEN:
            r = Browser(True).call(method, path, {} if method == "POST" else None)
            assert r.status_code in (302, 401, 403), (endpoint, r.status_code)


def test_a_view_only_device_gets_the_public_view_and_nothing_else(venue):
    start(venue.local)
    b = venue.device("view")
    for endpoint, method, path in routes():
        if endpoint in OPEN | {"desk.photo", "desk.program"}:
            continue
        r = b.call(method, path, {} if method == "POST" else None)
        assert (r.status_code == 200) == (endpoint in PUBLIC_VIEW), (endpoint, r.status_code)


def test_an_operator_device_without_a_pin_can_only_look(venue):
    b = venue.device("operator")
    for endpoint, method, path in routes():
        if endpoint not in OPEN | PUBLIC_VIEW:
            assert b.call(method, path, {} if method == "POST" else None).status_code in (302, 401, 403), endpoint


def test_some_things_stay_on_the_desk_computer_even_for_a_signed_in_operator(venue):
    b = venue.device("operator")
    assert b.sign_in("Ana", venue.pin).status_code == 200
    seen = set()
    for endpoint, method, path in routes():
        if endpoint in HERE_ONLY:
            seen.add(endpoint)
            assert b.call(method, path, {} if method == "POST" else None).status_code == 403, endpoint
    assert seen == HERE_ONLY


def test_new_routes_are_closed_by_default(venue):
    """Every route is named in one of the lists, or needs a signed-in operator."""
    assert not (access.OPEN | access.VIEW | access.HERE) - {e for e, _, _ in routes()}
    assert (access.OPEN, access.VIEW, access.HERE) == (OPEN, PUBLIC_VIEW, HERE_ONLY)


# ---------------------------------------------------------------- the PIN


def test_with_operators_this_computer_needs_the_pin_too(venue):
    other = Browser()
    assert other.get("/").status_code == 302 and other.get("/").headers["Location"] == "/sign-in"
    assert other.get("/desk/state").status_code == 401
    assert other.post("/desk/action", dict(op="stop")).status_code == 401
    assert other.get("/desk/public").status_code == 200  # OBS on this computer keeps showing the score
    assert venue.local.get("/desk/state").status_code == 200


def test_the_pin_is_never_stored_or_returned(venue):
    raw = (desk.STORE / "access.json").read_text()
    assert venue.pin not in raw and "scrypt" in raw
    for path in ("/desk/access/status", "/desk/access/devices", "/desk/state"):
        assert "scrypt" not in venue.local.get(path).text


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "87654321", "111111", "12a456", "1" * 13, 123456, None])
def test_weak_pins_are_refused(client, bad):  # noqa: F811
    assert Browser().post("/desk/access/operator", dict(name="Ana", pin=bad)).status_code == 400


def test_wrong_pins_lock_the_device_for_longer_each_time(venue, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(access, "clock", lambda: now[0])
    b = venue.device("operator")
    for _ in range(5):
        assert b.sign_in("Ana", pin()).status_code == 401
    r = b.sign_in("Ana", venue.pin)
    assert r.status_code == 429 and "minute" in r.json["error"]
    now[0] += 61
    assert b.sign_in("Ana", pin()).status_code == 401  # one try, then locked for longer
    now[0] += 61
    assert b.sign_in("Ana", venue.pin).status_code == 429
    now[0] += 120
    assert b.sign_in("Ana", venue.pin).status_code == 200


def test_a_locked_device_does_not_lock_the_desk_computer(venue):
    b = venue.device("operator")
    for _ in range(6):
        b.sign_in("Ana", pin())
    assert Browser().sign_in("Ana", venue.pin).status_code == 200


def test_a_session_ends_after_four_quiet_hours_or_twelve_in_total(venue, monkeypatch):
    now = [access.clock()]
    monkeypatch.setattr(access, "clock", lambda: now[0])
    b = Browser()
    b.sign_in("Ana", venue.pin)
    now[0] += 3.9 * 3600
    assert b.get("/desk/state").status_code == 200
    now[0] += 0.2 * 3600  # the open page kept asking, but nobody did anything
    assert b.get("/desk/state").status_code == 401
    b.sign_in("Ana", venue.pin)
    for _ in range(3):
        now[0] += 3.9 * 3600
        assert b.post("/desk/labels", {}).status_code == 200
    now[0] += 0.5 * 3600
    assert b.get("/desk/state").status_code == 401


def test_signing_out_ends_the_session(venue):
    kept = venue.local.c.get_cookie(access.cookie("session", "localhost")).value
    venue.local.post("/desk/access/sign-out")
    assert venue.local.get("/desk/state").status_code == 401
    venue.local.c.set_cookie(access.cookie("session", "localhost"), kept)
    assert venue.local.get("/desk/state").status_code == 401


def test_a_session_cookie_does_not_work_on_another_device(venue):
    a, b = venue.device("operator"), venue.device("operator", "Phone", "192.168.7.32")
    a.sign_in("Ana", venue.pin)
    name = access.cookie("session", HOST)
    b.c.set_cookie(name, a.c.get_cookie(name, "192.168.7.20").value, domain="192.168.7.20")
    assert b.get("/desk/state").status_code == 401


def test_cookies_are_hidden_from_scripts_and_other_sites(venue):
    b = venue.device("operator")
    r = b.sign_in("Ana", venue.pin)
    for part in ("HttpOnly", "SameSite=Strict", "Secure"):
        assert part in r.headers["Set-Cookie"]


def test_a_new_pin_ends_the_old_sessions(venue):
    other = Browser()
    other.sign_in("Ana", venue.pin)
    fresh_pin = pin()
    assert venue.local.post("/desk/access/operator", dict(name="ana", pin=fresh_pin)).status_code == 200
    assert other.get("/desk/state").status_code == 401
    assert Browser().sign_in("Ana", venue.pin).status_code == 401
    assert Browser().sign_in("Ana", fresh_pin).status_code == 200


def test_the_last_operator_cannot_be_removed(venue):
    me = venue.local.status()["operators"][0]["id"]
    assert venue.local.post("/desk/access/remove-operator", dict(id=me)).status_code == 400
    assert Browser().post("/desk/access/operator", dict(name="Eve", pin=pin())).status_code == 401


# ---------------------------------------------------------------- devices


def test_a_device_waits_until_the_desk_lets_it_in(venue):
    b = Browser(True)
    assert b.status()["device"] == "new" and b.status()["operators"] == []
    code = b.post("/desk/access/ask", dict(name="Tablet")).json["code"]
    assert b.status()["device"] == "waiting" and b.get("/desk/public").status_code == 403
    asked = venue.local.get("/desk/access/devices").json["asking"][0]
    assert (asked["code"], asked["name"], asked["address"]) == (code, "Tablet", "192.168.7.31")
    assert b.post("/desk/access/device", dict(id=asked["id"], role="operator")).status_code == 403
    venue.local.post("/desk/access/device", dict(id=asked["id"], role="view"))
    assert b.status()["device"] == "view" and b.status()["operators"] == []
    assert b.get("/desk/public").status_code == 200


def test_a_removed_device_is_out_at_once(venue):
    b = venue.device("operator")
    b.sign_in("Ana", venue.pin)
    assert b.get("/desk/state").status_code == 200
    known = venue.local.get("/desk/access/devices").json["devices"][0]
    venue.local.post("/desk/access/device", dict(id=known["id"], role="remove"))
    assert b.get("/desk/state").status_code in (401, 403) and b.get("/desk/public").status_code == 403


def test_requests_expire_and_cannot_flood_the_desk(venue, monkeypatch):
    now = [access.clock()]
    monkeypatch.setattr(access, "clock", lambda: now[0])
    codes = [Browser(True).post("/desk/access/ask", dict(name="x")).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]  # three from one address
    for i in range(20):
        Browser(True, f"192.168.7.{50 + i}").post("/desk/access/ask", dict(name="x"))
    assert len(venue.local.get("/desk/access/devices").json["asking"]) == 10
    now[0] += 601
    assert venue.local.get("/desk/access/devices").json["asking"] == []


def test_an_approval_ends_after_thirty_days(venue, monkeypatch):
    b = venue.device("view")
    then = access.today()
    monkeypatch.setattr(access, "today", lambda: then + 31 * 86400)
    assert b.get("/desk/public").status_code == 403


def test_a_display_link_lets_a_screen_see_only_the_score(venue):
    start(venue.local)
    link = venue.local.post("/desk/access/link", dict(name="Stream PC")).json["url"]
    assert link.startswith(ORIGIN + "/view/")
    screen = Browser(True, "192.168.7.40")
    assert screen.get(link.removeprefix(ORIGIN)).status_code == 200
    assert screen.get("/desk/public").status_code == 200
    assert screen.get("/desk/state").status_code in (401, 403)
    assert screen.post("/desk/access/sign-in", dict(operator="x", pin="1")).status_code == 403
    assert link.rsplit("/", 1)[1] not in (desk.STORE / "access.json").read_text()


def test_an_operator_device_cannot_be_entered_through_a_display_link(venue):
    b = venue.device("operator")
    token = b.c.get_cookie(access.cookie("device", HOST), "192.168.7.20").value
    assert Browser(True, "192.168.7.99").get("/view/" + token).status_code == 403


# ---------------------------------------------------------------- the public view


def test_viewers_cannot_open_old_matches_or_other_photos(venue):
    old, _ = start(venue.local), start(venue.local)
    b = venue.device("view")
    assert b.get("/desk/public").json["match"]["players"][0]["name"] == "Ann"
    assert b.get("/desk/public?id=" + old).status_code == 403
    (desk.STORE / "photos").mkdir()
    (desk.STORE / "photos" / ("c" * 32 + ".jpg")).write_bytes(b"x")
    assert b.get("/desk/photo/" + "c" * 32).status_code == 403
    m = desk.load()
    m["players"][0]["photo"] = "c" * 32
    desk.persist(m)
    assert b.get("/desk/photo/" + "c" * 32).status_code == 200


def test_viewers_see_video_only_while_a_match_is_tracked(venue):
    b = venue.device("view")
    desk.session.update(running=False, frame=b"jpeg")
    assert b.get("/desk/program").status_code == 403  # for example during setup


def test_the_public_view_never_names_the_operator(venue):
    key = start(venue.local)
    shot(venue.local, key)
    assert "Ana" not in venue.device("view").get("/desk/public").text


# ---------------------------------------------------------------- other websites and odd requests


@pytest.mark.parametrize("headers", [{"Host": "evil.example"}, {"Host": "127.0.0.1:5020"}, {"Origin": "http://evil.example"},
                                     {"Origin": "http://" + HOST}, {"Origin": ""}])
def test_other_sites_cannot_use_a_signed_in_browser(venue, headers):
    b = venue.device("operator")
    b.sign_in("Ana", venue.pin)
    assert b.post("/desk/labels", {}).status_code == 200
    assert b.post("/desk/labels", {}, **headers).status_code == 403


def test_forwarding_headers_do_not_fake_an_address(venue):
    b = Browser(True, "192.168.7.77")
    b.post("/desk/access/ask", dict(name="x"), **{"X-Forwarded-For": "127.0.0.1"})
    assert venue.local.get("/desk/access/devices").json["asking"][0]["address"] == "192.168.7.77"


def test_pages_cannot_be_framed_or_cached(venue):
    r = venue.device("view").get("/desk/public")
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN" and "no-store" in r.headers["Cache-Control"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


# ---------------------------------------------------------------- the decision record


def test_every_decision_names_the_operator_and_the_device(venue):
    key = start(venue.local)
    bo = pin()
    venue.local.post("/desk/access/operator", dict(name="Bo", pin=bo))
    b = venue.device("operator", "Judge tablet")
    b.sign_in("Bo", bo)
    with desk.lock:
        desk.camera_event(desk.load(), dict(pending=True, capture_id="a", time=1.0, source="Camera"))
        desk.camera_event(desk.load(), dict(capture_id="a", kind="Auto", source="Camera", time=1.0, duration=2.0, pots=[1],
                                            first=1, rails=None, scratch=False, estimated=False))
    assert b.post("/desk/action", dict(op="confirm", key=key, id="a")).status_code == 200
    m = desk.load()
    assert m["events"][-1]["decision"]["by"] == "Bo · Judge tablet"
    assert m["edits"][-1]["by"] == "Bo · Judge tablet"
    assert shot(venue.local, key, [2]).status_code == 200
    venue.local.post("/desk/action", dict(op="turn", key=key, player=1))
    venue.local.post("/desk/action", dict(op="undo", key=key))
    rows = venue.local.get("/desk/record").json["rows"]
    assert [(r["did"], r["by"]) for r in rows] == [
        ("start", "Ana · This computer"), ("confirm", "Bo · Judge tablet"), ("shot", "Ana · This computer"),
        ("turn", "Ana · This computer"), ("undo", "Ana · This computer")]
    assert rows[1]["balls"] == "1" and rows[1]["score"] == "0–0" and rows[1]["at"]


def test_refused_actions_are_not_recorded_as_decisions(venue):
    key = start(venue.local)
    assert venue.local.post("/desk/action", dict(op="confirm", key=key, id="nope")).status_code == 400
    assert [r["did"] for r in venue.local.get("/desk/record").json["rows"]] == ["start"]


def test_sign_ins_and_device_changes_are_logged_without_secrets(venue):
    b = venue.device("operator")
    wrong = pin()
    b.sign_in("Ana", wrong)
    b.sign_in("Ana", venue.pin)
    text = (desk.STORE / "record" / "access.jsonl").read_text(encoding="utf8")
    did = [json.loads(line)["did"] for line in text.splitlines()]
    assert did == ["operator added", "signed in", "device asked", "device let in", "wrong PIN", "signed in"]
    assert wrong not in text and venue.pin not in text


def test_a_full_disk_does_not_undo_a_saved_decision(venue, monkeypatch):
    key = start(venue.local)

    def full(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(access, "write_line", full)
    assert shot(venue.local, key).status_code == 200
    assert len(desk.load()["events"]) == 1
    assert "record" in venue.local.get("/desk/state").json["access"]["problem"]


def test_matches_from_before_still_open(venue):
    key = start(venue.local)
    m = desk.load(key)
    m["edits"].append(dict(action="Edited", event="{}", number=1, at="2026-12-01T20:00:00"))
    desk.persist(m)
    assert venue.local.get("/desk/state").json["match"]["edits"][-1]["action"] == "Edited"
    assert venue.local.get("/desk/excel/" + key).status_code in (200, 503)


def tracked(key, **config):
    """Pretend the camera of this match is running."""
    desk.session.update(running=True, frame=b"jpeg")
    desk.active_config.update(key=key, **config)


def test_the_video_of_a_removed_screen_stops(venue):
    key = start(venue.local)
    tracked(key)
    b = venue.device("view")
    r = b.get("/desk/program")
    parts = r.iter_encoded()
    assert r.status_code == 200 and b"jpeg" in next(parts)
    known = venue.local.get("/desk/access/devices").json["devices"][0]
    venue.local.post("/desk/access/device", dict(id=known["id"], role="remove"))
    desk.session["frame"] = None  # nothing left to send, so only the check can end it
    assert list(parts) == []
    r.close()


def test_viewers_never_see_the_setup_camera(venue):
    key = start(venue.local)
    tracked(key, diagnostic=True)
    assert venue.device("view").get("/desk/program").status_code == 403


def test_at_most_eight_screens_get_the_video(venue):
    tracked(start(venue.local))
    b = venue.device("view")
    open_now = [b.get("/desk/program") for _ in range(8)]
    assert {r.status_code for r in open_now} == {200}
    assert b.get("/desk/program").status_code == 503
    open_now[0].close()
    again = b.get("/desk/program")
    assert again.status_code == 200
    for r in open_now[1:] + [again]:
        r.close()
    assert not desk.watching


def test_a_tablet_cannot_start_the_browser_camera_of_the_desk_computer(venue):
    b = venue.device("operator")
    b.sign_in("Ana", venue.pin)
    r = b.post("/desk/action", dict(op="diagnostic", sources=["vdo"], live=True))
    assert r.status_code == 400 and "desk computer" in r.json["error"]


def test_corrections_are_recorded_with_the_shot_they_changed(venue):
    key = start(venue.local)
    shot(venue.local, key, [1])
    shot(venue.local, key, [2])
    index = venue.local.get("/desk/state").json["match"]["shots"][0]["event_index"]
    r = venue.local.post("/desk/action", dict(op="edit", key=key, index=index, kind="Legal", pots=[1, 3]))
    assert r.status_code == 200, r.data
    index = venue.local.get("/desk/state").json["match"]["shots"][1]["event_index"]
    assert venue.local.post("/desk/action", dict(op="remove", key=key, index=index)).status_code == 200
    rows = venue.local.get("/desk/record").json["rows"][-2:]
    assert [(r["did"], r["shot"], r["balls"]) for r in rows] == [("edit", 1, "1, 3"), ("remove", 2, "2")]


def test_a_damaged_access_file_locks_the_desk_instead_of_opening_it(venue):
    (desk.STORE / "access.json").write_text("{ broken")
    App.app.config["PROPAGATE_EXCEPTIONS"] = False
    assert Browser().get("/desk/state").status_code == 500
    assert Browser(True).get("/desk/public").status_code == 500


def test_the_excel_file_names_who_decided(venue):
    openpyxl = pytest.importorskip("openpyxl")
    import io
    key = start(venue.local)
    shot(venue.local, key)
    sheet = openpyxl.load_workbook(io.BytesIO(venue.local.get("/desk/excel/" + key).data))["Decisions"]
    rows = list(sheet.values)
    assert rows[1][rows[0].index("By")] == "Ana · This computer"


def test_the_private_camera_link_stays_on_the_desk_computer(venue, monkeypatch):
    monkeypatch.setattr(desk, "view_id", lambda: "secret")
    b = venue.device("operator")
    b.sign_in("Ana", venue.pin)
    assert venue.local.get("/desk/vdo").json["view"] == "secret"
    assert b.get("/desk/vdo").json["view"] == ""
