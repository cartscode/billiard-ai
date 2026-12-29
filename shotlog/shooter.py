"""Decide who took a shot: the one player in a known shirt who was aiming just before the cue ball moved.

When the pictures do not show that clearly, the answer is nobody, with the reason.
"""

import threading
from collections import deque

from scripts.player_tracks import overlap
from shotlog.shirts import look

WINDOW = 1.6  # seconds before the shot that count
SHARE = 0.75  # the shooter needs this part of all aiming evidence
FOLLOW = 0.15  # seconds between two samples of a person being taught


def find_people(frame, t, stance, device, general, tuning):
    """The trained posture model, and a general person detector for people it does not know."""
    people = []
    for l, u, x, y, conf, kind in stance.predict(frame, device=device, verbose=False, imgsz=640)[0].boxes.data.tolist():
        if int(kind) != 2 and x - l >= 10 and y - u >= 20:  # 2: staff
            people.append(dict(box=list(map(round, (l, u, x, y))), aim=conf if int(kind) == 1 else 0.0))
    if general:
        found = general.predict(frame, classes=[0], device=device, conf=0.4, verbose=False, imgsz=640)[0]
        for box in found.boxes.xyxy.tolist():
            box = list(map(round, box))
            if box[2] - box[0] >= 12 and box[3] - box[1] >= 22 and all(overlap(box, p["box"])[1] < 0.55 for p in people):
                people.append(dict(box=box, aim=0.0))
    return people


class Shooter:
    def __init__(self, shirts, finder=find_people, names=()):
        self.shirts, self.finder, self.names = shirts, finder, names
        self.reader = shirts
        self.people, self.frame, self.following = [], None, {}
        self.seen = deque(maxlen=120)  # (time, [(shirt or None, shirt vote, aiming score)])
        self.lock = threading.Lock()
        self.learned = lambda done: None  # told after every sample

    def __call__(self, frame, stance, tracks, t, device, general, tuning):
        """Takes the place of arena_capture.classify."""
        found = self.finder(frame, t, stance=stance, device=device, general=general, tuning=tuning)
        for p in found:
            p["kit_scores"] = list(self.reader.votes(frame, p["box"]))
        people = tracks.update(found, t)
        for p in people:
            best = max(range(len(p["kit_scores"])), key=p["kit_scores"].__getitem__)
            sure = best and p["kit_scores"][best] >= tuning["jersey"] and p["samples"] >= 2
            p["shirt"] = best - 1 if sure else None
            p["kit"] = self.names[best - 1] if sure and best <= len(self.names) else "unknown"
        aiming = [(p["shirt"], max(p["kit_scores"][1:], default=0), p["aim"]) for p in people if p["aim"] >= tuning["stance"]]
        with self.lock:
            if self.seen and t < self.seen[-1][0]:
                self.seen.clear()
            self.seen.append((t, len(people), aiming))
            self.people, self.frame = people, frame
            for p in people:
                self.gather(p, frame, t)
        clear = {a[0] for a in aiming}
        only = clear.pop() if len(clear) == 1 else None
        return people, self.names[only] if only is not None and only < len(self.names) else None

    def gather(self, p, frame, t):
        task = self.following.get(p["track"])
        if task and t - task["t"] >= FOLLOW:
            task["t"] = t
            done = self.shirts.teach(task["shirt"], look(frame, p["box"]))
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
            self.following[track] = dict(shirt=shirt, t=self.seen[-1][0])
            self.shirts.teach(shirt, look(self.frame, p["box"]))

    def decide(self, start):
        with self.lock:
            rows = [r for r in self.seen if start - WINDOW <= r[0] <= start + 0.3]
        nobody = lambda why: dict(shirt=None, score=0.0, why=why)
        if not any(count for _, count, _ in rows):
            return nobody("The player camera showed nobody")
        weight, looks = {}, {}
        for t, _, aiming in rows:
            late = 2 if start - t <= 0.7 else 1  # the last moments before the stroke count twice
            for shirt, vote, aim in aiming:
                weight[shirt] = weight.get(shirt, 0) + late * aim * (vote if shirt is not None else 1)
                looks.setdefault(shirt, []).append(vote)
        known = {s: w for s, w in weight.items() if s is not None}
        if not weight:
            return nobody("Nobody was seen aiming")
        if not known:
            return nobody("The shirt of the aiming player was unclear")
        best = max(known, key=known.get)
        share = known[best] / sum(weight.values())
        if share < SHARE:
            return nobody("Two players were aiming" if len(known) > 1 else "The shirt of the aiming player was unclear")
        if len(looks[best]) < 2:
            return nobody("The player was seen aiming only once")
        votes = looks[best]
        return dict(shirt=best, score=round(share * sum(votes) / len(votes) * min(1, len(votes) / 4), 2), why="")
