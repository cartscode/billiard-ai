"""Notice when the picture cannot tell the 1 from the 9.

The stripe check in yellow.py learned from one match at one light level. Below about 75% of that
light, or in warm light, it names most 9-balls "1" and is about 99% sure of it. Its own certainty
is therefore no warning. The light on the cloth around the ball is.
"""

from collections import Counter, deque

import numpy as np

# Cloth on the training stills: brightest channel 111-128 near a ball, red/blue 0.84 mid-table.
DIM, BRIGHT = 88, 180
COLOUR = 0.6, 1.0  # red/blue
CERTAIN = 0.8  # 0 is a coin toss. On the training match the check never fell below 0.98.
LOOKS, BAD = 10, 3  # looks remembered, and how many of them must be doubtful


def light(frame, x, y):
    """None if the light at this ball is like the training pictures, else what is wrong with it."""
    h, w = frame.shape[:2]
    r, x, y = w // 32, int(x), int(y)
    near = frame[max(0, y - r) : y + r, max(0, x - r) : x + r].reshape(-1, 3)
    level = np.percentile(near, 75, axis=0).max()  # mostly cloth, also beside a dark pocket
    if level < DIM:
        return "dim"
    if level > BRIGHT:
        return "bright"
    middle = frame[h // 3 : h * 2 // 3 : 8, w // 4 : w * 3 // 4 : 8].reshape(-1, 3)
    blue, _, red = np.median(middle, axis=0)
    return None if COLOUR[0] <= red / max(blue, 1) <= COLOUR[1] else "colour"

ALIKE = 0.75  # a box much less certain than the other yellow one is more likely a false box than a second ball


def name_yellows(rows, nine, frame):
    """Say which yellow balls are doubtful, as {label: reason}. Labels are 0 (1-ball) and 8 (9-ball).

    rows are detector boxes [x1, y1, x2, y2, confidence, label], possibly several per ball, and
    nine is the stripe check's probability of a 9 for each. When both balls got one number, a
    doubtful one takes the other number, so that neither ball disappears.
    """
    balls = []
    for i in sorted(range(len(rows)), key=lambda i: -rows[i][4]):
        a, b, c, d = rows[i][:4]
        x, y = (a + c) / 2, (b + d) / 2
        same = next((p for p in balls if (p["x"] - x) ** 2 + (p["y"] - y) ** 2 < (c - a) ** 2), None)
        if same:
            same["rows"].append(i)
        else:
            balls.append(dict(x=x, y=y, rows=[i]))
    balls = balls[:2]  # there is one 1 and one 9; anything else is a false box
    for ball in balls:
        p = ball["nine"] = float(np.mean([nine[i] for i in ball["rows"]]))
        ball["why"] = light(frame, ball["x"], ball["y"]) or (
            "unclear" if abs(p - 0.5) * 2 < CERTAIN else None
        )
        ball["label"] = 8 if p > 0.5 else 0
    alike = len(balls) == 2 and rows[balls[1]["rows"][0]][4] >= ALIKE * rows[balls[0]["rows"][0]][4]
    if alike and balls[0]["label"] == balls[1]["label"] and not any(ball["why"] for ball in balls):
        for ball in balls:  # both sure, and one of them wrong
            ball["why"] = "unclear"
    doubtful = [ball for ball in balls if ball["why"]]
    if doubtful and len(balls) == 2 and balls[0]["label"] == balls[1]["label"]:
        if len(doubtful) == 1:
            doubtful[0]["label"] = 8 - doubtful[0]["label"]
        else:
            low, high = sorted(balls, key=lambda ball: ball["nine"])
            low["label"], high["label"] = 0, 8
    if doubtful:
        for ball in balls:
            for i in ball["rows"]:
                rows[i][5] = ball["label"]
    return {ball["label"]: ball["why"] for ball in doubtful}


def resolve_by_ledger(dets, remaining, in_pocket):
    """With one of the two off the table, a doubtful yellow ball on the cloth is the other one."""
    if remaining is None or (1 in remaining) == (9 in remaining):
        return dets
    gone, here = ("1_ball", "9_ball") if 9 in remaining else ("9_ball", "1_ball")
    yellow = [d for d in dets if d["class"] in (gone, here) and not in_pocket(d)]
    if len(yellow) != 1 or yellow[0]["class"] != gone or not yellow[0].get("unsure"):
        return dets
    swap = {gone: here, here: gone}
    return [dict(d, **{"class": swap.get(d["class"], d["class"])}) for d in dets]


class Doubt:
    """Turn single looks into one answer per shot. One blurred look is not a doubt."""

    def __init__(self):
        self.looks, self.reason = deque(maxlen=LOOKS), None

    def update(self, why, seen, moving):
        """why: what was wrong in this look. seen: a yellow ball was visible. moving: a shot runs."""
        if seen:
            self.looks.append(why)
        bad = Counter(w for w in self.looks if w)
        now = bad.most_common(1)[0][0] if bad.total() >= BAD else None
        self.reason = (self.reason or now) if moving else now
        return self.reason
