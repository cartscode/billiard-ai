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
from shotlog.shirts import look, usable, referee_uniform, jersey_box

WINDOW, HALF = 3.0, 0.5  # seconds before the shot that count, and how fast older evidence fades
AFTER = 0.3  # pictures this soon after the start still show the stroke
SHARE = 0.75  # the shooter needs this part of all evidence
FOLLOW = 0.15  # seconds between two samples of a person being taught
KEEP = 3.0  # longer gaps require a matching shirt as well as proximity
MEMORY = 2.0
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


def merge_people(found):
    """Keep the tighter observation and the strongest stance for duplicate boxes."""
    kept = []
    for p in sorted(found, key=lambda v: (v["box"][2]-v["box"][0])*(v["box"][3]-v["box"][1])):
        for q in kept:
            iou, inside = overlap(p["box"], q["box"])
            if iou >= .65 or (inside >= .9 and iou >= .38):
                q["aim"] = max(q["aim"], p["aim"])
                p["reject"] = "same person"
                break
        else:
            kept.append(p)
    return kept


class Tracks:
    """Keeps a person's number and shirt votes from picture to picture, at any picture rate."""

    def __init__(self):
        self.people, self.next = {}, 0
        self.previous = None

    def release(self):
        for p in self.people.values():
            for key in ("locked", "lock_score", "strong", "certain"):
                p.pop(key, None)

    def update(self, found, t, threshold=0.65):
        self.people = {k: p for k, p in self.people.items() if 0 <= t - p["t"] <= KEEP}
        pairs = []
        for i, d in enumerate(found):
            l, u, r, b = d["box"]
            for k, p in self.people.items():
                gap = t - p["t"]
                iou, _ = overlap(d["box"], p["box"])
                size = max(r - l, b - u, 1)
                away = math.dist(((l + r) / 2, (u + b) / 2), ((p["box"][0] + p["box"][2]) / 2, (p["box"][1] + p["box"][3]) / 2)) / size
                near = max(iou, 0.5 - away / (1 + 2 * (t - p["t"])))
                if 0 < gap <= 0.5 and "velocity" in p:
                    dx, dy = (v * min(gap, 0.3) for v in p["velocity"])
                    predicted = [x + offset for x, offset in zip(p["box"], (dx, dy, dx, dy))]
                    near = max(near, 0.9 * overlap(d["box"], predicted)[0])
                other = lambda v: max(v) >= 0.65 and max(v[1:], default=0) == max(v) and v.index(max(v))
                identity = p.get("identity") or other(p["votes"])
                observed = other(d["votes"])
                if gap > 1.5 and (not observed or observed != identity or near < 0.3):
                    continue
                if near > 0.15 and not (observed and identity and observed != identity):
                    same = sum(a * b for a, b in zip(d["votes"], p["votes"]))
                    pairs.append((near + 0.3 * same, i, k))
                elif (observed and identity and observed != identity and iou > .68 and gap < .45
                      and p.get("identified") is not None and d.get("jersey_colour") is None
                      and (p["aim"] > .45 or d["aim"] > .45)):
                    # A bent player can briefly show mostly table or sleeves.
                    pairs.append((iou * .65, i, k))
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
                if (old.get("identity") and d.get("jersey_colour") is None and
                        t - old["identified"] < .8 and max(d["votes"][1:], default=0) >= .65
                        and d["votes"].index(max(d["votes"])) != old["identity"]):
                    d = dict(d, votes=[1.] + [0.]*(len(d["votes"])-1), crop="conflicting shirt")
                part = 1 - 0.5 ** (max(t - old["t"], 0.05) / 0.3)  # half of an old vote is gone after 0.3 seconds
                mix = lambda a, b: a + part * (b - a)
                now = dict(d, track=k, samples=old["samples"] + 1, votes=[mix(a, b) for a, b in zip(old["votes"], d["votes"])],
                           aim=mix(old["aim"], d["aim"]))
                dt = t - old["t"]
                if 0 < dt <= 0.5:
                    delta = [x - y for x, y in zip(d["box"], old["box"])]
                    now["velocity"] = [(delta[j] + delta[j + 2]) / (2 * max(dt, 0.05)) for j in (0, 1)]
            # Only raw, clear readings refresh memory. Never feed a guess back into the votes.
            raw = d["votes"]
            best = raw.index(max(raw))
            clear = best and not d.get("crop") and raw[best] >= threshold
            continuous = old and old["t"] == self.previous and 0 < t - old["t"] <= .6
            for key, minimum in (("strong", .90), ("certain", .95)):
                prior = old.get(key, 0) if continuous and old.get("candidate") == best else 0
                now[key] = prior + 1 if clear and raw[best] >= minimum else 0
            if old and old.get("locked") and t - old["t"] <= .6:
                now.update(locked=old["locked"], lock_score=old["lock_score"])
            if now["strong"] >= 3 and (not now.get("locked") or now["certain"] >= 3):
                now.update(locked=best, lock_score=raw[best])
            if old and t - old.get("identified", -math.inf) <= MEMORY:
                if (not best or best == old["identity"]) and (d.get("crop") or raw[0] < 0.9 or t - old["identified"] <= 0.5):
                    now.update(identity=old["identity"], identified=old["identified"])
            if clear and old and (old.get("candidate") == best or old.get("identity") == best):
                now.update(identity=best, identified=t)
            now["candidate"] = best if clear else None
            now["streak"] = (old.get("streak", 0) + 1 if old and old.get("candidate") == best else 1) if clear else 0
            now["gloves"] = (old.get("gloves", 0) if old else 0) + 1 if d.get("glove") else 0
            if now["gloves"] >= 3:
                now["official_until"] = t + 1.2
            elif old and old.get("official_until", -1) >= t:
                now["official_until"] = old["official_until"]
            self.people[k] = dict(now, t=t)
            out.append(now)
        self.previous = t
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
        self.mode, self.black_kit = "semi", False
        self.colours = []
        self.lock = threading.Lock()
        self.referee_samples = deque(maxlen=12)
        self.learned = lambda done: None  # told after every sample
        self.clear()

    def clear(self):
        """A new source: nothing seen before it counts."""
        self.people, self.rejected, self.frame, self.following = [], [], None, {}
        self.auto_skip, self.overrides, self.last_auto = set(), {}, {}
        self.tracks, self.stages, self.rejects, self.crops = Tracks(), Counter(), Counter(), Counter()
        self.seen = deque(maxlen=400)  # (time, seconds since the look before, people)
        self.held, self.floor, self.aspect = None, -math.inf, 9 / 16
        self.turn = None
        self.last_aim = None
        self.rack_points = []
        self.officials, self.arranging = set(), {}

    def set_turn(self, rack, player):
        with self.lock:
            if self.turn != (rack, player):
                self.tracks.release()
                self.last_aim = None
                self.turn = (rack, player)

    def label_turn(self, people, stance):
        """Display a turn estimate separately from the camera votes used for training."""
        if self.mode == "manual" or len(self.names) != 2 or not self.turn:
            return
        expected = self.turn[1]
        if expected not in (0, 1):
            return
        aiming = [p for p in people if not p["official"] and p["aim"] >= stance]
        if len(aiming) != 1:
            return
        p = aiming[0]
        if p["shirt"] is not None and p["shirt"] != expected:
            p["kit"] = self.names[p["shirt"]] + " [off turn]"
            return
        if p["track"] in self.overrides or p["certain"] >= 3:
            return
        if p["shirt"] == expected and p["candidate"] == expected + 1:
            return
        if any(q is not p and q["shirt"] == expected and q["certain"] >= 3 for q in people):
            return
        p.update(kit=self.names[expected] + " [turn order]", turn_estimate=True, color=(255,175,75))

    def remember_aim(self, people, t, stance):
        if self.mode == "manual" or len(self.names) != 2:
            return
        aiming = [p for p in people if not p["official"] and p["aim"] >= stance]
        if len(aiming) > 1:
            self.last_aim = None
        elif aiming:
            p = aiming[0]
            if p.get("locked") and p["strong"] >= 3 and p["candidate"] == p["locked"]:
                self.last_aim = (t, p["track"], p["shirt"])
            if self.last_aim and self.last_aim[1] != p["track"] and p["shirt"] is not None:
                self.last_aim = None

    def referee(self, p, frame, tuning, sure):
        k = p["track"]
        if k in self.overrides:
            return self.overrides[k] is None
        if self.mode == "manual":
            return False
        if (p["jersey_colour"] is not None or p["aim"] >= tuning["stance"]
                or (sure and (self.black_kit or (p.get("locked") and not p["glove"])))):
            self.officials.discard(k)
            self.arranging.pop(k, None)
            return False
        h, w = frame.shape[:2]
        l, u, r, b = p["box"]
        reach = [(x,y) for x,y in self.rack_points if l <= x*w <= r and u <= y*h <= b]
        arranging = False
        if len(reach) >= 4:
            count, origin, moved = self.arranging.get(k, (0, p["box"], False))
            moved = moved or any(abs(a-b) > .006*w for a,b in zip(origin, p["box"]))
            self.arranging[k] = count + 1, origin, moved
            arranging = count >= 2 and (moved or p["glove"])
        else:
            self.arranging.pop(k, None)
        if p["crop"] or not (arranging or "official_until" in p or self.referee_samples):
            return k in self.officials
        sample = look(frame, p["region"], self.layout)
        dark = sample[24]**2 + sample[25]**2 > .55 and sample[24]**2 > .05
        if "official_until" in p or (arranging and dark and not self.black_kit):
            if k not in self.officials or arranging:
                self.referee_samples.append((self.layout, sample))
            self.officials.add(k)
        elif dark and not self.black_kit and not sure and p["samples"] >= 3 and any(
                view == self.layout and np.linalg.norm(sample - ref) < .14 for view, ref in self.referee_samples):
            self.officials.add(k)
        return k in self.officials

    def __call__(self, frame, stance, tracks, t, device, general, tuning):
        """Takes the place of arena_capture.classify."""
        if self.layout == "overhead":  # people are cut off at the edges and small, so look at a larger picture
            tuning = dict(tuning, people_size=960)
        found = self.finder(frame, t, stance=stance, device=device, general=general, tuning=tuning)
        h, w = frame.shape[:2]
        found = [dict(p) for p in found]
        good = merge_people([p for p in found if not p.get("reject")])
        self.rejected = [p for p in found if p.get("reject")]
        for p in good:
            region, colour = jersey_box(frame, p["box"], self.colours) if self.colours and self.layout == "overhead" else (p["box"], None)
            p["region"] = region
            p["crop"] = usable(frame, region, self.layout)
            p["votes"] = [1.0] + [0.0] * len(self.names) if p["crop"] and self.names else list(self.reader.votes(frame, region))
            if colour is not None and not p["crop"]:
                p["votes"] = [.24 * v + .76 * (i == colour+1) for i,v in enumerate(p["votes"])]
            p["glove"] = bool(colour is None and p["aim"] < tuning["stance"] and self.names and self.mode != "manual" and not p["crop"] and
                              referee_uniform(frame, p["box"], self.layout))
            p["jersey_colour"] = colour
        with self.lock:
            if self.seen and t < self.seen[-1][0]:  # the source went back
                self.last_aim = None
                self.seen.clear()
                self.tracks, self.held, self.floor = Tracks(), None, -math.inf
                self.officials.clear()
                self.arranging.clear()
                self.following.clear()
                self.overrides.clear()
                self.last_auto.clear()
            people = self.tracks.update(good, t, tuning["jersey"])
            self.officials.intersection_update(self.tracks.people)
            self.arranging = {k:v for k,v in self.arranging.items() if k in self.tracks.people}
            for p in people:
                best = max(range(len(p["votes"])), key=p["votes"].__getitem__)
                sure = best and p["votes"][best] >= tuning["jersey"] and p["samples"] >= 2 and not (self.names and p["crop"])
                p["shirt"] = best - 1 if sure else None
                remembered = p.get("identity")
                label = best if sure else remembered
                p["kit"] = self.names[label - 1] + ("" if sure else " ?") if label and label <= len(self.names) else "unknown"
                k = p["track"]
                p["official"] = self.referee(p, frame, tuning, sure)
                if p["official"]:
                    p.update(kit="Referee / staff", shirt=None, identity=None)
                elif k in self.overrides:
                    p["shirt"] = self.overrides[k]
                    p["kit"] = self.names[p["shirt"]] if p["shirt"] < len(self.names) else "confirmed"
                    p["identity"] = best = p["shirt"] + 1
                    sure = True
                elif p.get("locked") and p["locked"] <= len(self.names):
                    best, sure = p["locked"], True
                    p.update(shirt=best-1, identity=best, kit=self.names[best-1] + " [locked]")
                p["color"] = ((220, 120, 210) if p["official"] else (40, 180, 255) if not sure
                              else [(100, 220, 80), (255, 160, 60), (90, 220, 250), (225, 195, 100)][(best - 1) % 4])
                p["kit_scores"] = [p.get("lock_score", p["votes"][best])] if sure else p["votes"]
            self.remember_aim(people, t, tuning["stance"])
            self.label_turn(people, tuning["stance"])
            self.aspect = h / w
            row = (t, min(0.5, t - self.seen[-1][0]) if self.seen else 0.1, [
                dict(track=p["track"], shirt=p["shirt"], memory=p.get("identity"), vote=max(p["votes"][1:], default=0), aim=p["aim"] if p["aim"] >= tuning["stance"] else 0,
                     certain=p["shirt"] is not None and p["certain"] >= 3 and p["candidate"] == p["shirt"] + 1,
                     confirmed=p["track"] in self.overrides,
                     box=[p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h],
                     look=None if p["crop"] else look(frame, p["region"], self.layout)) for p in people if not p["official"]])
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
                self.auto_collect(p, people, frame, t)
            self.overrides = {k: v for k, v in self.overrides.items() if k in self.tracks.people}
            self.following = {k: v for k, v in self.following.items() if k in self.tracks.people and t - self.tracks.people[k]["t"] <= 1.5}  # gone: choose them again
        clear = {q["shirt"] for q in row[2] if q["aim"]}
        only = clear.pop() if len(clear) == 1 else None
        return people, self.names[only] if only is not None and only < len(self.names) else None

    # ------------------------------------------------------------ teaching

    def auto_collect(self, p, people, frame, t):
        g = p["shirt"]
        if (self.mode != "auto" or g is None or g in self.auto_skip or p["official"] or p["crop"]
                or p["track"] in self.following or p["streak"] < 4 or p["votes"][g + 1] < 0.85
                or p["candidate"] != g + 1 or t - self.last_auto.get(g, -math.inf) < FOLLOW
                or sum(q["shirt"] == g for q in people) != 1 or self.shirts.counts()[g] >= 24
                or any(overlap(p["box"], q["box"])[1] > 0.2 for q in people if q is not p)):
            return
        self.last_auto[g] = t
        self.shirts.teach(g, look(frame, p["region"], self.layout), self.place(p))
        self.learned(self.shirts.counts()[g] == 24)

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
            done = self.shirts.teach(task["shirt"], look(frame, p["region"], self.layout), self.place(p))
            if self.mode == "semi" and task["shirt"] is not None:
                done |= self.shirts.counts()[task["shirt"]] >= task["target"]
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
            self.overrides[track] = shirt
            self.following[track] = dict(shirt=shirt, t=self.seen[-1][0], box=p["box"],
                                         target=max(24, len(self.shirts.rows.get(shirt, [])) + 1))
            if not p["crop"]:
                self.shirts.teach(shirt, look(self.frame, p["region"], self.layout), self.place(p))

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
            self.held_aim = self.last_aim

    def decide(self, start, stroke=None):
        """stroke: where the cue ball lay and where it went first, as parts of the picture. Only used from above."""
        with self.lock:
            rows = self.held[1] if self.held and self.held[0] == start else [r for r in self.seen if start - WINDOW <= r[0] <= start + AFTER]
            rows = [r for r in rows if r[0] >= self.floor]
            ran = self.stages["looks"]
            memory = getattr(self, "held_aim", None) if self.held and self.held[0] == start else self.last_aim
        above = self.layout == "overhead"
        result = dict(shirt=None, score=0.0, why="", code="", lean=None, line=False, looks=len(rows), shares={}, sample=None, timeline=[])
        def nobody(code):
            if (memory and self.turn and self.turn[1] is None and self.mode != "manual"
                    and code in ("shirt", "nobody", "no_pictures", "nobody_aiming")
                    and 0 <= start - memory[0] <= 10 and memory[0] >= self.floor
                    and not any(p["shirt"] not in (None, memory[2]) and p["aim"]
                                for _,_,people in rows for p in people)):
                return dict(result, shirt=memory[2], code="remembered", why="Remembered recent aiming player",
                            sample=None, score=0)
            return dict(result, code=code, why=WHY[code])
        if not ran:
            return nobody("not_run")
        if not rows:
            return nobody("no_pictures")
        if not any(people for _, _, people in rows):
            return nobody("nobody")
        weight, votes, shirts, samples, lined, line_up, latest = Counter(), {}, {}, {}, Counter(), [], {}
        remembered = {}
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
                if p.get("memory"):
                    remembered[p["track"]] = p["memory"] - 1
                weight[p["track"]] += fresh * value
                lined[p["track"]] += fresh * fit
                votes.setdefault(p["track"], []).append(p["vote"])
                if p["look"] is not None:
                    # Prefer the clearest view of the stance over a frame of the player leaving.
                    quality = value * 0.5 ** (abs(start - t) / HALF)
                    if p["track"] not in samples or quality > samples[p["track"]][0]:
                        samples[p["track"]] = (quality, p["look"])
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
                      sample=samples[top][1].round(4).tolist() if top in samples and weight[top] >= SHARE * total else None)
        if not known:
            if weight[top] >= SHARE * total:
                result["lean"] = remembered.get(top)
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
        evidence = [p for t, _, people in rows if abs(t-start) <= .8 for p in people
                    if p["track"] == top and p["shirt"] == best]
        return dict(result, shirt=best, certain=weight[top] >= SHARE*total and any(
            p.get("certain") or p.get("confirmed") for p in evidence),
            score=round(known[best] / total * mean * min(1, len(looks[best]) / 4), 2))
