"""Which ball did the cue ball hit first?

At ten looks a second several balls have often moved by the first look after the hit. A ball leaves
in the direction it was pushed, so its first steps show where the cue ball stood when it hit. The
first ball is the one whose hitting point the cue ball could reach in a straight line.
None means the picture does not settle it, and the operator is asked.
"""

import math

A = 9 / 16  # picture height / width
MOVED = 0.004  # picture widths, about 8 pixels at 1920: more than box jitter
NUDGED = 0.0025  # a ball in the cue ball's way that moved this much was touched
LATE = 0.16  # seconds: a ball first seen moving later than this was not the first
FAR = 0.2  # a ball already this far away may have bounced, so its direction proves nothing


def first_contact(before, trace, size):
    """before: {name: (x, y)} at rest, 0 to 1. trace: [(t, same)]. size: ball diameter in widths."""
    rest = {n: (x, y * A) for n, (x, y) in before.items()}
    cue = rest.pop("cue_ball", None)
    if cue is None:
        return None
    seen = {}
    for i, (t, now) in enumerate(trace):
        for name in rest.keys() & now.keys() - seen.keys():
            to = now[name][0], now[name][1] * A
            after = next(((x[name][0], x[name][1] * A) for _, x in trace[i + 1:] if name in x), None)
            if after and math.dist(rest[name], after) <= MOVED:
                continue  # back in its place at the next look: a false box
            if math.dist(rest[name], to) > MOVED:
                seen[name] = t, to
    looks = [name for _, now in trace for name in now if name not in rest and name != "cue_ball"]
    if not seen or any(looks.count(name) > 1 for name in looks):
        return None  # nothing moved, or a ball that was hidden before the shot may have been hit first
    start = min(t for t, _ in seen.values())
    last = trace[-1][1]
    if any(n not in last and n not in seen and max((t for t, now in trace if n in now), default=0) <= start
           for n in rest):
        return None  # it was gone before anything moved: perhaps hit first and already down
    movers = {n: to for n, (t, to) in seen.items() if t - start < LATE}
    good, touched = {}, set()
    for name, to in movers.items():
        ball, far = rest[name], math.dist(rest[name], to)
        way = (to[0] - ball[0]) / far, (to[1] - ball[1]) / far
        point = ball[0] - way[0] * size, ball[1] - way[1] * size
        run = math.dist(cue, point)
        if far > FAR or run and ((point[0] - cue[0]) * way[0] + (point[1] - cue[1]) * way[1]) / run < 0.03:
            continue  # it bounced, or the cue ball came from behind it
        block = [n for n in rest if n != name and gap(cue, point, rest[n]) < size * 1.04]
        if block:
            touched.update(block)
        else:
            good[name] = way
    if not good:
        nudged = {n for n in touched if nudge(n, rest, trace, start) and gap(cue, rest[n], rest[n]) == 0}
        if len(nudged) == 1 and not nudged & movers.keys():
            return number(nudged.pop())
        if len(movers) == 1 and not touched:
            return number(next(iter(movers)))
        return None
    if len(good) > 1:  # a ball driven into by another one did not need the cue ball
        good = {n: w for n, w in good.items()
                if not any(m != n and drives(rest[m], good[m], rest[n], size) for m in good)}
    return number(next(iter(good))) if len(good) == 1 else None


def ball_size(pockets):
    """A ball is 2.25% of the distance between the end pockets, on every nine-foot table."""
    xs = [x for x, _ in pockets]
    return 0.0225 * (max(xs) - min(xs)) if len(pockets) == 6 else 0.0144


def number(name):
    return int(name.split("_")[0])


def nudge(name, rest, trace, start):
    """The ball ended its first half second somewhere else, however little."""
    spots = [(now[name][0], now[name][1] * A) for t, now in trace if name in now and start <= t < start + 0.5]
    if not spots:
        return False
    middle = [sum(p[k] for p in spots) / len(spots) for k in (0, 1)]
    return math.dist(rest[name], middle) > NUDGED


def drives(ball, way, other, size):
    """Would this ball, leaving that way, run into the other one?"""
    ahead = (other[0] - ball[0]) * way[0] + (other[1] - ball[1]) * way[1]
    aside = abs((other[0] - ball[0]) * way[1] - (other[1] - ball[1]) * way[0])
    return ahead > 0 and aside < size


def gap(a, b, p):
    """Distance from p to the line piece a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    long = dx * dx + dy * dy
    k = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / long)) if long else 0
    return math.dist(p, (a[0] + k * dx, a[1] + k * dy))
