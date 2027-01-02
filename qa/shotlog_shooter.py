"""How often is the right shooter named from one camera above the table? Drawn geometry, not real people.

    python qa/shotlog_shooter.py [shots] [seed]

Random strokes with what goes wrong in a hall: missed detections, unclear shirts, people cut off by the edge of
the picture, a bystander on the line, a player who steps in late, and shooters who cannot be seen at all.
"Observable" means the shooter was in the picture for at least half a second of the last second before the stroke.
"""

import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shotlog.shooter import Shooter  # noqa: E402

FRAME, TUNING, A = np.zeros((360, 640, 3), np.uint8), dict(jersey=0.65, stance=0.5), 9 / 16
KINDS = ("plain", "dropouts", "edge", "bystander behind", "opponent near", "late", "hidden", "hidden, opponent near", "aimed and left")


class Votes:
    count = 2

    def __init__(self):
        self.now = {}

    def votes(self, frame, box, keep=None):
        return self.now[tuple(box)]


def case(rng, kind):
    """One stroke: positions of both players over three seconds. Returns the call, the truth and whether it could be seen."""
    cue = rng.uniform(0.22, 0.78), rng.uniform(0.27, 0.73)
    way = rng.uniform(0, 2 * math.pi)
    to = cue[0] + 0.05 * math.cos(way), cue[1] + 0.05 * math.sin(way) / A
    shooter = rng.randrange(2)

    def spot(angle, far, size=0.11):
        x, y = cue[0] - far * math.cos(angle), cue[1] - far * math.sin(angle) / A
        return [x - size / 2, y - size / 2 / A, x + size / 2, y + size / 2 / A]

    mine = spot(way + rng.gauss(0, 0.12), rng.uniform(0.09, 0.2))
    away = spot(rng.uniform(0, 6.3), rng.uniform(0.45, 0.6))
    if kind == "bystander behind":
        away = spot(way + rng.gauss(0, 0.1), rng.uniform(0.33, 0.44))
    if "opponent near" in kind:
        away = spot(way + rng.choice((-1, 1)) * rng.uniform(0.7, 2.6), rng.uniform(0.1, 0.25))
    if kind == "edge":  # only a strip of the player is left in the picture
        side = rng.randrange(4)
        cue = [(0.21, 0.5), (0.79, 0.5), (0.5, 0.25), (0.5, 0.75)][side]
        way = [0, math.pi, math.pi / 2, -math.pi / 2][side] + rng.gauss(0, 0.1)
        to = cue[0] + 0.05 * math.cos(way), cue[1] + 0.05 * math.sin(way) / A
        mine, away = spot(way, rng.uniform(0.13, 0.2), 0.14), spot(way + math.pi, 0.5)
    votes, seen, late = Votes(), 0, rng.uniform(0.6, 0.9)
    rate, drop, unclear = rng.choice((5, 7.5, 12.5)), rng.choice((0.4, 0.6)) if kind == "dropouts" else 0.1, 0.12
    moments, t = [], 0.0
    while t < 3.0:
        moments.append(t)
        t += (1 + rng.gauss(0, 0.1)) / rate

    def find(frame, t, **k):
        nonlocal seen
        out = []
        for who, box in ((shooter, mine), (1 - shooter, away)):
            if who == shooter and ("hidden" in kind or kind == "late" and t < 3 - late):
                continue
            if kind == "aimed and left" and t < 1.6:  # first the other player tries the shot, then walks off
                box = away if who == shooter else mine
            box = [v + rng.gauss(0, 0.004) for v in box]
            box = [min(1, max(0, v)) for v in box]
            px = tuple(round(v * (640 if i % 2 == 0 else 360)) for i, v in enumerate(box))
            if rng.random() < drop or px[2] - px[0] < 12 or px[3] - px[1] < 22:
                continue
            seen += (who == shooter and t > 2.0) / rate
            row = [0.05, 0.05, 0.05]
            row[0 if rng.random() < unclear else 1 + (who if rng.random() > 0.03 else 1 - who)] = 0.9
            votes.now[px] = row
            out.append(dict(box=list(px), aim=0.0))
        return out

    s = Shooter(votes, find)
    s.names = ("Ana", "Ben")
    s.layout = "overhead"
    FRAME[:] = 90
    for t in moments:
        s(FRAME, None, None, t, "cpu", None, TUNING)
    try:
        call = s.decide(3.0, dict(cue=cue, to=to))
    except TypeError:  # the version before the stroke was used
        call = s.decide(3.0)
    return call, shooter, seen >= 0.5


def run(shots=900, seed=11):
    rng, table = random.Random(seed), {k: Counter() for k in KINDS}
    for n in range(shots):
        kind = KINDS[n % len(KINDS)]
        call, truth, seen = case(rng, kind)
        result = "open" if call["shirt"] is None else "right" if call["shirt"] == truth else "wrong"
        table[kind][("seen " if seen else "unseen ") + result] += 1
        if result == "open":
            table[kind]["because " + str(call.get("code", call["why"]))] += 1
            if guess := call.get("guess"):  # a prediction is counted apart: it never becomes a name by itself
                table[kind]["predicted " + ("right" if guess["shirt"] == truth else "wrong")] += 1
    total = sum(table.values(), Counter())
    return dict(cases={k: dict(v) for k, v in table.items()}, total=dict(total))


if __name__ == "__main__":
    out = run(*map(int, sys.argv[1:3]))
    for k, v in out["cases"].items():
        print(f"{k:24}", json.dumps(v))
    t = out["total"]
    named, seen = [t.get(f"{a} {b}", 0) for a in ("seen", "unseen") for b in ("right", "wrong")], sum(t.get(f"seen {b}", 0) for b in ("right", "wrong", "open"))
    print(f"Observable shots named right: {t.get('seen right', 0)} of {seen}")
    print(f"Predictions for shots without a name: {t.get('predicted right', 0)} right, {t.get('predicted wrong', 0)} wrong, {t.get('seen open', 0) + t.get('unseen open', 0) - t.get('predicted right', 0) - t.get('predicted wrong', 0)} without any")
    print(f"Wrong among all named: {named[1] + named[3]} of {sum(named)}")
