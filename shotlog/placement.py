"""Validate shot candidates in normalized table-camera coordinates."""
import math
from shotlog.rack import formation


def signature(event):
    rest = event.get("rest") or {}
    paths = event.get("paths") or {}
    cue = rest.get("cue_ball")
    path = paths.get("cue_ball") or []
    if not cue or not path:
        return None
    steps = [math.dist(a[1:], b[1:]) for a, b in zip(path, path[1:])]
    travel = math.dist(cue, path[0][1:]) + sum(steps)
    span = max(0.1, path[-1][0] - path[0][0])
    return travel, max(steps, default=0) / span, len(path)


def placement(event, breaking, in_hand, aspect, examples):
    """Return a reason to skip a candidate, or None to accept it."""
    if event.get("referee_racking") and not any(event.get(k) for k in
            ("pots", "scratch", "posture", "aim", "cue_stroke", "rails")):
        after = [(1, *xy) for name, xy in (event.get("after") or {}).items() if name != "cue_ball"]
        if formation(after, aspect):
            return "Referee arranging balls"
    if any(event.get(k) for k in ("pots", "scratch", "first")):
        return None
    rest, paths = event.get("rest") or {}, event.get("paths") or {}
    balls = [(1, *xy) for name, xy in rest.items() if name != "cue_ball"]
    rack = formation(balls, aspect)
    if event.get("referee_racking") and (breaking or rack) and not event.get("posture") and not event.get("aim"):
        motion = signature(event)
        if motion and motion[0] < 0.18 and len(paths) <= 3:
            return "Referee arranging balls"
    for name, points in paths.items():
        if name == "cue_ball" or not points:
            continue
        if not rack or name not in rest:
            return None
        # Touching balls often swap labels for a frame. A real break disperses them.
        if math.dist(points[-1][1:], rest[name]) > 0.012 or any(
                math.dist(p[1:], rest[name]) > 0.04 for p in points):
            return None
    if event.get("referee_hand") and not any(event.get(k) for k in ("aim", "posture", "cue_stroke", "rails")):
        return "Referee placing the cue ball"
    sig = signature(event)
    if not sig:
        if event.get("pickup") or event.get("hand") or in_hand:
            event["review"] = "Cue ball obscured. No clear path."
        return None
    travel, speed, count = sig
    aimed = (event.get("aim") or 0) >= 0.3 or event.get("posture")
    path = paths["cue_ball"]
    steps = [math.dist(a[1:], b[1:]) / max(.01, b[0]-a[0]) for a,b in zip(path, path[1:])]
    launch = len(steps) >= 2 and max(steps[:2]) > .35 and max(steps[:2]) >= steps[-1]
    pickup, hand = event.get("pickup"), event.get("hand")
    if in_hand and pickup and not event.get("cue_stroke") and not aimed:
        return "Cue ball lifted and replaced"
    strike = event.get("cue_stroke") or (aimed and count >= 2 and not (pickup or hand))
    # A sustained fast roll can outlast the shooter's appearance in the frame.
    long_roll = count >= 10 and travel > .8 and not rack
    if strike or (launch and travel > .23 and not (pickup or hand) and (not in_hand or long_roll)):
        event["no_contact"] = True
        return None
    if (rack or breaking and len(balls) >= 7) and not event.get("rails") and travel < .4:
        return "Cue ball placement before the break"
    if pickup and hand and not aimed and not event.get("rails") and not launch:
        return "Cue ball lifted and replaced"
    if in_hand and not aimed and not event.get("rails") and (count <= 2 or travel < 0.16):
        return "Ball in hand"
    if not aimed and not launch and not event.get("rails") and travel < .3 and any(
            abs(travel - length) < 0.025 and abs(speed - rate) < 0.06 and abs(count - n) <= 1
            for length, rate, n in examples):
        return "Similar to a confirmed false shot"
    event["review"] = ("Possible pickup or hand near the cue ball" if pickup or hand else
                       "Only the cue ball moved. No clear stroke was detected.")
    event["no_contact"] = True
    return None


class CueWatch:
    """Local visual cues around the last visible ball. No full-frame pose inference."""
    def __init__(self):
        self.last = self.tip = None
        self.hand_at = self.strike_at = -math.inf

    def observe(self, frame, dets, t):
        import cv2
        import numpy as np

        cue = next((d["bbox"] for d in dets if d["class"] == "cue_ball"), None)
        h, w = frame.shape[:2]
        if cue is not None:
            l, u, r, b = cue
            x, y = round(w * (l + r) / 2), round(h * (u + b) / 2)
            radius = max(3, min(round(w * (r - l) / 2), round(w * .018)))
            self.last = t, x, y, radius
        if not self.last or not 0 <= t - self.last[0] <= .65:
            return
        _, x, y, radius = self.last
        pad = radius * 10
        l, u = max(0, x-pad), max(0, y-pad)
        patch = frame[u:y+pad, l:x+pad]
        if min(patch.shape[:2]) < 12:
            return
        patch = cv2.resize(patch, None, fx=6/radius, fy=6/radius)
        center = np.array([(x-l)*6/radius, (y-u)*6/radius])
        yy, xx = np.indices(patch.shape[:2])
        dist = np.hypot(xx-center[0], yy-center[1])
        _, cr, cb = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2YCrCb))
        skin = (cr > 135) & (cr < 181) & (cb > 72) & (cb < 130)
        light = (patch.min(2) > 165) & (np.ptp(patch, axis=2) < 42)
        mask = ((skin | light) & (dist > 7) & (dist < 25)).astype("uint8")
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        if any(area > 140 and (dist[labels == k] < 11).any()
               for k, area in enumerate(stats[1:, 4], 1)):
            self.hand_at = t
        if cue is None:
            return
        edges = cv2.Canny(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), 45, 120)
        lines = cv2.HoughLinesP(edges, 1, math.pi/90, 16, minLineLength=27, maxLineGap=4)
        if lines is None:
            return
        for segment in lines[:12]:
            a, b = segment.reshape(2, 2) - center
            if np.linalg.norm(a) > np.linalg.norm(b):
                a, b = b, a
            length = np.linalg.norm(b - a)
            gap = np.linalg.norm(a)
            if gap > 26 or abs(a[0]*b[1] - a[1]*b[0]) > 4*length:
                continue
            direction = (b-a)/length
            if self.tip:
                when, prior, axis, pos = self.tip
                if (0 < t-when <= .35 and prior-gap >= 3 and gap <= 12 and
                        np.dot(axis, direction) > .98 and math.dist(pos, (x,y)) <= radius):
                    self.strike_at = t
            self.tip = t, gap, direction, (x,y)
            break
