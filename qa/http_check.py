"""Check a running simulation desk over HTTP: guards, duplicate clicks and response times.

python qa/http_check.py http://127.0.0.1:5020     It refuses to touch a desk with real records.
"""

import http.client
import json
import sys
import threading
import time
from urllib.parse import urlsplit

host = urlsplit(sys.argv[1]).netloc
local = threading.local()


def call(path, body=None, **headers):
    c = http.client.HTTPConnection(host, timeout=20)
    t = time.perf_counter()
    c.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None,
              {"Content-Type": "application/json", **headers})
    r = c.getresponse()
    text = r.read()
    ms = (time.perf_counter() - t) * 1000
    c.close()
    try:
        return r.status, json.loads(text), ms
    except ValueError:
        return r.status, None, ms


def spread(ms):
    ms = sorted(ms)
    return dict(n=len(ms), p50_ms=round(ms[len(ms) // 2], 1), p95_ms=round(ms[int(len(ms) * 0.95)], 1),
                max_ms=round(ms[-1], 1))


state = call("/desk/state")[1]
assert state["simulation"] is True, "This is not a simulation desk"
out = {}
out["other website reads the score"] = call("/desk/public", Origin="https://example.test")[0]
out["other website sends an action"] = call("/desk/action", {"op": "undo"}, Origin="https://example.test")[0]
out["foreign host name"] = call("/desk/public", Host="example.test")[0]
out["own page"] = call("/desk/public", Origin=f"http://{host}")[0]

people = [dict(name="Test Player A", id="", kit="lime"), dict(name="Test Player B", id="", kit="red")]
status, answer, _ = call("/desk/action", dict(op="start", confirmed=True, players=people, sources=[], live=False,
                                               start=0, break_start=False, arm=False, auto_assign=False, settings={}))
assert status == 200, answer
match = call("/desk/state")[1]["match"]
key = match["key"]

# Ten copies of one click at the same moment: exactly one may count.
answers = []
click = dict(op="shot", key=key, revision=match["revision"], player=0, pots=[1], kind="Legal")
threads = [threading.Thread(target=lambda: answers.append(call("/desk/action", click)[0])) for _ in range(10)]
[t.start() for t in threads]
[t.join() for t in threads]
match = call("/desk/state")[1]["match"]
out["ten identical clicks"] = dict(accepted=answers.count(200), refused=answers.count(409), shots=len(match["shots"]))

write, state_ms, public_ms = [], [], []
for i in range(200):
    status, answer, ms = call("/desk/action", dict(op="shot", key=key, revision=match["revision"],
                                                   player=match["current"], pots=[], kind="Safety"))
    assert status == 200, answer
    write.append(ms)
    _, state, ms = call("/desk/state")
    state_ms.append(ms)
    match = state["match"]
    public_ms.append(call("/desk/public")[2])
out["save one shot"] = spread(write)
out["operator refresh"] = spread(state_ms)
out["public score"] = spread(public_ms)
out["shots in match at the end"] = len(match["shots"])
print(json.dumps(out, indent=1))
