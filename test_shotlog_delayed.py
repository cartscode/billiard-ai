"""Regression tests for the overhead shooter and delayed falls."""
import numpy as np
import pytest

from shotlog.shirts import Named, Shirts
from shotlog.shooter import Shooter
from test_shotlog_racks import app, web, logging, finished

POCKETS = [(x, y) for y in (.1, .9) for x in (.1, .5, .9)]


def test_overhead_overlapping_boxes_with_extended_arm():
    frame = np.full((400, 800, 3), (90, 100, 95), np.uint8)
    frame[110:255,680:800] = (50, 145, 105)
    frame[154:167,425:450] = 220
    def find(*args, **kwargs):
        return [dict(box=[414,100,800,390],aim=.9),dict(box=[428,103,800,280],aim=.2)]
    s = Shooter(Shirts(2,'overhead'),find,['Hadley','Dennis PO'],'overhead')
    s.colours = ['lime','gray']
    s.reader = Named(s.colours,'overhead')
    for i in range(8):
        people,aim = s(frame,None,None,i/10,'cpu',None,dict(jersey=.65,stance=.5))
    assert len(people)==1 and aim=='Hadley' and not people[0]['official']
    assert s.decide(.7)['shirt']==0


def test_reversible_quarantine(app, web):
    m = logging(app,web)
    shirts = app.live.shooter.shirts
    for g in range(2):
        for _ in range(7):
            shirts.teach(g, np.eye(27)[g])
    shirts.teach(0,np.eye(27)[1])
    shirts.audit()
    assert shirts.counts()==[7,7]
    assert len(Shirts.load(shirts.dump()).isolated[0])==1
    sample = dict(match=m,group=0,index=0)
    assert len(web('/samples', sample | dict(restore=True))['active'])==8
    shirts.audit()
    assert shirts.counts()==[8,7]
    assert len(web('/samples', sample)['active'])==7


def edge(app,web,n=1):
    m=logging(app,web,first=0,on_table=[1,9],transitions='auto')
    key = f'{n}_ball' if n else 'cue_ball'
    e=finished('lip',10,edge=[n],after={key:[.115,.1]},table_pockets=POCKETS)
    app.live.record(e)
    return m,web('/state')['match']['shots'][0]['id']


def frames(app,start,count=5,blocked=False,visible=False):
    for i in range(count):
        t=start+i/10
        app.live.config['table_now']=dict(t=t,balls=[(1,.115,.1)] if visible else [],pockets=5 if blocked else 6,
                                          mouths=POCKETS[1:] if blocked else POCKETS,ready=True,moving=False)
        app.live.publish(b'',{},None,t,False)


@pytest.mark.parametrize('n',[0,1,9])
def test_confirmed_fall_updates_original_without_duplicate(app,web,n):
    m,shot=edge(app,web,n)
    app.book.edit(shot,{'player':0,'checked':False})
    frames(app,12.1,4)
    assert web('/state')['match']['shots'][0]['result']=='miss'
    frames(app,12.5)
    v=web('/state')['match']
    assert len(v['shots'])==1 and v['shots'][0]['id']==shot and v['shots'][0]['player']==0
    assert v['stats'][0]['misses']==0
    if n==0:
        assert v['shots'][0]['foul']=='Scratch' and v['next']==1
    elif n==9:
        assert v['score']==[1,0] and v['rack']==2
    else:
        assert v['shots'][0]['pots']==[dict(ball=1,pocket='top_left')] and v['next']==0
    web(f'/matches/{m}/undo',{})
    assert web('/state')['match']['shots'][0]['result']=='miss'


@pytest.mark.parametrize('late',[True,False])
def test_late_and_obscured_falls_wait_for_referee(app,web,late):
    m,shot=edge(app,web)
    frames(app,12.1,55 if late else 3,blocked=not late,visible=late)
    frames(app,17.6 if late else 12.4)
    s=web('/state')['match']['shots'][0]
    assert s['falls']['1'] and s['result']=='miss'
    web(f'/shots/{shot}/fall',dict(ball=1,decision='count'))
    assert web('/state')['match']['shots'][0]['result']=='pot'


def test_temporary_occlusion_and_next_stroke(app,web):
    edge(app,web)
    frames(app,12.1,3)
    frames(app,12.4,3,visible=True)
    app.live.record(dict(pending=True,capture_id='next',time=13))
    frames(app,13.1)
    s=web('/state')['match']['shots'][0]
    assert not s['falls'] and s['result']=='miss'


def test_tipping_cue_cannot_create_a_second_shot(app,web):
    edge(app,web,0)
    app.live.record(dict(pending=True,capture_id="tip",time=13))
    e=finished("tip",13,moved=False,first=None,scratch=True)
    e.update(rest={"cue_ball":[.115,.1]},paths={"cue_ball":[[13.1,.105,.1]]})
    app.live.record(e)
    shots=web("/state")["match"]["shots"]
    assert len(shots)==1 and shots[0]["foul"]=="Scratch"


def test_turn_conflict_requires_explicit_confirmation(app,web):
    m=logging(app,web,first=0)
    shot=app.book.add_camera(m,dict(time=3),dict(player=1,score=.91))
    assert web("/state")["match"]["shots"][0]["identity_conflict"]
    web(f"/shots/{shot}",dict(player=0),method="PATCH")
    assert not web("/state")["match"]["shots"][0]["identity_conflict"]


@pytest.mark.parametrize("n,blocked,fall", [(1,False,True),(0,False,True),(1,True,True),(1,False,False)])
def test_drop_during_settling(app, web, n, blocked, fall):
    logging(app, web, first=0, on_table=[1,9])
    live = app.live
    live.record(dict(pending=True, capture_id="settling", time=10))
    for i in range(20):
        t = 12 + i/10
        visible = i < 8 or not fall
        live.config["table_now"] = dict(t=t, ready=True, moving=True, pockets=6,
            mouths=POCKETS[1:] if blocked else POCKETS, balls=[(n,.115,.1)] if visible else [])
        live.publish(b"", {}, None, t, True)
    name = f"{n}_ball" if n else "cue_ball"
    live.record(finished("settling",10, lost=[n] if fall else [], table_pockets=POCKETS,
                         rest={name:[.5,.5]}, after={} if fall else {name:[.115,.1]}))
    shot, = web("/state")["match"]["shots"]
    if blocked or not fall:
        assert shot["result"] == "miss"
    elif n:
        assert shot["pots"] == [dict(ball=1, pocket="top_left")]
    else:
        assert shot["foul"] == "Scratch"
