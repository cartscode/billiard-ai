"""Attack a running qa/venue_desk.py over real connections and print what happened.

python qa/venue_check.py FOLDER PORT [CERTIFICATE]
"""

import http.client
import json
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

folder, port = Path(sys.argv[1]), int(sys.argv[2])
cert = sys.argv[3] if len(sys.argv) > 3 else None
PIN = (folder / "pin.txt").read_text()
VENUE, HERE = "127.0.0.2", "127.0.0.1"
results = []


def check(name, ok, seen=""):
    results.append(ok)
    print("PASS" if ok else "FAIL", "·", name, "·", seen)


class Client:
    def __init__(self, address=VENUE, source=HERE):
        self.address, self.source, self.cookies = address, source, {}
        self.secure = bool(cert) and address == VENUE
        self.origin = f"http{'s' if self.secure else ''}://{address}:{port}"

    def open(self):
        if self.secure:
            context = ssl.create_default_context(cafile=cert)
            return http.client.HTTPSConnection(self.address, port, timeout=15, context=context, source_address=(self.source, 0))
        return http.client.HTTPConnection(self.address, port, timeout=15, source_address=(self.source, 0))

    def call(self, path, body=None, method=None, read=True, **headers):
        c = self.open()
        head = {"Content-Type": "application/json", "Origin": self.origin,
                "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())}
        head.update({k.replace("_", "-"): v for k, v in headers.items()})
        c.request(method or ("POST" if body is not None else "GET"), path,
                  json.dumps(body) if body is not None else None, {k: v for k, v in head.items() if v})
        r = c.getresponse()
        for line in r.msg.get_all("Set-Cookie") or []:
            k, v = line.split(";")[0].split("=", 1)
            self.cookies[k] = v
        if not read:
            return r.status, r, c
        text = r.read()
        c.close()
        try:
            return r.status, json.loads(text), r
        except ValueError:
            return r.status, text, r

    def sign_in(self, pin):
        s = self.call("/desk/access/status")[1]
        return self.call("/desk/access/sign-in", dict(operator=s["operators"][0]["id"], pin=pin))[0]


desk, stranger = Client(HERE), Client()
check("desk computer asks for the PIN", desk.call("/desk/state")[0] == 401)
check("desk computer signs in", desk.sign_in(PIN) == 200)
seen = {p: stranger.call(p)[0] for p in ("/", "/desk/public", "/desk/state", "/desk/program", "/static/guide.js", "/desk/vdo", "/nothing")}
check("a stranger sees no data", set(seen.values()) <= {302, 401, 403}, str(sorted(set(seen.values()))))
outside = Client(source="127.0.0.9")
check("an address outside the venue is refused", outside.call("/sign-in")[0] == 403)


def let_in(role, name):
    c = Client()
    code = c.call("/desk/access/ask", dict(name=name))[1]["code"]
    a = next(a for a in desk.call("/desk/access/devices")[1]["asking"] if a["code"] == code)
    assert desk.call("/desk/access/device", dict(id=a["id"], role=role))[0] == 200
    return c


tablet, screen = let_in("operator", "Test tablet"), let_in("view", "Test screen")
check("an allowed tablet still needs the PIN", tablet.call("/desk/state")[0] == 401)
check("the tablet signs in", tablet.sign_in(PIN) == 200 and tablet.call("/desk/state")[0] == 200)
check("a screen sees only the score", (screen.call("/desk/public")[0], screen.call("/desk/state")[0]) == (200, 403))
check("a screen cannot sign in", screen.call("/desk/access/sign-in", dict(operator="x", pin=PIN))[0] == 403)
players = [dict(name="Test Player A", id="", kit="lime"), dict(name="Test Player B", id="", kit="red")]
start = dict(op="start", confirmed=True, players=players, sources=[], live=False, start=0, break_start=False, arm=False,
             auto_assign=False, settings={})
check("the tablet starts a match", tablet.call("/desk/action", start)[0] == 200)
m = tablet.call("/desk/state")[1]["match"]
click = dict(op="shot", key=m["key"], revision=m["revision"], player=0, pots=[1], kind="Legal")
check("another website cannot score", tablet.call("/desk/action", click, Origin="http://evil.test")[0] == 403)
check("a missing origin cannot score", tablet.call("/desk/action", click, Origin="")[0] == 403)
check("another host name is refused", tablet.call("/desk/public", Host="evil.test")[0] == 403)
check("a screen cannot score", screen.call("/desk/action", click)[0] == 403)
answers = []
both = [threading.Thread(target=lambda c=c: answers.append(c.call("/desk/action", click)[0])) for c in (tablet, desk) * 5]
[t.start() for t in both], [t.join() for t in both]
check("ten clicks from two devices count once", sorted(answers) == [200] + [409] * 9, str(sorted(answers)))
rows = desk.call("/desk/record")[1]["rows"]
check("the record names who did it", len(rows) == 2 and rows[1]["by"].startswith("Test Ana · "), rows[-1]["by"])
r = screen.call("/desk/public")[2]
check("no server name is shown", r.getheader("Server") is None)
status, _, r = tablet.call("/desk/access/sign-out", {})
flags = r.getheader("Set-Cookie")
check("cookies are protected", all(f in flags for f in ("HttpOnly", "SameSite=Strict")) and ("Secure" in flags) == bool(cert), re.sub("=[^;]*;", "=…;", flags, count=1))
check("signing out works at once", tablet.call("/desk/state")[0] == 401)

wrong = "".join(str((int(d) + 3) % 10) for d in PIN)
tries = [tablet.sign_in(wrong) for _ in range(12)]
check("guessing is stopped after five tries", tries == [401] * 5 + [429] * 7)
check("the desk computer is not locked by that", Client(HERE).sign_in(PIN) == 200)

t = time.perf_counter()
status, _, _ = tablet.call("/desk/action", dict(x="y" * 200_000))
check("a large upload is refused", status == 413)
idle = []
for _ in range(130):
    s = socket.create_connection((VENUE, port), 5)
    s.sendall(b"GET / HTTP/1.1\r\n")
    idle.append(s)
ms = []
for _ in range(40):
    t = time.perf_counter()
    status = desk.call("/desk/state")[0]
    ms.append(1000 * (time.perf_counter() - t))
    assert status == 200
check("130 stuck connections do not slow the desk computer", sorted(ms)[37] < 300, f"95% within {sorted(ms)[37]:.0f} ms")
[s.close() for s in idle]
time.sleep(1)
check("the venue network recovers", screen.call("/desk/public")[0] == 200)

known = desk.call("/desk/access/devices")[1]["devices"]
desk.call("/desk/access/device", dict(id=next(d["id"] for d in known if d["name"] == "Test screen"), role="remove"))
check("a removed screen is out at once", screen.call("/desk/public")[0] == 403)
text = "".join(p.read_text(encoding="utf8") for p in folder.rglob("*.json*"))
check("the PIN is in no record", PIN not in text and wrong not in text)
listening = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
at = sorted({w[1] for w in map(str.split, listening.splitlines()) if len(w) > 3 and w[1].endswith(f":{port}") and w[3] == "LISTENING"})
check("only the two expected addresses listen", at == [f"{HERE}:{port}", f"{VENUE}:{port}"], str(at))
print(f"{sum(results)} of {len(results)} passed")
sys.exit(not all(results))
