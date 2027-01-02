"""Jersey matching, operator overrides and persistent recognition settings."""
import numpy as np
from shotlog.shirts import Named, Shirts
from shotlog.shooter import Shooter
from shotlog.profiles import Profiles
from test_shotlog_server import app, web, post, get, RED_BLUE

BOX = [0, 0, 100, 100]


def run(mode, image, confirm=False):
    s = Shooter(Shirts(2), lambda *args, **kw: [dict(box=BOX, aim=0.0)], ['Ana','Ben'])
    s.reader, s.mode = Named(['red','blue']), mode
    for i in range(35):
        s(image, None, None, i / 5, 'cpu', None, dict(stance=.5, jersey=.65))
        if confirm and i == 3:
            s.teach(0, 0)
    return s


def test_three_modes_and_clear_samples():
    red = np.full((100,100,3), (35,35,210), np.uint8)
    assert run('manual', red).shirts.counts() == [0,0]
    assert run('semi', red).shirts.counts() == [0,0]
    assert run('semi', red, True).shirts.counts() == [24,0]
    assert run('auto', red).shirts.counts() == [24,0]


def test_glove_requires_a_dark_uniform_and_can_be_overridden():
    black = np.full((100,100,3), 35, np.uint8)
    assert not run('auto', black).people[0]['official']
    black[55:66, 5:16] = 230
    s = run('auto', black)
    assert s.people[0]['official'] and not s.seen[-1][2]
    assert s.shirts.counts() == [0,0]
    assert not run('semi', black, True).people[0]['official']
    assert not run('manual', black).people[0]['official']


def test_trim_disambiguates_players():
    red = np.full((100,100,3), (35,35,210), np.uint8)
    red[:, :12] = (205, 70, 20)
    assert Named(['red','red'],secondary=['blue','white']).votes(red, BOX) == [0,1,0]


def test_profiles_survive_new_match_but_not_uniform_or_view_change(app, web):
    post(web, '/matches', dict(players=RED_BLUE))
    post(web, '/recognition', dict(mode='auto'))
    post(web, '/recognition', dict(mode='bad'), ok=False)
    app.live.shooter.shirts.teach(0, [1]+[0]*26)
    app.live.keep()
    profiles = Profiles(app.live.folder)
    assert profiles.mode == 'auto'
    assert profiles.restore(RED_BLUE,[0,1],'two').counts() == [0,0]
    post(web,'/matches',dict(players=RED_BLUE[::-1]))
    assert get(web,'/state')['shirts']['counts'] == [0,1]
    post(web,'/matches',dict(players=[RED_BLUE[0] | dict(secondary='white'),RED_BLUE[1]]))
    assert get(web,'/state')['shirts']['counts'] == [0,0]
    post(web,'/matches',dict(players=RED_BLUE))
    post(web,'/forget',dict(player=0))
    assert Profiles(app.live.folder).restore(RED_BLUE,[0,1],'overhead').counts() == [0,0]
