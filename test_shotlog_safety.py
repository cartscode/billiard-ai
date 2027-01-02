import json

import numpy as np
import pytest

from shotlog.safety import POCKETS, analyse, draw
from test_shotlog_book import book, new, camera, last
from test_shotlog_racks import app, web, logging, finished

TABLE = [(x/100, y/50) for x,y in POCKETS]
HIDDEN = dict(cue_ball=[.15,.5], **{"1_ball":[.7,.5],"2_ball":[.45,.5]})
LONG = {"cue_ball":[.05,.5],"1_ball":[.95,.5]}


def test_geometry_and_lines():
    a = analyse(HIDDEN, TABLE[::-1], [1,2])
    assert a["access"] == "blocked" and a["blockers"] == [2] and a["score"] == 80
    assert not a["routes"]
    b = analyse(HIDDEN | {"2_ball":[.45,.54]}, TABLE, [1,2])
    assert b["access"] == "partial" and b["routes"]
    c = analyse(LONG, TABLE, [1])
    assert c["distance"] == 90 and c["score"] == 45 and c["access"] == "clear"
    for analysis in [a,b,c]:
        frame = np.zeros((540,960,3),np.uint8)
        draw(frame,json.loads(json.dumps(analysis)))
        assert np.count_nonzero(frame) > 500
    assert analyse(LONG, TABLE[:5], [1]) is None
    assert analyse(LONG, TABLE, [1,2]) is None
    assert analyse(LONG, TABLE, [2]) is None


def test_safety_statistics_and_turns(book):
    m = new(book, first=0, on_table=[1,2])
    s = analyse(HIDDEN, TABLE, [1,2])
    for shooter in [0,1]:
        camera(book,m,shooter,safety=s,auto_safety=True,first=1)
        assert last(book,m)["result"] == "safety"
        assert book.view(m)["next"] == 1-shooter
    camera(book,m,0,safety=s,auto_safety=True,scratch=True)
    assert last(book,m)["result"] == "foul"
    a,b = book.view(m)["stats"]
    assert a["safeties"] == a["successful_safeties"] == 1 and a["safety_success_pct"] == 100
    assert a["pot_share"] is None and a["misses"] == 0
    assert b["safety_escapes"] == b["forced_fouls"] == b["re_safeties"] == 1


def test_overrides_learning_and_auto_decide(book):
    m = new(book, first=0,on_table=[1])
    s = analyse(LONG,TABLE,[1])
    n = camera(book,m,0,safety=s,auto_safety=True)
    assert last(book,m)["safety_review"]
    book.mark_safety(n,"safety",automatic=True)
    assert not book.safety_examples() and not last(book,m)["safety_review"]
    book.mark_safety(n,"miss")
    assert analyse(LONG,TABLE,[1],book.safety_examples())["score"] < 45
    book.undo(m)
    assert not book.safety_examples()
    book.mark_safety(n,"safety")
    assert book.view(m)["stats"][0]["failed_safeties"] == 1
    m2 = new(book, first=0)
    assert analyse(LONG,TABLE,[1],book.safety_examples())["score"] > 45
    camera(book,m2,0,safety=s,auto_safety=True)
    assert last(book,m2)["result"] == "miss" and not last(book,m2)["safety_review"]
    camera(book,m2,1,[1],safety=s,auto_safety=True)
    assert last(book,m2)["result"] == "pot"


def test_live_uses_settled_table(app,web):
    logging(app,web,first=0,on_table=[1,2])
    web("/overlays",dict(shooting_lines=True))
    app.live.record(finished("defense",1,after=HIDDEN,table_pockets=TABLE))
    state=web("/state")
    shot=state["match"]["shots"][0]
    assert shot["result"]=="safety" and app.live.config["safety_view"]["low"]==1
    web(f"/shots/{shot['id']}/safety",dict(result="miss"))
    assert web("/state")["match"]["shots"][0]["result"]=="miss"
    web("/overlays",dict(auto_safety=False))
    app.live.record(finished("next",5,after=HIDDEN,table_pockets=TABLE))
    assert web("/state")["match"]["shots"][-1]["result"]=="miss"
    app.live.record(dict(pending=True,time=9,capture_id="moving"))
    assert app.live.config["safety_view"] is None


@pytest.mark.parametrize("score", [0, 29, 30])
def test_low_safety_score_stays_a_miss(book, score):
    m = new(book, first=0, on_table=[1])
    analysis = analyse(LONG, TABLE, [1]) | dict(score=score)
    shot = camera(book, m, 0, safety=analysis, auto_safety=True, first=1)
    book.mark_safety(shot, "safety", automatic=True)
    assert last(book, m)["result"] == "miss"
    assert not last(book, m)["safety_review"]
    stats = book.view(m)["stats"][0]
    assert stats["misses"] == 1 and stats["safeties"] == 0
