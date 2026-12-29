"""Camera calls are proposals. Only an operator decision changes the public score."""

import random

import pytest

import App
import matchdesk as desk


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "STORE", tmp_path / "matches")
    monkeypatch.setattr(desk, "session", dict(running=False, crops={}, status="Idle"))
    monkeypatch.setattr(desk, "active_config", {})
    monkeypatch.setattr(desk, "stop", desk.threading.Event())
    return App.app.test_client()


class Desk:
    """One singles match, driven the way the page and the capture loop drive it."""

    def __init__(self, client, **start):
        self.client, self.n = client, 0
        self.post(
            "start",
            confirmed=True,
            players=[dict(name="Ann", kit="lime"), dict(name="Bea", kit="yellow")],
            **start,
        )
        self.key = desk.load()["key"]
        desk.active_config["key"] = self.key

    def post(self, op, ok=True, **data):
        r = self.client.post("/desk/action", json=dict(op=op, key=getattr(self, "key", None), **data))
        assert (r.status_code == 200) == ok, r.data
        return r.json

    @property
    def state(self):
        return self.client.get("/desk/state").json

    @property
    def match(self):
        return self.state["match"]

    @property
    def queue(self):
        return self.state["queue"]

    def camera(self, **event):
        with desk.lock:
            desk.camera_event(desk.load(), event)

    def begin(self, t=1.0):
        self.n += 1
        name = f"shot{self.n}"
        self.camera(pending=True, capture_id=name, time=t, source="Camera")
        return name

    def shot(self, t=1.0, **found):
        name = self.begin(t)
        self.camera(
            **dict(
                dict(capture_id=name, kind="Auto", source="Camera", time=t, duration=2.0,
                     pots=[], first=None, rails=None, scratch=False, estimated=False),
                **found,
            )
        )
        return name


PUBLIC = ("score", "racks", "winner", "stats", "shots", "remaining", "current", "streak", "rack", "hand", "phase")


def public(match):
    return {k: match[k] for k in PUBLIC}


def test_no_camera_sequence_changes_the_public_match(client):
    d = Desk(client)
    before = public(d.match)
    rng = random.Random(7)
    waiting = []
    for i in range(1000):
        kind = rng.choice(["begin", "entry", "finish", "seen", "stray"])
        if kind == "begin":
            waiting.append(d.begin(i))
        elif kind == "entry" and waiting:
            d.camera(capture_id=waiting[-1], entry="9_ball", pocket="top_left", time=i)
        elif kind == "finish" and waiting:
            d.camera(capture_id=waiting.pop(), kind="Auto", source="Camera", time=i,
                     pots=rng.sample(range(1, 10), rng.randint(0, 4)), first=rng.choice([None, 1, 5]),
                     rails=rng.choice([None, 0, 4]), scratch=rng.random() < 0.2, estimated=True,
                     kit=rng.choice([None, "lime", "yellow"]))
        elif kind == "seen":
            d.camera(seen_again=rng.randint(1, 9), time=i)
        else:
            d.camera(capture_id="nobody", kind="Auto", pots=[9], time=i)
    assert public(d.match) == before
    assert before["score"] == [0, 0] and before["shots"] == []
    assert not desk.stop.is_set()


def test_confirm_scores_the_call_once(client):
    d = Desk(client)
    name = d.shot(pots=[9], first=1)
    assert d.match["score"] == [0, 0]
    assert [q["id"] for q in d.queue] == [name]
    assert d.queue[0]["row"]["result"] == "Golden break" and d.queue[0]["row"]["score_after"] == "1 - 0"
    d.post("confirm", id=name)
    assert d.match["score"] == [1, 0] and d.queue == []
    assert d.match["shots"][0]["reviewed"] and not d.match["shots"][0]["review"]
    assert d.match["edits"][-1]["action"] == "Confirmed"
    d.post("confirm", ok=False, id=name)
    assert d.match["score"] == [1, 0]


def test_reject_leaves_no_trace_in_the_score(client):
    d = Desk(client)
    before = public(d.match)
    d.post("reject", id=d.shot(pots=[1, 9], first=1))
    assert public(d.match) == before and d.queue == []
    assert d.match["edits"][-1]["action"] == "Rejected"


def test_correct_replaces_the_camera_facts(client):
    d = Desk(client)
    name = d.shot(t=12.5, pots=[9], first=1)
    d.post("shot", resolve=name, kind="Legal", pots=[2])
    m = d.match
    assert m["score"] == [0, 0] and d.queue == []
    assert m["shots"][0]["balls"] == "2" and m["shots"][0]["time"] == 12.5
    assert m["edits"][-1]["action"] == "Corrected"


def test_correct_can_name_the_shooter(client):
    d = Desk(client, break_start=False)
    d.post("shot", resolve=d.shot(pots=[1], first=1), kind="Legal", pots=[1], player=1)
    assert d.match["shots"][0]["player"] == "Bea" and d.match["current"] == 1
    d.post("shot", ok=False, kind="Legal", pots=[2], player=5)


def test_calls_are_decided_in_the_order_they_happened(client):
    d = Desk(client)
    first, second = d.shot(t=1, pots=[1], first=1), d.shot(t=9, pots=[2], first=2)
    d.post("confirm", ok=False, id=second)
    d.post("shot", ok=False, resolve=second, kind="Legal", pots=[2])
    d.post("shot", ok=False, kind="Legal", pots=[3])  # a manual shot would jump the queue
    assert d.match["shots"] == []
    assert d.queue[1]["row"]["lowest"] == 2  # the preview assumes the first call stands
    d.post("reject", id=second)
    d.post("confirm", id=first)
    assert [r["balls"] for r in d.match["shots"]] == ["1"]


def test_guessed_foul_needs_an_explicit_answer(client):
    d = Desk(client, break_start=False)
    name = d.shot(pots=[], first=5, estimated=True)
    assert d.queue[0]["foul_guess"] == "Wrong first ball"
    d.post("confirm", ok=False, id=name)
    d.post("confirm", ok=False, id=name, foul="no")
    assert d.match["shots"] == []
    d.post("confirm", id=name, foul=False)
    assert d.match["shots"][0]["foul"] == "" and d.match["streak"] == [0, 0]
    d.post("confirm", id=d.shot(pots=[], first=5, estimated=True), foul=True)
    assert d.match["shots"][1]["foul"] == "Wrong first ball" and d.match["hand"]


def test_scratch_is_one_plain_confirmation(client):
    d = Desk(client, break_start=False)
    name = d.shot(pots=[9], first=1, scratch=True)
    assert d.queue[0]["foul_guess"] == ""
    d.post("confirm", id=name)
    assert d.match["shots"][0]["foul"] == "Scratch" and 9 in d.match["remaining"]


def test_unfinished_shot_can_be_corrected_or_rejected_but_not_confirmed(client):
    d = Desk(client)
    name = d.begin()
    d.camera(capture_id=name, entry="3_ball", pocket="top_left", time=2)
    assert d.queue[0]["row"] is None and d.queue[0]["entries"] == {"3_ball": ["top_left", 2]}
    d.camera(capture_id=name, entry="3_ball", pocket=None, time=3)  # it rolled back out
    assert d.queue[0]["entries"] == {}
    d.post("confirm", ok=False, id=name)
    d.post("shot", kind="Legal", pots=[1])  # manual scoring keeps working
    d.post("shot", resolve=name, kind="Legal", pots=[2])
    assert [r["balls"] for r in d.match["shots"]] == ["1", "2"]
    late = d.begin()
    d.post("reject", id=late)
    d.camera(capture_id=late, kind="Auto", pots=[9], time=9)
    assert d.queue == [] and d.match["score"] == [0, 0]


def test_push_out_stays_with_the_declared_shot(client):
    d = Desk(client)
    d.post("confirm", id=d.shot(pots=[1], first=1))
    d.post("push")
    name = d.shot(pots=[], first=5, estimated=True)
    assert not d.match["push_pending"] and d.queue[0]["foul_guess"] == ""
    d.post("confirm", id=name)
    assert d.match["choice"]


def test_confirmed_rack_keeps_tracking_when_later_calls_are_waiting(client):
    d = Desk(client)
    win, later = d.shot(t=1, pots=[9], first=1), d.shot(t=60, pots=[1], first=1)
    d.post("confirm", id=win)
    assert d.match["phase"] == "playing"
    d.post("reject", id=later)
    d.post("confirm", id=d.shot(t=90, pots=[9], first=1))
    assert d.match["phase"] == "break"


def test_match_stops_only_when_the_thirteenth_rack_is_confirmed(client):
    d = Desk(client)
    names = [d.shot(t=i, pots=[9], first=1) for i in range(13)]
    assert d.match["winner"] is None and not desk.stop.is_set()
    for name in names[:12]:
        d.post("confirm", id=name)
    assert d.match["score"] == [12, 0] and not desk.stop.is_set()
    d.post("confirm", id=names[12])
    assert d.match["winner"] == 0 and desk.stop.is_set() and d.match["phase"] == "final"


def test_waiting_pot_is_not_proposed_twice_and_returns_on_reject(client):
    d = Desk(client, break_start=False)
    name = d.shot(t=4, pots=[1], first=1)
    assert 1 in d.match["remaining"]
    assert 1 not in desk.active_config["remaining"] and desk.active_config["watched"][1] is None
    d.post("reject", id=name)
    assert 1 in desk.active_config["remaining"] and 1 not in desk.active_config["watched"]


def test_waiting_nine_is_watched_only_until_the_next_rack(client):
    d = Desk(client)
    name = d.shot(t=20, pots=[9], first=1)  # lasts two seconds
    assert desk.active_config["watched"][9] == 32
    assert sorted(desk.active_config["remaining"]) == list(range(1, 10))
    d.camera(seen_again=9, time=24)
    assert d.queue[0]["seen_again"] == [9] and d.state["seen_again"] == {"9": 24}
    d.post("reject", id=name)
    assert d.state["seen_again"] == {}


def test_seen_again_alarm_for_a_confirmed_ball_can_be_dismissed(client):
    d = Desk(client, break_start=False)
    d.post("confirm", id=d.shot(pots=[1], first=1))
    d.camera(seen_again=4, time=8)  # the 4 was never called, so nothing to warn about
    d.camera(seen_again=1, time=9)
    assert d.state["seen_again"] == {"1": 9}
    d.post("dismiss", ball=1)
    assert d.state["seen_again"] == {} and d.match["shots"][0]["balls"] == "1"


def test_any_past_shot_can_be_corrected_and_later_scores_recompute(client):
    d = Desk(client)
    d.post("confirm", id=d.shot(pots=[9], first=1))
    d.post("play")
    d.post("shot", kind="Legal", pots=[1])
    d.post("shot", kind="Legal", pots=[2])
    assert d.match["score"] == [1, 0] and d.match["rack"] == 2
    d.post("edit", index=0, kind="Legal", pots=[2])
    m = d.match
    assert m["score"] == [0, 0] and m["rack"] == 1 and m["phase"] == "playing"
    assert m["conflicts"] == [3]  # shot 3 also claims the 2-ball
    assert m["edits"][-1]["action"] == "Edited" and m["edits"][-1]["number"] == 1
    d.post("edit", index=2, kind="Legal", pots=[3], player=0)
    assert d.match["conflicts"] == [] and d.match["remaining"] == [4, 5, 6, 7, 8, 9]
    d.post("edit", ok=False, index=2, kind="Legal", pots=[1])  # already down in shot 2
    d.post("edit", ok=False, index=50, kind="Legal", pots=[])
    d.post("edit", ok=False, index=1, kind="Nonsense", pots=[])


def test_a_false_shot_can_be_removed_from_the_middle(client):
    d = Desk(client, break_start=False)
    for n in (1, 2, 3):
        d.post("shot", kind="Legal", pots=[n])
    d.post("remove", index=1)
    assert [r["balls"] for r in d.match["shots"]] == ["1", "3"]
    assert 2 in d.match["remaining"] and d.match["edits"][-1]["action"] == "Removed"


def test_edit_can_finish_and_reopen_a_match(client):
    d = Desk(client)
    for _ in range(12):
        d.post("shot", kind="Legal", pots=[9])
    d.post("shot", kind="Legal", pots=[1])
    d.post("edit", index=12, kind="Legal", pots=[9])
    assert d.match["winner"] == 0 and d.match["phase"] == "final"
    d.post("edit", index=12, kind="Legal", pots=[1])
    assert d.match["winner"] is None and d.match["phase"] == "playing"


def test_queue_is_kept_out_of_the_public_match_and_the_archive(client):
    d = Desk(client)
    d.shot(pots=[9], first=1)
    s = d.state
    assert "proposals" not in s["match"] and "seen_again" not in s["match"] and len(s["queue"]) == 1
    assert client.get("/desk/state?id=" + d.key).json["queue"] == []


def test_queue_survives_a_restart(client):
    d = Desk(client)
    name = d.shot(pots=[1], first=1)
    desk.active_config.clear()
    desk.session.clear()
    desk.session.update(running=False, crops={}, status="Ready")
    d.post("confirm", id=name)
    assert d.match["shots"][0]["balls"] == "1"


def test_operator_can_follow_the_shirt_warning(client):
    d = Desk(client, break_start=False)
    name = d.shot(pots=[1], first=1, kit="yellow")
    assert d.queue[0]["row"]["player"] == "Ann" and "turn order" in d.queue[0]["row"]["review"]
    d.post("shot", resolve=name, kind="Legal", pots=[1], player=1)
    assert d.match["shots"][0]["player"] == "Bea"


def test_confirmed_call_is_not_rejudged_when_an_older_shot_changes(client):
    d = Desk(client, break_start=False)
    d.post("confirm", id=d.shot(pots=[1], first=1, estimated=True))
    d.post("confirm", id=d.shot(pots=[2], first=2, estimated=True))
    d.post("remove", index=0)  # the 1 is lowest again, but the operator ruled the 2 legal
    assert d.match["shots"][0]["foul"] == "" and d.match["shots"][0]["result"] == "Pot"
    d.post("confirm", id=d.shot(pots=[3], first=1, scratch=True))
    assert d.match["shots"][1]["foul"] == "Scratch"


def test_manual_scoring_works_after_the_camera_process_fails(client, monkeypatch):
    import arena_capture

    def broken(*args, **kwargs):
        raise RuntimeError("camera lost")

    monkeypatch.setattr(arena_capture, "run", broken)
    d = Desk(client, break_start=False)
    d.begin()
    desk.capture(dict(key=d.key, sources=["0"], settings=desk.DEFAULTS), d.key)
    assert d.state["status"] == "Capture error · camera lost" and not d.state["running"]
    d.post("shot", kind="Legal", pots=[1])
    d.post("shot", kind="Legal", pots=[9])
    assert d.match["score"] == [1, 0]
