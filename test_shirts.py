"""The camera names shirt colours its own way. A yellow shirt can look orange to it."""

from test_safe_scoring import client  # noqa: F401  (client is a fixture)
from test_safe_scoring import Desk
import matchdesk as desk


def start(client, bea):  # noqa: F811
    d = Desk.__new__(Desk)
    d.client, d.n = client, 0
    d.post("start", confirmed=True, break_start=False,
           players=[dict(name="Ann", kit="lime"), dict(name="Bea", kit="yellow", **bea)])
    d.key = desk.load()["key"]
    return d


def test_shirt_warning_uses_the_colour_the_camera_sees(client):  # noqa: F811
    d = start(client, dict(seen="orange"))
    d.shot(pots=[1], first=1, kit="orange")
    assert (d.queue[0]["row"]["player"], d.queue[0]["shirt_of"]) == ("Ann", "Bea")
    d.post("reject", id=d.queue[0]["id"])
    d.shot(pots=[1], first=1, kit="yellow")
    assert d.queue[0]["shirt_of"] is None  # no player looks yellow to this camera


def test_without_a_camera_colour_the_shirt_name_is_used(client):  # noqa: F811
    d = start(client, {})
    d.shot(pots=[1], first=1, kit="yellow")
    assert (d.queue[0]["row"]["player"], d.queue[0]["shirt_of"]) == ("Ann", "Bea")


def test_camera_colour_stays_with_the_match_and_off_the_profile_and_broadcast(client):  # noqa: F811
    start(client, dict(seen=" Orange "))
    players = desk.load()["players"]
    assert (players[1]["kit"], players[1]["seen"]) == ("yellow", "orange")
    assert all("seen" not in p for p in desk.read(desk.STORE / "profiles.json", []))
    assert "seen" not in client.get("/desk/public").json["match"]["players"][1]


def test_players_seen_in_the_rack_are_not_given_a_colour_someone_already_has():
    m = dict(players=[dict(id="SHK-1", kit="yellow", seen="orange", name="Bea"),
                      dict(id="", kit="", name="Player 2")])
    desk.identify(m, ["orange", "lime"])
    assert m["players"][1]["kit"] == "lime"
