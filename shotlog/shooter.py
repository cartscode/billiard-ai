"""Decide who took a shot, from the pictures just before the cue ball moved.

Two kinds of evidence count. Posture: the trained model saw this person aiming (it knows the side camera).
Stroke: seen from above, this person was behind the cue ball on the line of the stroke. When the pictures do
not show one clear player, the answer is nobody, with the reason. Turn order is never used here.
"""

import math
import threading
from collections import Counter, deque

import numpy as np

from scripts.player_tracks import overlap
from shotlog.shirts import look, usable

WINDOW, HALF = 3.0, 0.5  # seconds before the shot that count, and how fast older evidence fades
AFTER = 0.3  # pictures this soon after the start still show the stroke
SHARE = 0.75  # the shooter needs this part of all evidence
FOLLOW = 0.15  # seconds between two samples of a person being taught
KEEP = 1.5  # a person hidden for this long is still the same person
CUE = 0.45  # picture widths behind the cue ball where a player can stand: about a cue and an arm
WHY = {
    "not_run": "Player recognition did not run on this source",
    "no_pictures": "No picture was checked just before the shot",
    "nobody": "Nobody was visible before the shot",
    "nobody_at_cue": "Nobody was seen behind the cue ball",
    "nobody_aiming": "Nobody was seen aiming",
    "shirt": "The shirt of the player at the table was unclear",
    "conflict": "Two players could have taken this shot",
    "once": "The player was seen only once",
}


def find_people(frame, t, stance, device, general, tuning):
    """Everybody the two networks see. A box that is not used keeps its reason in "reject"."""
    found = []
    size = tuning.get("people_size", 640)
    for l, u, x, y, conf, kind in stance.predict(frame, device=device, verbose=False, imgsz=640)[0].boxes.data.tolist():
        p = dict(box=list(map(round, (l, u, x, y))), aim=conf if int(kind) == 1 else 0.0, conf=conf, by="posture")
        if int(kind) == 2:
            p["reject"] = "staff"
        elif x - l < 10 or y - u < 20:
            p["reject"] = "too small"
        found.append(p)
    known = [p for p in found if "reject" not in p]
    seen = general.predict(frame, classes=[0], device=device, conf=0.15, verbose=False, imgsz=size)[0].boxes if general else None
    for box, conf in zip(seen.xyxy.tolist(), seen.conf.tolist()) if general else ():
        p = dict(box=list(map(round, box)), aim=0.0, conf=conf, by="person")
        if box[2] - box[0] < 12 or box[3] - box[1] < 22:
            p["reject"] = "too small"
        elif any(overlap(p["box"], q["box"])[1] >= 0.55 for q in known):
            p["reject"] = "same person"
        elif conf < 0.4:
            p["reject"] = "too uncertain"
        found.append(p)
    return found


class Tracks:
    """Keeps a person's number and shirt votes from picture to picture, at any picture rate."""

    def __init__(self):
        self.people, self.next = {}, 0

    def update(self, found, t):
        self.people = {k: p for k, p in self.people.items() if 0 <= t - p["t"] <= KEEP}
        pairs = []
        for i, d in enumerate(found):
            l, u, r, b = d["box"]
            for k, p in self.people.items():
                iou, _ = overlap(d["box"], p["box"])
                size = max(r - l, b - u, 1)
                away = math.dist(((l + r) / 2, (u + b) / 2), ((p["box"][0] + p["box"][2]) / 2, (p["box"][1] + p["box"][3]) / 2)) / size
                near = max(iou, 0.5 - away / (1 + 2 * (t - p["t"])))
                other = lambda v: max(v) >= 0.65 and max(v[1:], default=0) == max(v) and v.index(max(v))
                if near > 0.15 and not (other(d["votes"]) and other(p["votes"]) and other(d["votes"]) != other(p["votes"])):  # not in another shirt
                    same = sum(a * b for a, b in zip(d["votes"], p["votes"]))
                    pairs.append((near + 0.3 * same, i, k))
        taken = {}
        for _, i, k in sorted(pairs, reverse=True):
            if i not in taken and k not in taken.values():
                taken[i] = k
        out = []
        for i, d in enumerate(found):
            k = taken.get(i)
            old = self.people.get(k)
            if old is None:
                k, self.next = self.next, self.next + 1
                now = dict(d, track=k, samples=1)
            else:
                part = 1 - 0.5 ** (max(t - old["t"], 0.05) / 0.3)  # half of an old vote is gone after 0.3 seconds
                mix = lambda a, b: a + part * (b - a)
                now = dict(d, track=k, samples=old["samples"] + 1, votes=[mix(a, b) for a, b in zip(old["votes"], d["votes"])],
                           aim=mix(old["aim"], d["aim"]))
            self.people[k] = dict(now, t=t)
            out.append(now)
        return out


def behind(box, stroke, aspect):
    """How well a person's box fits the stroke, 0 to 1, and the distance behind the cue ball in picture widths."""
    cue, to = ((p[0], p[1] * aspect) for p in (stroke["cue"], stroke["to"]))
    far = math.dist(cue, to)
    if far < 0.004:
        return 0.0, None
    back = (cue[0] - to[0]) / far, (cue[1] - to[1]) / far
    low, high = (box[0] - 0.015, box[1] * aspect - 0.015), (box[2] + 0.015, box[3] * aspect + 0.015)
    enter, leave = 0.0, CUE
    for k in (0, 1):
        if abs(back[k]) < 1e-9:
            if not low[k] <= cue[k] <= high[k]:
                enter = math.inf
            continue
        a, b = sorted(((low[k] - cue[k]) / back[k], (high[k] - cue[k]) / back[k]))
        enter, leave = max(enter, a), min(leave, b)
    if enter <= leave:
        return 1 - 0.5 * enter / CUE, enter
    middle = (low[0] + high[0]) / 2 - cue[0], (low[1] + high[1]) / 2 - cue[1]
    gap = math.hypot(*middle)
    angle = (middle[0] * back[0] + middle[1] * back[1]) / max(gap, 1e-9)
    return (0.3 * angle if angle > 0.7 and gap < CUE else 0.0), None


class Shooter:
    def __init__(self, shirts, finder=find_people, names=(), layout="two"):
        self.shirts, self.finder, self.names, self.layout = shirts, finder, names, layout
        self.reader = shirts
        self.lock = threading.Lock()
        self.learned = lambda done: None  # told after every sample
        self.clear()

    def clear(self):
        """A new source: nothing seen before it counts."""
        self.people, self.rejected, self.frame, self.following = [], [], None, {}
        self.tracks, self.stages, self.rejects, self.crops = Tracks(), Counter(), Counter(), Counter()
        self.seen = deque(maxlen=400)  # (time, seconds since the look before, people)
        self.held, self.floor, self.aspect = None, -math.inf, 9 / 16

    def __call__(self, frame, stance, tracks, t, device, general, tuning):
        """Takes the place of arena_capture.classify."""
        if self.layout == "overhead":  # people are cut off at the edges and small, so look at a larger picture
            tuning = dict(tuning, people_size=960)
        found = self.finder(frame, t, stance=stance, device=device, general=general, tuning=tuning)
        h, w = frame.shape[:2]
        found = [dict(p) for p in found]
        good, self.rejected = [p for p in found if not p.get("reject")], [p for p in found if p.get("reject")]
        for p in good:
            p["crop"] = usable(frame, p["box"], self.layout)
            p["votes"] = [1.0] + [0.0] * len(self.names) if p["crop"] and self.names else list(self.reader.votes(frame, p["box"]))
        with self.lock:
            if self.seen and t < self.seen[-1][0]:  # the source went back
                self.seen.clear()
                self.tracks, self.held, self.floor = Tracks(), None, -math.inf
            people = self.tracks.update(good, t)
            for p in people:
                best = max(range(len(p["votes"])), key=p["votes"].__getitem__)
                sure = best and p["votes"][best] >= tuning["jersey"] and p["samples"] >= 2
                p["shirt"] = best - 1 if sure else None
                p["kit"] = self.names[best - 1] if sure and best <= len(self.names) else "unknown"
            self.aspect = h / w
            row = (t, min(0.5, t - self.seen[-1][0]) if self.seen else 0.1, [
                dict(track=p["track"], shirt=p["shirt"], vote=max(p["votes"][1:], default=0), aim=p["aim"] if p["aim"] >= tuning["stance"] else 0,
                     box=[p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h],
                     look=None if p["crop"] else look(frame, p["box"], self.layout)) for p in people])
            self.seen.append(row)
            if self.held and t <= self.held[0] + AFTER:
                self.held[1].append(row)
            self.people, self.frame = people, frame
            self.stages.update(looks=1, found=len(found), people=len(people), looks_with_people=bool(people),
                               shirt_known=sum(p["shirt"] is not None for p in people), aiming=sum(bool(q["aim"]) for q in row[2]))
            self.rejects.update(p["reject"] for p in self.rejected)
            self.crops.update(p["crop"] for p in people if p["crop"])
            for p in people:
                self.gather(p, frame, t)
            self.following = {k: v for k, v in self.following.items() if k in self.tracks.people}  # gone: choose them again
        clear = {q["shirt"] for q in row[2] if q["aim"]}
        only = clear.pop() if len(clear) == 1 else None
        return people, self.names[only] if only is not None and only < len(self.names) else None

    # ------------------------------------------------------------ teaching

    def place(self, p):
        """The part of the picture a person is in, and whether they are down on a shot: samples should differ."""
        h, w = self.frame.shape[:2]
        l, u, r, b = p["box"]
        return f"{min(2, int(3 * (l + r) / 2 / w))}{min(1, int(2 * (u + b) / 2 / h))}{'a' if p['aim'] >= 0.5 else ''}"

    def gather(self, p, frame, t):
        task = self.following.get(p["track"])
        if task and t - task["t"] >= FOLLOW:
            task["t"], before, task["box"] = t, task.get("box"), p["box"]
            size = max(p["box"][2] - p["box"][0], p["box"][3] - p["box"][1])
            if p["crop"] or before and math.dist(before[:2], p["box"][:2]) > 0.25 * size:
                return  # unclear, or walking: the shirt is smeared
            done = self.shirts.teach(task["shirt"], look(frame, p["box"], self.layout), self.place(p))
            if done:
                del self.following[p["track"]]
            self.learned(done)

    def teach(self, track, shirt):
        """This person wears that shirt (None: does not play). Takes one sample now and follows for more."""
        with self.lock:
            p = next((p for p in self.people if p["track"] == track), None)
            if not p:
                raise ValueError("That person has left the picture. Choose again.")
            self.following = {k: v for k, v in self.following.items() if v["shirt"] != shirt and k != track}
            self.following[track] = dict(shirt=shirt, t=self.seen[-1][0], box=p["box"])
            if not p["crop"]:
                self.shirts.teach(shirt, look(self.frame, p["box"], self.layout), self.place(p))

    def teach_region(self, region, shirt):
        """A shirt the operator marked by hand, because nobody was detected there."""
        with self.lock:
            if self.frame is None:
                raise ValueError("Show the picture first")
            h, w = self.frame.shape[:2]
            box = [round(region[0] * w), round(region[1] * h), round(region[2] * w), round(region[3] * h)]
            if bad := usable(self.frame, box, "marked"):
                raise ValueError(f"That part of the picture cannot be used: {bad}. Mark only the shirt.")
            self.shirts.teach(shirt, look(self.frame, box, "marked"), self.place(dict(box=box, aim=0)) + "m")
        self.learned(True)

    # ------------------------------------------------------------ deciding

    def hold(self, start):
        """A shot began: keep what was seen before it, however long the shot takes."""
        with self.lock:
            self.held = (start, [r for r in self.seen if start - WINDOW <= r[0] <= start + AFTER])

    def decide(self, start, stroke=None):
        """stroke: where the cue ball lay and where it went first, as parts of the picture. Only used from above."""
        with self.lock:
            rows = self.held[1] if self.held and self.held[0] == start else [r for r in self.seen if start - WINDOW <= r[0] <= start + AFTER]
            rows = [r for r in rows if r[0] >= self.floor]
            ran = self.stages["looks"]
        above = self.layout == "overhead"
        result = dict(shirt=None, score=0.0, why="", code="", lean=None, line=False, looks=len(rows), shares={}, sample=None, timeline=[])
        nobody = lambda code: dict(result, code=code, why=WHY[code])
        if not ran:
            return nobody("not_run")
        if not rows:
            return nobody("no_pictures")
        if not any(people for _, _, people in rows):
            return nobody("nobody")
        weight, votes, shirts, samples, lined, line_up, latest = Counter(), {}, {}, {}, Counter(), [], {}
        for t, dt, people in rows:
            fits = {}
            if above and stroke:
                fits = {p["track"]: behind(p["box"], stroke, self.aspect) for p in people}
                first = min((d for _, d in fits.values() if d is not None), default=0)
                # somebody watching from further back on the same line is not the player
                fits = {k: fit * (0.2 if d is not None and d > first + 0.03 else 1) for k, (fit, d) in fits.items()}
            fresh = 0.5 ** (max(0, start - t) / HALF) * dt
            for p in people:
                fit = fits.get(p["track"], 0)
                value = 1 - (1 - p["aim"]) * (1 - fit)
                if p["shirt"] is not None:
                    shirts.setdefault(p["track"], Counter())[p["shirt"]] += 1
                    latest[p["track"]] = p["shirt"]
                line_up.append((round(t - start, 2), p["track"], round(value, 2)))
                if value < 0.25:
                    continue
                weight[p["track"]] += fresh * value
                lined[p["track"]] += fresh * fit
                votes.setdefault(p["track"], []).append(p["vote"])
                if p["look"] is not None:
                    samples[p["track"]] = p["look"]
        if not weight:
            return nobody("nobody_at_cue" if above and stroke else "nobody_aiming")
        # One person keeps one shirt: a misread picture does not matter if the others and the latest agree.
        owner = {}
        for k in weight:
            (shirt, n), = shirts[k].most_common(1) if k in shirts else [(None, 0)]
            owner[k] = shirt if n >= 2 and n >= 0.85 * sum(shirts[k].values()) and latest[k] == shirt else None
        total, known, looks, line = sum(weight.values()), Counter(), {}, Counter()
        for k, w in weight.items():
            if owner[k] is not None:
                known[owner[k]] += w
                line[owner[k]] += lined[k]
                looks.setdefault(owner[k], []).extend(votes[k])
        result["timeline"] = [[t, owner.get(k), v] for t, k, v in line_up if v >= 0.1][-60:]
        top = max(weight, key=weight.get)
        result.update(shares={str(s): round(w / total, 2) for s, w in known.items()},
                      sample=samples[top].round(4).tolist() if top in samples and weight[top] >= SHARE * total else None)
        if not known:
            return nobody("shirt")
        best = max(known, key=known.get)
        result.update(lean=best, line=line[best] > 0.4 * known[best])
        if above and stroke and len(line) > 1 and max(line, key=line.get) != best and max(line.values()) > 0.1 * total:
            result["lean"] = max(line, key=line.get)
            return nobody("conflict")
        if known[best] < SHARE * total:
            return nobody("conflict" if len(known) > 1 else "shirt")
        if len(looks[best]) < 2:
            return nobody("once")
        mean = float(np.mean([v for v in looks[best] if v > 0] or [0]))
        return dict(result, shirt=best, score=round(known[best] / total * mean * min(1, len(looks[best]) / 4), 2))
