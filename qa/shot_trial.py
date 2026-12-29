"""How often are pots, first contact, rails and scratches called right? Simulated play with known answers.

python qa/shot_trial.py [shots] [--fps 10] [--seed 1] [--list]
Balls follow simple physics. The camera sees them ten times a second with jitter, misses fast balls
and sometimes has an arm in the way. This measures the shot logic only, not how well a camera sees
real balls.
"""

import argparse
import math
import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True

A = 9 / 16
R = 0.0072  # ball radius in picture widths; a 9 ft table is 0.64 widths long
POCKETS = [(x, y * A) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
LO, HI = (0.18 + 0.006, 0.2 * A + 0.006), (0.82 - 0.006, 0.8 * A - 0.006)
MOUTH = (0.035, 0.062)
SLOWING, STEP = 0.045, 0.001


class Table:
    def __init__(self, rng):
        self.rng, self.pos, self.vel, self.down, self.t = rng, {}, {}, {}, 0.0
        for n in range(10):
            self.place(n)

    def place(self, n):
        while True:
            p = self.rng.uniform(LO[0] + 0.02, HI[0] - 0.02), self.rng.uniform(LO[1] + 0.02, HI[1] - 0.02)
            if all(math.dist(p, q) > 3 * R for k, q in self.pos.items() if k != n):
                self.pos[n], self.vel[n] = p, (0.0, 0.0)
                return

    def aim(self):
        """A shot at the lowest ball into some pocket, played with a human amount of error."""
        rng, cue = self.rng, self.pos[0]
        low = min(n for n in self.pos if n)
        ball = self.pos[low]
        best = max(POCKETS, key=lambda p: self.straight(cue, ball, p) + rng.uniform(0, 0.3))
        d = math.dist(ball, best) or 1
        ghost = ball[0] - (best[0] - ball[0]) / d * 2 * R, ball[1] - (best[1] - ball[1]) / d * 2 * R
        angle = math.atan2(ghost[1] - cue[1], ghost[0] - cue[0]) + rng.gauss(0, 0.006)
        if rng.random() < 0.08:
            angle += rng.uniform(-0.25, 0.25)  # a kick, a safety or a mistake
        speed = min(1.5, rng.lognormvariate(math.log(0.45), 0.45))
        self.vel[0] = speed * math.cos(angle), speed * math.sin(angle)

    @staticmethod
    def straight(cue, ball, pocket):
        a = math.atan2(ball[1] - cue[1], ball[0] - cue[0])
        b = math.atan2(pocket[1] - ball[1], pocket[0] - ball[0])
        return math.cos(a - b)

    def step(self, truth):
        self.t += STEP
        moving = [n for n, v in self.vel.items() if v != (0.0, 0.0)]
        for n in moving:
            (x, y), (u, v) = self.pos[n], self.vel[n]
            speed = math.hypot(u, v)
            slow = max(0.0, speed - SLOWING * STEP) / speed
            u, v = u * slow, v * slow
            x, y = x + u * STEP, y + v * STEP
            pocket = min(POCKETS, key=lambda p: math.dist(p, (x, y)))
            gap = math.dist(pocket, (x, y))
            if gap < 0.013:
                del self.pos[n], self.vel[n]
                self.down[n] = (pocket, self.t)
                truth["pots"].append(n)
                continue
            if gap > 0.02:  # beside a pocket there is no cushion
                hit = False
                if x < LO[0] + R and u < 0 or x > HI[0] - R and u > 0:
                    u, hit = -0.75 * u, True
                if y < LO[1] + R and v < 0 or y > HI[1] - R and v > 0:
                    v, hit = -0.75 * v, True
                if hit and truth["first"]:
                    truth["rails"].add(n)
            self.pos[n], self.vel[n] = (x, y), (u, v)
        for n in moving:
            if n not in self.pos:
                continue
            for m in self.pos:
                if m == n:
                    continue
                (x, y), (a, b) = self.pos[n], self.pos[m]
                dx, dy = a - x, b - y
                if abs(dx) > 2 * R or abs(dy) > 2 * R:
                    continue
                d = math.hypot(dx, dy)
                if not 0 < d < 2 * R:
                    continue
                dx, dy = dx / d, dy / d
                (u, v), (p, q) = self.vel[n], self.vel[m]
                along = (u - p) * dx + (v - q) * dy
                if along <= 0:
                    continue
                along *= 0.97
                self.vel[n], self.vel[m] = (u - along * dx, v - along * dy), (p + along * dx, q + along * dy)
                if not truth["first"] and 0 in (n, m):
                    truth["first"] = n or m
        return any(v != (0.0, 0.0) for v in self.vel.values())


class Eye:
    """What the detector reports: a box per ball, with the troubles of a real picture."""

    def __init__(self, rng):
        self.rng, self.arm, self.stay = rng, None, {}

    def look(self, table):
        rng, out = self.rng, [self.box("pocket", p, *MOUTH) for p in POCKETS]
        for n, p in table.pos.items():
            speed = math.hypot(*table.vel[n])
            missed = 0.45 if speed > 0.8 else 0.12 if speed > 0.4 else 0.004
            hidden = self.arm and self.arm[1] <= table.t < self.arm[2] and math.dist(p, self.arm[0]) < 0.045
            if rng.random() >= missed and not hidden:
                out.append(self.box(f"{n}_ball" if n else "cue_ball", p, 2 * R, 2 * R / A))
        for n, (p, t) in table.down.items():  # some balls stay visible in the pocket for a while
            if n not in self.stay:
                self.stay[n] = t + rng.choice([0, 0, 0, rng.uniform(0.2, 1), 60])
            if table.t < self.stay[n]:
                out.append(self.box(f"{n}_ball" if n else "cue_ball", p, 2 * R, 2 * R / A))
        return out

    def box(self, name, p, w, h):
        x, y = p[0] + self.rng.gauss(0, 1) / 1920, p[1] / A + self.rng.gauss(0, 1) / 1080
        return {"class": name, "conf": 0.9, "bbox": (x - w / 2, y - h / 2, x + w / 2, y + h / 2)}


def play(job):
    """One table and up to five shots. Returns (truth, call) pairs."""
    seed, fps, shots = job
    from arena_capture import StreamTracker, active_detections, rail_hits
    from scripts.first_contact import ball_size, first_contact

    rng = random.Random(seed)
    table, eye = Table(rng), Eye(rng)
    tracker = StreamTracker(conf=0.45)
    tracker.start_rack()
    tracker.rack["shots"] = 1  # play after the break
    rows, trace, calls, next_look = [], [], [], 0.0

    def look():
        nonlocal next_look, trace
        while table.t >= next_look:
            next_look += 1 / fps + rng.gauss(0, 0.004)
            left = set(range(1, 10)) - set(gone)
            dets = active_detections(tracker, eye.look(table), left)
            events = tracker.update(dets, table.t)
            for e in events:
                if e["type"] == "shot_start":
                    trace = []
                if e["type"] == "shot_end":
                    s = tracker.shots[-1]
                    s["first_moved"] = first_contact(s["before"], trace, ball_size(tracker.pockets))
                    calls.append(dict(pots=sorted(p["ball"] for p in s["potted"]), scratch=s["scratch"],
                                      first=s["first_moved"], rails=rail_hits(s, tracker.pockets, trace),
                                      ask=sorted(s["edge"] + s["lost"]), start=s["start"]))
                    tracker.rack["potted"] = []
            if tracker.shot:
                trace.append((table.t, tracker._telemetry()))

    def wait(seconds):
        end = table.t + seconds
        while table.t < end:
            table.t += 0.01
            look()

    gone = []
    wait(2)
    for _ in range(shots):
        if len(table.pos) < 3:
            break
        truth = dict(pots=[], first=None, rails=set(), start=table.t)
        table.aim()
        kind = "clear"
        if rng.random() < 0.25:  # an arm or a head covers part of the table
            who, begin = table.pos[rng.choice(list(table.pos))], table.t + rng.uniform(0, 4)
            eye.arm, kind = (who, begin, begin + rng.uniform(0.4, 2.5)), "covered"
        while table.step(truth):
            look()
        wait(4)
        eye.arm = None
        truth.update(kind=kind, pots=sorted(n for n in truth["pots"] if n), scratch=0 in truth["pots"])
        rows.append((truth, calls[:]))
        calls.clear()
        gone += truth["pots"]  # the operator has settled this shot
        table.down = {n: v for n, v in table.down.items() if n}
        if truth["scratch"]:
            table.place(0)
        eye.stay.pop(0, None)
        tracker.forget("cue_ball")
        wait(1.5)
        calls.clear()
    return seed, rows


def judge(truth, calls):
    """The outcome of each part: right, asked, wrong, or not seen."""
    if not calls:
        return dict(shot="not seen")
    if len(calls) > 1:
        return dict(shot="split")
    c, out = calls[0], dict(shot="right")
    asked = {int(n[0]) if n[0].isdigit() else 0 for n in c["ask"]}
    said, real = set(c["pots"]), set(truth["pots"])
    out["pots"] = "right" if said == real and not asked - {0} else "asked" if said <= real and real - said <= asked else "wrong"
    out["scratch"] = "right" if c["scratch"] == truth["scratch"] else "asked" if 0 in asked else "wrong"
    first = c["first"]
    out["first"] = "asked" if not first else "right" if first == truth["first"] else "wrong"
    if not real and truth["first"]:
        rails = c["rails"]
        out["rail"] = "asked" if rails is None else "right" if bool(rails) == bool(truth["rails"]) else "wrong"
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shots", type=int, nargs="?", default=600)
    p.add_argument("--fps", type=float, default=10)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--list", action="store_true", help="show every wrong call")
    a = p.parse_args()
    jobs = [(a.seed * 100000 + k, a.fps, 5) for k in range(math.ceil(a.shots / 5))]
    tally = {}
    with ProcessPoolExecutor(5) as pool:
        for seed, rows in pool.map(play, jobs, chunksize=4):
            for k, (truth, calls) in enumerate(rows):
                for part, result in judge(truth, calls).items():
                    for kind in ("all", truth["kind"]):
                        tally.setdefault((kind, part), Counter())[result] += 1
                    if a.list and result not in ("right", "asked"):
                        print(seed, k, truth["kind"], part, result, truth, calls)
    print(f"{'':9}{'':9}{'right':>8}{'asked':>8}{'wrong':>8}{'of':>7}")
    for (kind, part), c in sorted(tally.items(), key=lambda x: (x[0][0], x[0][1] != "shot", x[0][1])):
        n = c.total()
        bad = n - c["right"] - c["asked"]
        print(f"{kind:9}{part:9}{c['right'] / n:8.1%}{c['asked'] / n:8.1%}{bad / n:8.1%}{n:7}",
              dict((k, v) for k, v in c.items() if k in ("split", "not seen")) or "")


if __name__ == "__main__":
    main()
