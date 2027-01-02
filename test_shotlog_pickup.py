import pytest
from shotlog.placement import CueWatch
from test_shotlog_racks import app, web, logging, finished


def stroke(app, web, monkeypatch, contact=False):
    logging(app, web, first=0, on_table=[1, 9])
    live = app.live
    live.config["cue_watch"] = CueWatch()
    monkeypatch.setattr(live, "player", lambda call: dict(player=0, score=.98))
    live.record(finished("shot", 2, first=1 if contact else None, moved=contact, aim=1,
                         rest={"cue_ball": (.2,.5), "1_ball": (.7,.4)},
                         paths={"cue_ball": [[2,.3,.5],[2.2,.5,.5]]}))
    monkeypatch.setattr(live, "player", lambda call: dict(player=1, score=.99))
    return live


def see(live, t, x=None):
    live.observe_cue(dict(t=t, ready=True, pockets=6,
                          balls=[(1,.7,.4)] + ([(0,x,.5)] if x else [])))


@pytest.mark.parametrize("relocate", [True, False])
def test_foul_stays_with_shooter(app, web, monkeypatch, relocate):
    live = stroke(app, web, monkeypatch)
    see(live, 4, .5)
    live.config["cue_watch"].hand_at = 4.1
    see(live, 4.1)
    see(live, 4.3)
    see(live, 4.6 if relocate else 5.5, .8 if relocate else None)
    match = web("/state")["match"]
    shot, = match["shots"]
    assert shot["player"] == 0 and shot["foul"] == "No ball hit"
    assert match["next"] == 1 and live.in_hand
    assert match["stats"][0]["fouls"] == 1 and match["stats"][0]["misses"] == 0
    assert match["stats"][1]["shots"] == 0
    live.book.undo(live.match)
    assert not web("/state")["match"]["shots"][0]["foul"]


@pytest.mark.parametrize("case", ["contact", "occluded", "no_hand", "edited", "new_stroke", "expired"])
def test_no_automatic_foul(app, web, monkeypatch, case):
    live = stroke(app, web, monkeypatch, case == "contact")
    if case == "edited":
        live.book.edit(web("/state")["match"]["shots"][0]["id"], {"checked": True})
    if case == "new_stroke":
        live.record(dict(pending=True, capture_id="second", time=5))
    t = 40 if case == "expired" else 6
    see(live, t, .5)
    if case != "no_hand":
        live.overlap_at = t + .1
    see(live, t+.1)
    see(live, t+.3)
    see(live, t+.6, .5 if case == "occluded" else .8)
    assert not web("/state")["match"]["shots"][0]["foul"]


def test_pickup_begins_before_shot_finalizes(app, web, monkeypatch):
    logging(app, web, first=0, on_table=[1, 9])
    live = app.live
    monkeypatch.setattr(live, "player", lambda call: dict(player=0, score=.98))
    see(live, 3.5, .5)
    live.overlap_at = 3.6
    see(live, 3.6)
    see(live, 3.8)
    path = [[2+i/10, .1+i*.08, .5] for i in range(11)] + [[3.2,.91,.5]]
    live.record(finished("shot", 2, first=None, moved=False, lost=[0],
                         rest={"cue_ball": (.02,.5), "1_ball": (.7,.4)}, paths={"cue_ball": path}))
    see(live, 5)
    see(live, 6, .8)
    live.record(finished("placement", 6, first=None, moved=False))
    shot, = web("/state")["match"]["shots"]
    assert shot["foul"] == "No ball hit"
