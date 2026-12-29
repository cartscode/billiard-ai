"""The lag before the match: two balls are played up the table and back, and the one that stops nearer the head rail wins.

This only watches. It suggests a winner when the whole table was in view and both balls kept to the rules; the operator decides.
"""

import math

RULES = dict(side_rail=False, middle=False, pocket=False, foot_hits=1)  # what a valid lag may do
MARGIN = 0.012  # parts of the table length: closer than that, the picture cannot tell
TOGETHER_S = 12.0  # the two balls may start this far apart
STILL_S = 0.7
JUMP = 0.16  # parts of the table length a ball can move between two looks


def frame_of(table, aspect):
    """Turns a place in the picture into (along, across) the table, 0 to 1. None when the pockets do not form a table."""
    if len(table) != 6:
        return None
    xs, ys = sorted(p[0] for p in table), sorted(p[1] * aspect for p in table)
    left, right, top, low = sum(xs[:2]) / 2, sum(xs[-2:]) / 2, sum(ys[:2]) / 2, sum(ys[-2:]) / 2
    wide, high = right - left, low - top
    if min(wide, high) < 0.1 or not 1.5 < max(wide, high) / min(wide, high) < 2.6:
        return None
    if wide > high:
        return lambda x, y: ((x - left) / wide, (y * aspect - top) / high)
    return lambda x, y: ((y * aspect - top) / high, (x - left) / wide)


class Ball:
    def __init__(self, n, t, spot, where):
        self.n, self.path, self.start, self.at_rest, self.lies = n, [(t, *spot)], where, t, spot
        self.next, self.seen = None, t  # where it went first

    def add(self, t, spot, where):
        if math.dist(spot, self.lies) > 0.006:
            self.at_rest, self.lies = t, spot
        if not self.next and math.dist(spot, self.path[0][1:]) < 0.01:  # it has not left yet
            self.path, self.start = [(t, *spot)], where
        else:
            self.path.append((t, *spot))
            self.next = self.next or where

    def result(self, t, rules):
        """None while it runs, or when this was not a lag. Otherwise where it stopped and what was wrong with it."""
        if len(self.path) < 5:
            return None
        head = 0 if self.path[0][1] < 0.5 else 1
        along = [abs(p[1] - head) for p in self.path]  # 0 at the head rail, 1 at the foot rail
        far = max(range(len(along)), key=along.__getitem__)
        if along[0] > 0.36 or along[far] < 0.9 or along[-1] > 0.6 or t - self.at_rest < STILL_S:
            return None
        lane, wrong = self.path[0][2] < 0.5, []
        across = [p[2] for p in self.path]
        if not rules["side_rail"] and any(v < 0.045 or v > 0.955 for v in across):
            wrong.append("touched a side rail")
        if not rules["middle"] and any((v < 0.5) != lane and abs(v - 0.5) > 0.03 for v in across):
            wrong.append("crossed the middle")
        hits, away = 1, False
        for v in along[far:]:  # the foot rail once more, after it had come away from it
            away = away or v < 0.8
            if away and v > 0.93:
                hits, away = hits + 1, False
        if hits != rules["foot_hits"]:
            wrong.append(f"touched the foot rail {hits} times")
        return dict(ball=self.n, started=round(self.path[0][0], 2), ended=round(self.at_rest, 2), rest=round(along[-1], 3), lane=int(not lane), wrong=wrong,
                    start=[round(v, 4) for v in self.start], to=[round(v, 4) for v in self.next or self.start])


class LagWatch:
    """Follows every ball by place, because two cue balls carry the same name."""

    def __init__(self, rules=None):
        self.rules, self.balls, self.done = RULES | (rules or {}), [], []

    def update(self, now, aspect):
        """now: what arena_capture says about the table. Returns the lag once, when both balls lie still."""
        t, place = now["t"], frame_of(now.get("table") or [], aspect)
        if not place or not now["ready"]:
            return None
        free = [(n, (x, y), place(x, y)) for n, x, y in now["balls"]]
        kept = []
        for b in sorted(self.balls, key=lambda b: -len(b.path)):
            last = b.path[-1]
            near = min(free, key=lambda f: math.dist(f[2], last[1:]), default=None)
            if near and math.dist(near[2], last[1:]) < JUMP * (1 + 4 * min(1, t - last[0])):
                free.remove(near)
                b.add(t, near[2], near[1])
                b.seen = t
            if t - b.seen < 1.5:
                kept.append(b)
            elif len(b.path) > 4 and max(abs(p[1] - b.path[0][1]) for p in b.path) > 0.5 and not self.rules["pocket"]:
                self.done.append(dict(ball=b.n, started=round(b.path[0][0], 2), ended=round(last[0], 2), rest=None, lane=int(b.path[0][2] >= 0.5),
                                      wrong=["was not seen to the end"], start=[round(v, 4) for v in b.start], to=[round(v, 4) for v in b.next or b.start]))
        self.balls = kept + [Ball(n, t, spot, where) for n, where, spot in free]
        for b in list(self.balls):
            if r := b.result(t, self.rules):
                self.done.append(r)
                self.balls.remove(b)
        self.done = [r for r in self.done if t - r["ended"] < 2 * TOGETHER_S]
        for a in self.done:
            for b in self.done:
                if a["lane"] < b["lane"] and abs(a["started"] - b["started"]) <= TOGETHER_S:
                    self.done = []
                    return dict(runs=[a, b], **closer(a, b))
        return None


def closer(a, b):
    """Which of the two runs won, or why that cannot be said."""
    good = [not r["wrong"] for r in (a, b)]
    if not any(good):
        return dict(best=None, why="Neither ball kept to the rules")
    if not all(good):
        return dict(best=good.index(True), why="The other ball " + (b if good[0] else a)["wrong"][0])
    if abs(a["rest"] - b["rest"]) < MARGIN:
        return dict(best=None, why="Both balls stopped too close to call")
    return dict(best=int(b["rest"] < a["rest"]), why="It stopped nearer the head rail")
