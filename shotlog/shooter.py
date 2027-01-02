"""Decide who took a shot, from the pictures just before the cue ball moved.

Two kinds of evidence count. Posture: the trained model saw this person aiming (it knows the side camera).
Stroke: seen from above, this person was behind the cue ball on the line of the stroke. When the pictures do
not show one clear player, the answer is nobody, with the reason. Turn order is never used here.

Next to that answer there can be a guess: the same person showed a clear shirt a few seconds earlier, or stood at
the cue ball and was then hidden. A guess is never an answer. The log shows it as predicted.
"""

import math
import threading
from collections import Counter, deque

import cv2
import numpy as np

from scripts.player_tracks import overlap
from shotlog.officials import Officials, gloves
from shotlog.shirts import look, usable
from shotlog.zones import SMALL, Areas

WINDOW, HALF = 3.0, 0.5  # seconds before the shot that count, and how fast older evidence fades
AFTER = 0.3  # pictures this soon after the start still show the stroke
SHARE = 0.75  # the shooter needs this part of all evidence
FOLLOW = 0.15  # seconds between two samples of a person being taught
KEEP = 1.5  # a person hidden for this long is still the same person
PAST = 12.0  # seconds before a shot in which a person's shirt is still remembered
HIDDEN = 4.0  # seconds that somebody can be out of sight and still be guessed
FLICKER = 0.3  # a person who is missing for this long is still standing there
PURE = 0.85  # one person keeps one shirt: this part of the clear pictures must agree
STEADY = 0.3  # clear pictures of a shirt must lie this far apart, in seconds: one glare can spoil several in a row
WALK = 0.5  # picture widths that somebody can walk in a second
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
    # The generic person network has no staff class. A second box for the
    # same official must not put them straight back into shirt matching.
    staff = [p for p in found if p.get("reject") == "staff" and p["conf"] >= 0.65]
    seen = general.predict(frame, classes=[0], device=device, conf=0.15, verbose=False, imgsz=size)[0].boxes if general else None
    for box, conf in zip(seen.xyxy.tolist(), seen.conf.tolist()) if general else ():
        p = dict(box=list(map(round, box)), aim=0.0, conf=conf, by="person")
        if box[2] - box[0] < 12 or box[3] - box[1] < 22:
            p["reject"] = "too small"
        elif any(overlap(p["box"], q["box"])[1] >= 0.55 for q in known):
            p["reject"] = "same person"
        elif conf < 0.4:
            p["reject"] = "too uncertain"
        elif any(overlap(p["box"], q["box"])[0] >= 0.6 for q in staff):
            p["reject"] = "staff overlap"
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
                    pairs.append((near + 0.3 * same - 0.4 * (t - p["t"]), i, k))  # whoever was there last, not who left before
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


def middle(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class Shooter:
    def __init__(self, shirts, finder=find_people, names=(), layout="two"):
        self.shirts, self.finder, self.names, self.layout = shirts, finder, names, layout
        self.reader = shirts
        self.lock = threading.Lock()
        self.learned = lambda done: None  # told after every sample
        self.areas, self.find_areas = Areas(), lambda shape: Areas()  # what does not count in this picture
        self.unsure = False  # the camera may have moved: learn nothing by itself
        self.clear()

    def clear(self):
        """A new source: nothing seen before it counts."""
        self.people, self.rejected, self.frame, self.following = [], [], None, {}
        self.tracks, self.stages, self.rejects, self.crops = Tracks(), Counter(), Counter(), Counter()
        self.seen = deque(maxlen=400)  # (time, seconds since the look before, people)
        self.held, self.floor, self.aspect = None, -math.inf, 9 / 16
        self.told = set()  # everybody the operator ever said something about
        self.said = {}  # track -> what the operator said about this person: a shirt, or None for "not a player"
        self.shirts.whose = []  # the track numbers begin again
        self.officials, self.part, self.shape = Officials(), 0, None
        self.table, self.cloth_at, self.cloth = [], -math.inf, None

    @property
    def above(self):
        """The table and the people are in one picture, so the line of the stroke says who played."""
        return self.layout in ("overhead", "angled")

    def cut(self):
        """The picture changed. What was seen stays evidence, but nobody can be followed across the change."""
        with self.lock:
            self.tracks.people.clear()
            self.said.clear()
            self.part += 1

    def rack_table(self, now):
        """What the table camera sees. Only useful when the people are in the same picture."""
        if self.above:
            with self.lock:
                self.table = now.get("table") or self.table
                h, w = self.frame.shape[:2] if self.frame is not None else (1, 1)
                self.officials.table(now, [(p["track"], [p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h]) for p in self.people])

    def find_cloth(self, frame, t):
        """The colour of the cloth, so that it is not taken for a shirt where a player leans over the table."""
        if t - self.cloth_at < 5 or len(self.table) != 6:
            return
        self.cloth_at, self.cloth = t, None
        small = cv2.cvtColor(cv2.resize(frame, SMALL, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
        shape = np.zeros(SMALL[::-1], np.uint8)
        cv2.fillPoly(shape, [np.int32(cv2.convexHull(np.float32(self.table))[:, 0] * SMALL)], 1)
        inside = small[shape > 0]
        if len(inside) < 200 or np.median(inside[:, 1]) < 40:
            return
        color = np.median(inside, 0)
        patch = cv2.cvtColor(np.full((40, 40, 3), color, np.uint8), cv2.COLOR_HSV2BGR)
        seen, rows = look(patch, [0, 0, 40, 40], "marked"), getattr(self.shirts, "rows", {})
        if not any(r and self.shirts.distance(r, seen) < 0.4 for r in rows.values()):  # nobody wears this colour
            self.cloth = float(color[0]), shape

    def keeper(self, frame, box, others=()):
        """Which pixels of a shirt count: not those on a screen, not the cloth and not where others stand. None: all of them."""
        h, w = frame.shape[:2]
        part = [box[0] / w, box[1] / h, box[2] / w, box[3] / h]
        screens = self.areas.mask if self.areas.share(part) > 0 else None
        l, u, r, b = (max(0, min(1, v)) for v in part)
        cloth = self.cloth if self.cloth and self.cloth[1][int(u * SMALL[1]) : int(b * SMALL[1]) + 1, int(l * SMALL[0]) : int(r * SMALL[0]) + 1].any() else None
        if screens is None and cloth is None and not others:
            return None

        def keep(pixels, rows, columns):
            place = lambda mask: mask[np.ix_((np.arange(pixels.shape[0]) + rows.start) * mask.shape[0] // h, (np.arange(pixels.shape[1]) + columns.start) * mask.shape[1] // w)]
            out = np.ones(pixels.shape[:2], bool)
            for l, u, r, b in others:
                out[max(0, int(u) - rows.start) : max(0, int(b) - rows.start), max(0, int(l) - columns.start) : max(0, int(r) - columns.start)] = False
            if screens is not None:
                out &= place(screens) == 0
            if cloth is not None:
                hue, sat, _ = cv2.split(cv2.cvtColor(pixels, cv2.COLOR_BGR2HSV))
                away = np.abs(hue.astype(np.float32) - cloth[0])
                out &= ~((np.minimum(away, 180 - away) < 9) & (sat > 35) & (place(cloth[1]) > 0))
            return out

        return keep

    def on_screens(self, found, w, h, t):
        """A figure on a screen is nobody. Somebody who walks in front of one stays, but without a readable shirt."""
        for p in found:
            share = self.areas.share([p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h])
            p["outside"] = share < 0.4 or any(q.get("outside") and t - q["t"] < 1 and overlap(p["box"], q["box"])[0] > 0.3 for q in self.tracks.people.values())
            if share >= 0.6 and not p.get("reject"):
                p["reject" if not p["outside"] else "crop"] = "screen"

    def __call__(self, frame, stance, tracks, t, device, general, tuning):
        """Takes the place of arena_capture.classify."""
        if self.above:  # people are cut off at the edges and small, so look at a larger picture
            tuning = dict(tuning, people_size=960)
        found = self.finder(frame, t, stance=stance, device=device, general=general, tuning=tuning)
        h, w = frame.shape[:2]
        found = [dict(p) for p in found]
        if self.shape != (h, w):
            self.shape, self.areas = (h, w), self.find_areas((h, w))
        if self.areas.rows:
            self.on_screens(found, w, h, t)
        self.find_cloth(frame, t)
        good, self.rejected = [p for p in found if not p.get("reject")], [p for p in found if p.get("reject")]
        self.shirts.away = {k for k, v in self.said.items() if v is None and k in self.tracks.people}
        for p in good:
            near = [q["box"] for q in good if q is not p and overlap(p["box"], q["box"])[1] >= 0.35]
            # The shared part shows only one of them. From above nobody knows whom; from the side the one in front stands lower.
            keep = self.keeper(frame, p["box"], [b for b in near if self.above or b[3] > p["box"][3] - 0.03 * (p["box"][3] - p["box"][1])])
            p["crop"] = p.get("crop") or usable(frame, p["box"], self.layout, keep)
            p["votes"] = [1.0] + [0.0] * len(self.names) if p["crop"] not in ("", "covered") and self.names else list(self.reader.votes(frame, p["box"], *([keep] if keep else [])))
            best = max(range(len(p["votes"])), key=p["votes"].__getitem__)
            p["clear"] = best - 1 if best and p["votes"][best] >= 0.65 else None
            p["look"] = None if p["crop"] else look(frame, p["box"], self.layout, keep)
            p["crossed"] = bool(near)
        with self.lock:
            if self.seen and t < self.seen[-1][0]:  # the source went back
                self.seen.clear()
                self.tracks, self.held, self.floor, self.said, self.told, self.shirts.whose = Tracks(), None, -math.inf, {}, set(), []
            people = self.tracks.update(good, t)
            for p in people:
                self.officials.person(p["track"], p["look"], gloves(frame, p["box"]) if self.above or not p["crop"] else 0)
                if p["crossed"]:
                    self.said.pop(p["track"], None)  # it may be the other one now
                    self.told.discard(p["track"])
            self.officials.keep(self.tracks.people)
            self.said = {k: v for k, v in self.said.items() if k in self.tracks.people}
            for p in people:
                if self.said.get(p["track"], 0) is None:
                    self.rejected.append(dict(p, reject="not a player"))
            people = [p for p in people if self.said.get(p["track"], 0) is not None]
            for p in people:
                best = max(range(len(p["votes"])), key=p["votes"].__getitem__)
                sure = best and p["votes"][best] >= tuning["jersey"] and p["samples"] >= 2
                p["shirt"] = best - 1 if sure else None
                if p["track"] in self.said and not (sure and p["samples"] >= 8 and best - 1 != self.said[p["track"]]):
                    p["shirt"], sure, best = self.said[p["track"]], True, self.said[p["track"]] + 1
                    p["votes"] = [0.0] * len(p["votes"])
                    p["votes"][best] = 1.0
                p["kit"] = self.names[best - 1] if sure and best <= len(self.names) else "unknown"
            self.aspect = h / w
            row = (t, min(0.5, t - self.seen[-1][0]) if self.seen else 0.1, [
                dict(track=p["track"], shirt=p["shirt"], vote=max(p["votes"][1:], default=0), aim=p["aim"] if p["aim"] >= tuning["stance"] else 0,
                     box=[p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h],
                     look=p["look"], clear=p["clear"], crossed=p["crossed"], part=self.part) for p in people])
            self.seen.append(row)
            if self.held and t <= self.held[0] + AFTER:
                self.held[1].append(row)
                self.held[2].append(row)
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
            if p["crop"] or self.unsure or before and math.dist(before[:2], p["box"][:2]) > 0.25 * size:
                return  # unclear, or walking: the shirt is smeared
            done = self.shirts.teach(task["shirt"], p["look"], self.place(p), p["track"])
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
            self.said[track] = shirt  # true at once, before enough samples are there
            self.told.add(track)
            if not p["crop"]:
                self.shirts.teach(shirt, p["look"], self.place(p), track)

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
            self.held = (start, [r for r in self.seen if start - WINDOW <= r[0] <= start + AFTER], [r for r in self.seen if start - PAST <= r[0] <= start + AFTER])

    def fits(self, people, stroke, around=()):
        """How well everybody in one picture fits the stroke, and the same without looking at the others: (fits, alone).

        around: people who are missing here and were seen just before and just after."""
        fits = {p["track"]: behind(p["box"], stroke, self.aspect) for p in people}
        also = [behind(p["box"], stroke, self.aspect) for p in around if p["track"] not in fits]
        first = min((d for _, d in [*fits.values(), *also] if d is not None), default=0)
        # somebody watching from further back on the same line is not the player
        return {k: fit * (0.2 if d is not None and d > first + 0.03 else 1) for k, (fit, d) in fits.items()}, {k: fit for k, (fit, _) in fits.items()}

    @staticmethod
    def around(rows, t):
        """People who were seen both just before and just after this time: in between they were only not found."""
        before, after = ({p["track"]: p for s, _, people in rows if 0 < side * (s - t) <= FLICKER for p in people} for side in (-1, 1))
        return [p for k, p in before.items() if k in after]

    def decide(self, start, stroke=None):
        """stroke: where the cue ball lay and where it went first, as parts of the picture. Only used from above."""
        with self.lock:
            held = self.held if self.held and self.held[0] == start else None
            rows = held[1] if held else [r for r in self.seen if start - WINDOW <= r[0] <= start + AFTER]
            rows = [r for r in rows if r[0] >= self.floor]
            past = [r for r in (held[2] if held else self.seen) if max(self.floor, start - PAST) <= r[0] <= start + AFTER]
            ran, told = self.stages["looks"], set(self.told)
        result = self.judge(rows, ran, start, stroke if self.above else None, told)
        if result["shirt"] is None and result["code"] not in ("not_run", "conflict") and past:
            result["guess"] = self.guess(past, start, stroke if self.above else None)
        return result

    def guess(self, rows, start, stroke):
        """Who it probably was, from what was seen earlier: {shirt, source, why, support}, or None."""
        part = max((p["part"] for r in rows for p in r[2]), default=0)
        rows = [(t, [p for p in people if p["part"] == part]) for t, _, people in rows]  # nobody is followed across a cut
        at_cue, last, when = Counter(), {}, {}
        for t, people in rows:
            fits = self.fits(people, stroke)[0] if stroke else {}
            for p in people:
                k = p["track"]
                last[k] = (t, p)
                value = max(p["aim"], fits.get(k, 0))
                if value >= 0.5 and t >= start - WINDOW - HIDDEN:
                    at_cue[k] += value * 0.5 ** ((start - t) / 1.5)
                    when[k] = t
        if not at_cue:
            return None
        k = max(at_cue, key=at_cue.get)
        if at_cue[k] < SHARE * sum(at_cue.values()):
            return None
        gone = start - when[k]
        if gone > HIDDEN or gone > 1 and last[k][0] > when[k] + 0.6:  # too long ago, or that person walked away from the ball
            return None
        found = self.history(rows, k)
        if found:
            shirt, t = found
            hidden = gone > 0.6
            return dict(shirt=shirt, source="motion" if hidden else "shirt history", track=k, support=round(0.9 * 0.5 ** ((start - t) / 6), 2),
                        why=f"Stood at the cue ball {gone:.1f} s before, then was hidden" if hidden else f"The same person showed this shirt {max(0, start - t):.1f} s before")
        # A new person at the cue ball: did exactly one known person disappear right there just before?
        first = next((t, p) for t, people in rows for p in people if p["track"] == k)
        near = [q for q, (t, p) in last.items() if q != k and 0 < first[0] - t <= HIDDEN
                and math.dist(middle(p["box"]), middle(first[1]["box"])) < 0.12 + 0.05 * (first[0] - t)]
        others = {h[0] for q in last if q not in (k, *near) and last[q][0] > first[0] and (h := self.history(rows, q))}
        found = self.history(rows, near[0]) if len(near) == 1 else None
        if not found or found[0] in others:
            return None
        return dict(shirt=found[0], source="motion", track=k, support=round(0.7 * 0.5 ** ((start - found[1]) / 6), 2),
                    why=f"This player was last seen right there, {start - found[1]:.1f} s before")

    @staticmethod
    def history(rows, track):
        """The shirt of a person from all clear pictures since they last crossed somebody: (shirt, time), or None."""
        clear = []
        for t, people in rows:
            for p in people:
                if p["track"] == track:
                    if p["crossed"]:
                        clear = []
                    elif p["clear"] is not None:
                        clear.append((p["clear"], t))
        if len(clear) < 3:
            return None
        (shirt, n), = Counter(c for c, _ in clear).most_common(1)
        return (shirt, clear[-1][1]) if n >= 0.85 * len(clear) and clear[-1][0] == shirt else None

    @staticmethod
    def changed(reads):
        """When another person took over a track, seen from the clear shirts [(time, shirt)]: a time, or None."""
        best = None
        for i in range(3, len(reads) - 3):
            (a, n), = Counter(s for _, s in reads[:i]).most_common(1)
            (b, m), = Counter(s for _, s in reads[i:]).most_common(1)
            if (a != b and n >= max(3, PURE * i) and m >= max(4, PURE * (len(reads) - i)) and reads[i][1] == reads[-1][1] == b
                    and reads[-1][0] - reads[i][0] >= 0.5 and (best is None or n + m > best[0])):
                best = n + m, reads[i][0]
        return best and best[1]

    @staticmethod
    def gone(values, owner, start):
        """Tracks at the cue ball whose person was then seen away from it, while somebody else took the place.

        values: track -> [(time, fit, fit without looking at the others, middle of the box)]"""
        out = set()
        for k, mine in values.items():
            same, seen = {k}, list(mine)
            # A person who walks fast is lost and found as a new track. It must be the same colour, soon after and within reach:
            # anybody else in that colour proves nothing.
            for q, other in sorted(values.items(), key=lambda row: row[1][0][0]):
                wait = other[0][0] - seen[-1][0]
                if q != k and owner[k] is not None and owner[q] == owner[k] and 0 < wait <= KEEP and math.dist(other[0][3], seen[-1][3]) <= 0.1 + WALK * wait:
                    same.add(q)
                    seen += other
            last = max((t for t, _, alone, _ in seen if alone >= 0.25), default=None)
            if last is None or last > start - 0.5 or sum(t > last for t, *_ in seen) < 3:
                continue
            if any(sum(t > last and value >= 0.25 for t, value, *_ in values[q]) >= 2 for q in values if q not in same):
                out.add(k)
        return out

    def judge(self, rows, ran, start, stroke, told=()):
        """told: people the operator named or ruled out. Nothing read from single pictures overrules that."""
        above = self.above
        result = dict(shirt=None, score=0.0, why="", code="", lean=None, line=False, looks=len(rows), shares={}, sample=None, timeline=[], guess=None, track=None, box=None)
        nobody = lambda code: dict(result, code=code, why=WHY[code])
        if not ran:
            return nobody("not_run")
        if not rows:
            return nobody("no_pictures")
        if not any(people for _, _, people in rows):
            return nobody("nobody")
        weight, votes, shirts, samples, lined, line_up, latest, places = Counter(), {}, {}, {}, Counter(), [], {}, {}
        clear, values, readable = {}, {}, Counter()
        for t, _, people in rows:
            for p in people:
                if p["crossed"]:
                    clear[p["track"]], readable[p["track"]] = [], 0  # it may be the other one now
                    continue
                readable[p["track"]] += p["look"] is not None
                if p["clear"] is not None:
                    clear.setdefault(p["track"], []).append((t, p["clear"]))
        split = {k: at for k, reads in clear.items() if k not in told and (at := self.changed(reads)) is not None}
        rows = [(t, dt, [dict(p, track=-1 - p["track"]) if t < split.get(p["track"], t) else p for p in people]) for t, dt, people in rows]
        for k, at in split.items():  # two people: everything before the change belongs to the first one
            clear[-1 - k], clear[k] = [r for r in clear[k] if r[0] < at], [r for r in clear[k] if r[0] >= at]
        for t, dt, people in rows:
            fits, alone = self.fits(people, stroke, self.around(rows, t)) if stroke else ({}, {})
            fresh = 0.5 ** (max(0, start - t) / HALF) * dt
            for p in people:
                fit = fits.get(p["track"], 0)
                value = 1 - (1 - p["aim"]) * (1 - fit)
                if p["shirt"] is not None:
                    shirts.setdefault(p["track"], Counter())[p["shirt"]] += 1
                    latest[p["track"]] = p["shirt"]
                line_up.append((round(t - start, 2), p["track"], round(value, 2)))
                values.setdefault(p["track"], []).append((t, value, alone.get(p["track"], 0), middle(p["box"])))
                if value < 0.25:
                    continue
                weight[p["track"]] += fresh * value
                lined[p["track"]] += fresh * fit
                votes.setdefault(p["track"], []).append(p["vote"])
                places[p["track"]] = [round(v, 3) for v in p["box"]]
                if p["look"] is not None:
                    samples[p["track"]] = p["look"]
        if not weight:
            return nobody("nobody_at_cue" if above and stroke else "nobody_aiming")
        # One person keeps one shirt: a misread picture does not matter if the others and the latest agree.
        owner = {}
        for k in values:
            (shirt, n), = shirts[k].most_common(1) if k in shirts else [(None, 0)]
            owner[k] = shirt if n >= 2 and n >= PURE * sum(shirts[k].values()) and latest[k] == shirt else None
            reads, parted = clear.get(k, []), k in split or -1 - k in split
            if k not in told and (owner[k] is None or parted) and len(reads) >= 3:  # the average hides a shirt that single pictures show clearly
                (shirt, n), = Counter(c for _, c in reads).most_common(1)
                # Several pictures that say nothing, or another shirt, are an answer too. After a split they were counted together.
                often = parted or n >= 0.5 * readable[k] and reads[-1][0] - reads[0][0] >= STEADY
                owner[k] = shirt if often and n >= max(3, PURE * len(reads)) and reads[-1][1] == shirt else None
        for k in self.gone(values, owner, start) if stroke else ():  # a pose that is not seen does not say that somebody left
            weight.pop(k, None)
        top = max(weight, key=weight.get)
        mine = [t for t, *_ in values[top]]
        for k in [k for k in weight if k != top and owner[k] is None and len(values[k]) <= 2]:
            both = [shirt for _, shirt in clear.get(top, []) + clear.get(k, [])]
            if sum(shirt == owner[top] for shirt in both) < PURE * len(both):
                continue  # too often another shirt for one person
            here = [t for t, *_ in values[k]]
            before, after = (max((t for t in mine if t < here[0]), default=-math.inf), min((t for t in mine if t > here[-1]), default=math.inf))
            if after - before <= 2 * FLICKER and not set(mine) & set(here) and math.dist(middle(places[k]), middle(places[top])) < 0.03:  # the same person, misread for a moment
                weight[top] += weight.pop(k)
        total, known, looks, line = sum(weight.values()), Counter(), {}, Counter()
        for k, w in weight.items():
            if owner[k] is not None:
                known[owner[k]] += w
                line[owner[k]] += lined[k]
                looks.setdefault(owner[k], []).extend(votes[k])
        result["timeline"] = [[t, owner.get(k), v] for t, k, v in line_up if v >= 0.1][-60:]
        result.update(track=top if top >= 0 else -1 - top, box=places[top], shares={str(s): round(w / total, 2) for s, w in known.items()},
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
