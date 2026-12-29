"""The 31 checks of audit SHK-AUD-20261229-23d442f, over real HTTP against the real desk.

Only the camera worker is replaced: a script feeds it events. This checks how the software
behaves. It says nothing about how well a camera sees real balls.

    python -B qa/audit_checks.py [results.csv]

Everything runs in a temporary folder on 127.0.0.1 and is deleted afterwards.
"""

import csv
import io
import json
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def serve(folder, port):
    folder = Path(folder)
    worker = types.ModuleType("arena_capture")

    def run(config, stop, publish, record, scan=False):
        events, done = folder / "cam.jsonl", 0
        events.write_text("")
        while not stop.is_set():
            publish(b"\xff\xd8\xff\xd9", {}, None, time.monotonic() % 1000, False)
            lines = events.read_text().splitlines()
            for line in lines[done:]:
                e, done = json.loads(line), done + 1
                if e.get("die"):
                    raise ValueError("Camera unavailable")
                if "metrics" in e:
                    config["metrics"] = e["metrics"]
                    continue
                record(e)
            stop.wait(0.02)

    worker.run = run
    sys.modules["arena_capture"] = worker
    import App
    import matchdesk

    matchdesk.STORE, matchdesk.SIMULATION = folder / "matches", True
    App.app.run(host="127.0.0.1", port=port, threaded=True)


class Checks:
    def __init__(self, folder):
        self.folder, self.rows, self.shots = Path(folder), [], 0
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = None

    # ------------------------------------------------ the desk
    def boot(self):
        log = open(self.folder / "server.log", "ab")
        self.server = subprocess.Popen(
            [sys.executable, "-B", __file__, "--serve", str(self.folder), str(self.port)],
            stdout=log, stderr=subprocess.STDOUT)
        for _ in range(150):
            try:
                return self.http("/desk/state")
            except OSError:
                time.sleep(0.1)
        raise SystemExit("The desk did not start. " + (self.folder / "server.log").read_text()[-800:])

    def kill(self):
        self.server.kill()
        self.server.wait()

    def http(self, path, data=None):
        body = None if data is None else json.dumps(data).encode()
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", body, {"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(q, timeout=10)
            raw = r.read()
            return r.status, json.loads(raw) if "json" in r.headers["Content-Type"] else raw
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, json.loads(raw) if "json" in e.headers["Content-Type"] else raw[:80]

    @property
    def state(self):
        return self.http("/desk/state")[1]

    @property
    def m(self):
        return self.state["match"]

    def request(self, op, **data):
        """The request the operator page would send now."""
        m = self.m
        return dict(op=op, **(dict(key=m["key"], revision=m["revision"]) if m else {})) | data

    def act(self, op, **data):
        return self.http("/desk/action", self.request(op, **data))

    def until(self, ready, why):
        for _ in range(100):
            if ready():
                return
            time.sleep(0.05)
        raise AssertionError(why)

    def halt(self):
        self.act("stop")
        self.until(lambda: not self.state["running"], "the feed did not stop")

    def feed_on(self, op, **data):
        from simulation import CLEAN

        r = self.act(op, sources=[CLEAN], live=False, **data)
        if r[0] == 200:
            self.until(lambda: self.state["status"] == "Tracking", "the feed did not start")
        return r

    def start(self, players=2, **data):
        if self.m:
            self.halt()
        who = [dict(name=n, kit=k) for n, k in (("Ana", "lime"), ("Ben", "yellow"), ("Cy", "blue"), ("Di", "red"))]
        r = self.feed_on("start", confirmed=True, arm=False, players=who[:players], **data)
        assert r[0] == 200 and self.m["score"] == [0, 0] and not self.m["shots"], r
        return r

    # ------------------------------------------------ the camera
    def feed(self, *events):
        with open(self.folder / "cam.jsonl", "a") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)
        time.sleep(0.2)

    def see(self, finish=True, **facts):
        """The camera sees a shot. Nobody has decided it yet."""
        self.shots += 1
        name = f"c{self.shots}"
        self.feed(dict(pending=True, capture_id=name, time=self.shots, kit=facts.get("kit"), aim=None, source="Camera"))
        if finish:
            self.feed(dict(capture_id=name, kind="Auto", source="Camera", pots=[], scratch=False, first=None, rails=None,
                           time=self.shots, duration=2, estimated=bool(facts.get("first"))) | facts)
        return name

    def shot(self, **facts):
        """The camera sees a shot and the operator agrees with it."""
        name = self.see(**facts)
        guess = next(q for q in self.state["queue"] if q["id"] == name)["foul_guess"]
        r = self.act("confirm", id=name, **(dict(foul=True) if guess else {}))
        assert r[0] == 200, r

    def note(self, name, title, expected, got, ok):
        self.rows.append([name, title, expected, str(got), "PASS" if ok else "FAIL"])
        print(name, self.rows[-1][-1], title, "|", str(got)[:170])

    # ------------------------------------------------ the three cycles
    def normal(self):
        T, act = self.note, self.act
        r = self.start()
        T("QA1-01", "Start match, singles", "running, 0-0", (r[0], self.m["score"], self.state["status"]),
          r[0] == 200 and self.m["score"] == [0, 0] and self.state["running"])
        self.shot(pots=[3], first=1, rails=5)
        m = self.m
        T("QA1-02", "Legal break pots a ball", "A continues, 3 off the table", (m["current"], m["remaining"]),
          m["current"] == 0 and 3 not in m["remaining"])
        self.see(first=1, rails=2)
        r = act("confirm", id=self.state["queue"][0]["id"])
        m = self.m
        T("QA1-03", "Miss passes the turn", "B at the table", m["current"], m["current"] == 1)
        T("QA1-04", "Accept a camera call", "reviewed", (r[0], m["shots"][-1]["reviewed"]),
          r[0] == 200 and m["shots"][-1]["reviewed"])
        for n in (1, 2, 4, 5, 6, 7, 8, 9):
            self.shot(pots=[n], first=n, rails=1)
        m = self.m
        T("QA1-05", "Run-out ends the rack", "0-1, rack 2, B breaks", (m["score"], m["rack"], m["current"]),
          (m["score"], m["rack"], m["current"]) == ([0, 1], 2, 1))
        act("play")
        r = self.http("/desk/excel/" + m["key"])
        T("QA1-06", "Excel report", "valid file", (r[0], len(r[1])), r[0] == 200 and r[1][:2] == b"PK")
        from openpyxl import load_workbook

        rows = load_workbook(io.BytesIO(r[1]))["Shot Log"].max_row - 1
        T("QA1-07", "Report agrees with the log", len(m["shots"]), rows, rows == len(m["shots"]))
        c = self.http("/desk/career/" + m["players"][1]["id"])[1]["totals"]
        T("QA1-08", "Career totals", "8 balls, 1 rack", (c["balls"], c["racks"]), (c["balls"], c["racks"]) == (8, 1))
        r = self.http("/desk/broadcast")
        T("QA1-09", "Broadcast page serves", 200, r[0], r[0] == 200)
        self.halt()
        T("QA1-10", "Stopping the feed keeps the match", "0-1", self.m["score"], self.m["score"] == [0, 1])

    def complex(self):
        T, act = self.note, self.act
        self.start(4)
        self.shot(first=1, rails=4)
        self.shot(first=1, rails=2)
        T("QA2-01", "Scotch doubles order", "A2 at the table", self.m["current"], self.m["current"] == 2)
        self.start()
        self.shot(pots=[1], first=1, rails=5)
        self.shot(pots=[9], first=2, rails=1)
        T("QA2-02", "Combination 2 to 9", [1, 0], self.m["score"], self.m["score"] == [1, 0])
        act("play")
        self.shot(pots=[1], first=1, rails=5)
        self.shot(pots=[9], scratch=True, first=2)
        m = self.m
        T("QA2-03", "9 potted with a scratch", "9 back, B ball in hand", (m["score"], m["hand"], 9 in m["remaining"]),
          m["score"] == [1, 0] and m["hand"] and 9 in m["remaining"])
        act("undo")
        m = self.m
        T("QA2-04", "Undo the last shot", "A at the table, no foul, call waits again",
          (m["current"], m["hand"], len(self.state["queue"])),
          (m["current"], m["hand"], len(self.state["queue"])) == (0, False, 1))
        act("reject", id=self.state["queue"][0]["id"])
        act("push")
        self.shot(first=None)
        choice, r = self.m["choice"], act("pass")
        T("QA2-05", "Push-out, then pass back", "choice, then A again", (choice, r[0], self.m["current"]),
          choice and self.m["current"] == 0)
        self.shot(pots=[2, 3], first=2, rails=1)
        T("QA2-06", "Two balls in one shot", "2 and 3 off", self.m["remaining"], not {2, 3} & set(self.m["remaining"]))
        before = self.m["score"]
        wrong = self.see(pots=[9])
        shown = self.http("/desk/public")[1]["match"]["score"]
        T("QA2-07", "Uncertain 9, contact not seen", "score waits for the operator", (before, self.m["score"], shown),
          before == self.m["score"] == shown)
        shots = len(self.m["shots"])
        r = act("reject", id=wrong)
        last = self.m["edits"][-1]
        T("QA2-08", "Reject a wrong camera call", "gone, and on record", (r[0], last["action"]),
          r[0] == 200 and not self.state["queue"] and len(self.m["shots"]) == shots and last["action"] == "Rejected")
        first = self.m["shots"][-2]
        r = act("edit", index=first["event_index"], kind="Legal", pots=[], first=None, rails=None)
        m = self.m
        T("QA2-09", "Correct an earlier shot", "changed, later shots kept", (r[0], m["shots"][-2]["result"], len(m["shots"])),
          r[0] == 200 and len(m["shots"]) == shots and m["shots"][-1]["balls"] == "2, 3")
        self.start(race_to=9)
        self.halt()
        for _ in range(9):
            act("play")
            act("shot", kind="Legal", pots=[9])
        m = self.m
        T("QA2-10", "The operator chooses the race length", "race to 9 closes at 9", (m["score"], m["winner"]),
          m["score"] == [9, 0] and m["winner"] == 0)
        self.start()
        for _ in range(3):
            self.see(first=1, rails=0)
            self.see(first=1, rails=2)
        T("QA2-11", "Estimated fouls alone cannot award a rack", "no rack", (self.m["score"], len(self.state["queue"])),
          self.m["score"] == [0, 0] and not self.m["racks"])

    def failure(self):
        T, act = self.note, self.act
        self.start()
        self.shot(pots=[1], first=1, rails=5)
        open_shot = self.see(finish=False)
        self.feed(dict(die=1))
        self.until(lambda: not self.state["running"], "the feed did not end")
        s = self.state
        T("QA3-01", "Camera dies during a shot", "clear status, match kept", (s["status"], s["match"]["score"]),
          "error" in s["status"].lower() and len(s["match"]["shots"]) == 1)
        r = act("shot", kind="Legal", pots=[], resolve=open_shot)
        T("QA3-02", "Operator finishes the open shot", "Miss", (r[0], self.m["shots"][-1]["result"]), r[0] == 200)
        r = act("shot", kind="Legal", pots=[2])
        T("QA3-03", "Manual scoring without a camera", "2 off", (r[0], self.m["remaining"]),
          r[0] == 200 and 2 not in self.m["remaining"])
        before = self.m
        self.kill()
        began = time.time()
        self.boot()
        T("QA3-04", "Kill the desk and restart", "same shots and score", f"{time.time() - began:.1f} s",
          (self.m["shots"], self.m["score"]) == (before["shots"], before["score"]))
        r = self.feed_on("resume")
        T("QA3-05", "Resume tracking after a restart", "Tracking", (r[0], self.state["status"]), self.state["running"])
        old = self.see(finish=False)
        self.kill()
        self.boot()
        self.feed_on("resume")
        newer = self.see(first=3, rails=1)
        r = act("shot", kind="Legal", pots=[], resolve=old)
        waiting = [q["id"] for q in self.state["queue"]]
        T("QA3-06", "Settle a shot that a crash interrupted", "settled, newer call waits", (r[0], len(waiting)),
          r[0] == 200 and waiting == [newer])
        act("reject", id=newer)
        shots = len(self.m["shots"])
        click = self.request("shot", kind="Legal", pots=[])
        codes = [self.http("/desk/action", click)[0] for _ in range(2)]
        T("QA3-07", "The same click delivered twice", "one shot", (codes, len(self.m["shots"]) - shots),
          len(self.m["shots"]) - shots == 1)
        first = self.m["key"]
        self.start()
        self.halt()
        r = act("reopen", id=first)
        T("QA3-08", "Reopen the previous unfinished match", "first match is active", (r, self.m["key"] == first),
          self.m["key"] == first)
        old_file = next(p for p in (self.folder / "matches").glob("?" * 32 + ".json") if p.stem != self.m["key"])
        good = old_file.read_bytes()
        old_file.write_bytes(good[:40])
        r = self.http("/desk/state")
        T("QA3-09", "One damaged old match file", "desk still opens", r[0], r[0] == 200)
        old_file.write_bytes(good)
        r = self.http("/desk/state")
        T("QA3-10", "After the file is restored", "both listed", r[0], r[0] == 200 and len(r[1]["history"]) >= 2)


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        checks = Checks(folder)
        checks.boot()
        try:
            checks.normal()
            checks.complex()
            checks.failure()
        finally:
            checks.kill()
    rows = checks.rows
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", newline="", encoding="utf8") as f:
            csv.writer(f).writerows([["id", "check", "expected", "actual", "status"], *rows])
    passed = sum(r[-1] == "PASS" for r in rows)
    print(f"{passed} of {len(rows)} passed")
    return passed != len(rows)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2], int(sys.argv[3]))
    else:
        sys.exit(main())
