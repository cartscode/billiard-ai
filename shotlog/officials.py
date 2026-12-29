"""Who is probably the referee? Clothes, gloves and what the person does are added up over time.

This is a proposal for the operator, never a decision. Clothes alone are not enough: players wear black too, and a
player can have a white glove or help to rack the balls.
"""

import math

import cv2
import numpy as np

ENOUGH_S = 2.5  # seconds of handling balls or the rack
LOOKS = 8


def dark(look):
    """The part of a shirt that is black. look: see shirts.look, whose last three numbers are black, grey and white."""
    return float(look[24] ** 2)


def gloves(frame, box):
    """How many small white patches there are at the edges of a person, where the hands are."""
    l, t, r, b = (max(0, int(v)) for v in box)
    part = frame[t:b, l:r]
    if min(part.shape[:2]) < 24:
        return 0
    small = cv2.resize(part, (64, 64), interpolation=cv2.INTER_AREA)
    _, sat, val = cv2.split(cv2.cvtColor(small, cv2.COLOR_BGR2HSV))
    white = np.uint8((sat < 50) & (val > 185))
    white[18:46, 18:46] = 0  # a shirt, not a hand
    n, _, stats, _ = cv2.connectedComponentsWithStats(white)
    return min(2, sum(10 <= s[cv2.CC_STAT_AREA] <= 160 for s in stats[1:n]))


class Officials:
    def __init__(self):
        self.seen, self.balls, self.last = {}, {}, None

    def person(self, track, look, hands):
        s = self.seen.setdefault(track, dict(looks=0, dark=0.0, gloves=0, handled=0.0, shots=0))
        s["looks"] += 1
        s["dark"] += dark(look) if look is not None else 0
        s["gloves"] += hands > 0

    def keep(self, tracks):
        self.seen = {k: v for k, v in self.seen.items() if k in tracks}

    def table(self, now, people):
        """Balls that move without a stroke are carried by the person who stands over them. people: [(track, box in parts)].

        now["racking"]: a rack has ended and the next one has not begun, so nothing that moves is a stroke.
        """
        t, balls = now["t"], {n: (x, y) for n, x, y in now["balls"] if n}
        dt = min(0.5, t - self.last) if self.last is not None and t > self.last else 0
        moved = [p for n, p in balls.items() if n in self.balls and 0.004 < math.dist(p, self.balls[n]) < 0.3]
        self.balls, self.last = balls, t
        if now["moving"] and not now.get("racking") or not dt or not moved:
            return
        for k, (l, u, r, b) in people:
            wide, high = (r - l) * 0.3, (b - u) * 0.3
            if any(l - wide <= x <= r + wide and u - high <= y <= b + high for x, y in moved):
                self.seen.setdefault(k, dict(looks=0, dark=0.0, gloves=0, handled=0.0, shots=0))["handled"] += max(dt, 0.1)

    def played(self, track):
        """This person took a shot, so it is a player."""
        if track in self.seen:
            self.seen[track]["shots"] += 1

    def of(self, track):
        """(likely, reasons)"""
        s = self.seen.get(track)
        if not s or s["looks"] < LOOKS:
            return False, []
        why = []
        if s["dark"] / s["looks"] > 0.55:
            why.append("dark clothes")
        if s["gloves"] / s["looks"] > 0.4:
            why.append("white gloves")
        acts = s["handled"] >= ENOUGH_S
        if acts:
            why.append("handled the balls or the rack")
        return acts and len(why) >= 2 and not s["shots"], why
