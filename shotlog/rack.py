"""What the table camera says about a rack: the nine balls stand in a diamond, or the table is empty.

This only reports what is seen. The log decides what it means, and the operator who won.
"""

import math

STILL = 3.0  # seconds the same picture must last
GAP = 1.0  # a longer pause between two looks starts the clock again
FIT = 0.42  # how far a ball may be from its place, in ball distances
ROW = math.sqrt(3) / 2
DIAMOND = [(k * ROW, y) for k, ys in ((-2, (0,)), (-1, (-0.5, 0.5)), (0, (-1, 0, 1)), (1, (-0.5, 0.5)), (2, (0,))) for y in ys]


def fits(points, places):
    """Do the points lie on these places, whatever the size of the picture?"""
    n = len(points)
    mid = lambda ps: (sum(p[0] for p in ps) / n, sum(p[1] for p in ps) / n)
    (px, py), (qx, qy) = mid(points), mid(places)
    spread = lambda ps, x, y: math.sqrt(sum((p[0] - x) ** 2 + (p[1] - y) ** 2 for p in ps) / n)
    size = spread(points, px, py) / spread(places, qx, qy)
    if not 0.008 < size < 0.06:  # the distance between two touching balls, in picture widths
        return False
    free = [((x - qx) * size + px, (y - qy) * size + py) for x, y in places]
    for p in sorted(points, key=lambda p: math.dist(p, (px, py))):
        near = min(free, key=lambda f: math.dist(f, p))
        if math.dist(near, p) > FIT * size:
            return False
        free.remove(near)
    return True


def formation(balls, aspect):
    """balls: [(number, x, y)] as parts of the picture. The numbers are not needed: in a tight rack they are often misread."""
    points = [(x, y * aspect) for _, x, y in balls]
    if len(points) not in (8, 9):
        return False
    for places in (DIAMOND, [(y, x) for x, y in DIAMOND]):
        if len(points) == 9 and fits(points, places):
            return True
        if len(points) == 8 and any(fits(points, places[:k] + places[k + 1 :]) for k in range(9)):
            return True
    return False


class TableWatch:
    """Turns single pictures into events. Each event comes once, until the table looks different again."""

    def __init__(self):
        self.last, self.since, self.what, self.told, self.where = None, None, None, None, None

    def update(self, now, aspect):
        t, balls = now["t"], [b for b in now["balls"] if b[0]]  # without the cue ball
        what = None
        if now["ready"] and not now["moving"] and now["pockets"] >= 4:  # pockets in view: nothing covers the lens
            what = "empty" if not balls else "formed" if formation(balls, aspect) else None
        where = [sum(b[k] for b in balls) / len(balls) for k in (1, 2)] if what == "formed" else None
        moved = where and self.where and math.dist(where, self.where) > 0.01
        if what != self.what or moved or self.last is None or not 0 <= t - self.last <= GAP:
            self.since = t
            if what != self.what:
                self.told = None
            self.where = where
        self.last, self.what = t, what
        if what and self.told != what and t - self.since >= STILL:
            self.told = what
            return [what]
        return []
