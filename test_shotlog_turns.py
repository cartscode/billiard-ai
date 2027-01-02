import numpy as np
import pytest

from shotlog.shooter import Shooter
from shotlog.shirts import Shirts
from test_shotlog_racks import app, web, logging, finished


def person():
    box = [10, 10, 150, 150]
    s = Shooter(Shirts(2), lambda *a, **kw: [dict(box=box.copy(), aim=person.aim)], ["A","B"])
    s.reader = type("Reader", (), {"votes": lambda self, *a: person.votes})()
    person.aim = 1
    person.votes = [1.,0.,0.]
    return s, box


def frame(s, t, value=125):
    s(np.full((180,200,3),value,np.uint8), None, None, t, "cpu", None, dict(stance=.5, jersey=.65))
    return s.people[0]


def test_turn_lock():
    s, box = person()
    s.set_turn(1, 0)
    person.votes = [.1,.9,0]
    for t in (0,.1):
        assert not frame(s,t).get("locked")
    assert frame(s,.2)["locked"] == 1
    person.votes = [1.,0.,0.]
    for i in range(3,35):
        assert frame(s,i/10)["shirt"] == 0
    s.set_turn(1,0)
    assert frame(s,3.5)["locked"] == 1
    s.set_turn(1,1)
    assert not frame(s,3.6).get("locked")


@pytest.mark.parametrize("confidence,count", [(.94,4),(.95,2),(.95,3),(1.,10)])
def test_visible_opponent_cannot_override_turn(app,web,confidence,count):
    logging(app,web,first=0)
    s, _ = person()
    person.votes = [1-confidence,0,confidence]
    for i in range(count):
        frame(s,i/10)
    result = app.live.name(s.decide((count-1)/10))
    assert result["player"] == 0
    assert result["who"]["code"] == "turn" and result["who"]["sample"] is None


def test_invisible_jersey_turns(app,web):
    logging(app,web,first=0)
    for i, pots in enumerate(([1],[],[],[])):
        app.live.record(finished(str(i),10*i+1,pots,first=i+1))
    match = web("/state")["match"]
    assert [s["player"] for s in match["shots"]] == [0,0,1,0]
    assert all(s["who"]["code"] == "turn" and not s["can_learn"] for s in match["shots"])


def test_referee_needs_more_than_position_and_returns(app, web):
    logging(app,web,first=0)
    s, box = person()
    app.live.shooter = s
    s.layout = "overhead"
    person.aim = 0
    for i in range(6):
        p = frame(s,i/10,35)
        app.live.observe_cue(dict(t=i/10,ready=True,pockets=6,
            balls=[(j,.32+.01*j,.5) for j in range(1,8)]))
    assert not p["official"]
    box[0] += 5
    assert frame(s,.6,35)["official"]
    s.rack_points = []
    for i in range(3):
        p = frame(s,5+i/10,35)
    assert p["official"] and not s.seen[-1][2]
    person.aim = 1
    for i in range(5):
        p = frame(s,6+i/10,35)
    assert not p["official"]


def test_referee_pickup_does_not_take_a_turn(app, web, monkeypatch):
    from test_shotlog_pickup import stroke, see
    live = stroke(app, web, monkeypatch)
    live.shooter.layout = "overhead"
    live.shooter.frame = np.zeros((100,200,3),np.uint8)
    see(live,4,.5)
    live.shooter.people = [dict(official=True,box=[85,25,115,75])]
    see(live,4.1)
    see(live,4.3)
    see(live,4.6,.8)
    live.record(finished("placement",4.6,first=None,moved=False))
    match = web("/state")["match"]
    shot, = match["shots"]
    assert shot["player"] == 0 and shot["foul"] == "No ball hit"
    assert match["next"] == 1


def test_rack_handling_then_real_break(app,web):
    from simulation import RACK, SPREAD
    logging(app, web, first=0)
    live = app.live
    live.racking_at = 1
    live.record(dict(pending=True, capture_id="setup", time=1))
    live.racking_at = 3
    live.record(finished("setup",1,after={f"{k}_ball":v for k,v in RACK.items()}))
    assert not web("/state")["match"]["shots"]
    live.record(finished("break",4,after={f"{k}_ball":v for k,v in SPREAD.items()}))
    assert len(web("/state")["match"]["shots"]) == 1


def test_turn_overlay_after_tracking_loss_does_not_train():
    s, _ = person()
    s.set_turn(1, 1)
    person.votes = [0,0,1]
    for t in (0,.1,.2):
        frame(s,t)
    person.votes = [1,0,0]
    p = frame(s,6)
    assert p["kit"] == "B [turn order]" and p["shirt"] is None
    assert s.seen[-1][2][0]["shirt"] is None
    s.set_turn(1,0)
    assert frame(s,6.1)["kit"] == "A [turn order]"


def test_aim_memory_expires():
    s, _ = person()
    s.set_turn(1,None)
    person.votes = [0,1,0]
    for t in (0,.1,.2):
        frame(s,t)
    s.hold(9)
    assert s.decide(9)["code"] == "remembered"
    s.hold(11)
    assert s.decide(11)["shirt"] is None


def test_auto_score_only_once_and_undo(app,web):
    m = logging(app,web,first=0,on_table=[9],transitions="confirm")
    app.live.record(finished("win",1,[9],first=9))
    v = web("/state")["match"]
    shot = v["shots"][0]
    assert shot["can_score"] and v["score"] == [0,0]
    for _ in range(2):
        result = web(f"/matches/{m}/rack",dict(action="auto_score",shot=shot["id"]))
        assert result["score"] == [1,0] and result["next"] == 0
    web(f"/matches/{m}/undo",{})
    result = web(f"/matches/{m}/rack",dict(action="auto_score",shot=shot["id"]))
    assert result["score"] == [0,0]


@pytest.mark.parametrize("extra", [dict(scratch=True),dict(unsure_yellow=True),dict(first=4)])
def test_auto_score_refuses_disputed_nine(app, web, extra):
    m = logging(app,web,first=0,on_table=[9])
    app.live.record(finished("win",1,[9],first=9) | extra)
    shot = web("/state")["match"]["shots"][0]
    v = web(f"/matches/{m}/rack",dict(action="auto_score",shot=shot["id"]))
    assert v["score"] == [0,0]


def test_corrected_shot_changes_inferred_turn(app,web):
    logging(app,web,first=0,on_table=[1,2,9])
    app.live.record(finished("a",1,first=1))
    app.live.record(finished("b",5,first=2))
    v = web("/state")["match"]
    assert v["shots"][1]["player"] == 1
    app.book.edit(v["shots"][0]["id"],dict(pots=[dict(ball=1)]))
    assert web("/state")["match"]["shots"][1]["player"] == 0


def test_previous_player_visible_during_opponents_run(app, web, monkeypatch):
    logging(app, web, first=0, on_table=[1, 2, 9])
    live = app.live
    monkeypatch.setattr(live, "player", lambda call: dict(player=0, score=1))
    for i, pots in enumerate([[], [1], [], []]):
        live.record(finished(str(i), 10*i+1, pots, first=1 if i < 2 else 2))
    view = web("/state")["match"]
    assert [s["player"] for s in view["shots"]] == [0, 1, 1, 0]
    assert view["stats"][1]["balls"] == 1
    assert view["shots"][1]["who"]["code"] == "turn"


def test_automatic_confirmation_does_not_freeze_turn(app, web, monkeypatch):
    logging(app, web, first=0, on_table=[1, 2, 9])
    live = app.live
    for i in range(4):
        monkeypatch.setattr(live, "player", lambda call: dict(player=i%2, score=1))
        live.record(finished(str(i), 10*i+1, first=1))
    a,b,c,d = web("/state")["match"]["shots"]
    web(f"/shots/{b['id']}",dict(checked=True,automatic=True),method="PATCH")
    web(f"/shots/{d['id']}",dict(checked=True),method="PATCH")
    web(f"/shots/{a['id']}",dict(player=1),method="PATCH")
    view = web("/state")["match"]
    assert [s["player"] for s in view["shots"]] == [1,0,1,1]
    assert view["shots"][1]["confirmed"] is None
    assert view["shots"][3]["confirmed"] == 1
