"""Tell players apart by shirt. No face recognition.

Every reader answers votes(frame, box) -> [not a player, first shirt, second shirt, ...], adding up to 1.
Shirts learns from pictures taken before the match. House uses the trained lime and yellow model.
Named only knows colour names; it is a start until the shirts are taught.
"""

import cv2
import numpy as np

MOST = 24  # samples per shirt
SPREAD, STRANGE = 0.05, 0.40  # how fast a vote falls with distance, and where a shirt counts as unknown
HOUSE = ("lime", "yellow")


def torso(frame, box):
    l, t, r, b = box
    w, h = r - l, b - t
    part = frame[max(0, t + h * 16 // 100) : t + h * 52 // 100, max(0, l + w * 22 // 100) : l + w * 78 // 100]
    return cv2.resize(part, (24, 24), interpolation=cv2.INTER_AREA) if part.size else np.zeros((24, 24, 3), np.uint8)


def spread(values, bins, wrap):
    """Each value votes for its two nearest bins, so a small shift in light changes the result only a little."""
    low = np.floor(values).astype(int)
    part = values - low
    place = (lambda k: k % bins) if wrap else (lambda k: np.clip(k, 0, bins - 1))
    return np.stack([place(low), place(low + 1)]), np.stack([1 - part, part])


def look(frame, box):
    """What a shirt looks like: twelve hues, each dark or bright, and three shades: black, grey, white."""
    hue, sat, val = cv2.split(cv2.cvtColor(torso(frame, box), cv2.COLOR_BGR2HSV).astype(np.float32))
    colored = np.clip((sat - 45) / 40, 0, 1) * np.clip((val - 25) / 25, 0, 1)
    hues, share = spread(hue.ravel() / 15, 12, True)
    bright = np.clip((val.ravel() - 60) / 80, 0, 1)
    shades, part = spread(np.clip(np.log2(np.maximum(val.ravel(), 1) / 24) / 1.5, 0, 2), 3, False)
    out = np.zeros(27)
    for k in (0, 1):
        for half, weight in ((0, 1 - bright), (12, bright)):
            np.add.at(out, hues[k] + half, share[k] * weight * colored.ravel())
        np.add.at(out, shades[k] + 24, part[k] * (1 - colored.ravel()))
    return np.sqrt(out / out.sum())


def groups(names):
    """Players with the same shirt name share one shirt. A player without a name has their own."""
    keys = [" ".join(str(n).lower().split()) or i for i, n in enumerate(names)]
    order = list(dict.fromkeys(keys))
    return [order.index(k) for k in keys]


class Shirts:
    def __init__(self, count=0):
        self.rows, self.count = {}, count  # shirt number, or None for somebody who does not play -> samples

    def teach(self, shirt, row):
        rows = self.rows.setdefault(shirt, [])
        if len(rows) < MOST:
            rows.append(np.asarray(row, float))
        if shirt is not None:
            self.count = max(self.count, shirt + 1)
        return len(rows) >= MOST

    def forget(self, shirt):
        self.rows.pop(shirt, None)

    def counts(self):
        return [len(self.rows.get(i, ())) for i in range(self.count)]

    def ready(self):
        return self.count > 1 and min(self.counts()) >= 5

    @staticmethod
    def distance(rows, row):
        """Hellinger distance to the three nearest samples: 0 is the same shirt, 1 has no colour in common."""
        near = np.sort(np.linalg.norm(np.stack(rows) - row, axis=1))[:3]
        return float(near.mean() / np.sqrt(2))

    def of(self, row):
        far = [self.distance(self.rows[k], row) if self.rows.get(k) else np.inf for k in (None, *range(self.count))]
        far[0] = min(far[0], STRANGE)
        votes = np.exp(-(np.array(far) - min(far)) / SPREAD)
        return (votes / votes.sum()).tolist()

    def votes(self, frame, box):
        return self.of(look(frame, box))

    def closest(self):
        """The first two shirts that look too much alike, or None."""
        for a in range(self.count):
            for b in range(a + 1, self.count):
                if self.rows.get(a) and self.rows.get(b):
                    middle = np.median([self.distance(self.rows[b], row) for row in self.rows[a]])
                    if middle < 0.2:
                        return a, b
        return None

    def dump(self):
        return dict(count=self.count, rows=[[k, np.round(v, 4).tolist()] for k, v in self.rows.items()])

    @classmethod
    def load(cls, data):
        shirts = cls(data["count"])
        shirts.rows = {k: [np.array(r) for r in v] for k, v in data["rows"]}
        return shirts


class House:
    """The trained lime and yellow classifier of the Sharks tables."""

    def __init__(self, names):
        from scripts.fit_jerseys import Jerseys

        self.net, self.order = Jerseys(), [0] + [1 + HOUSE.index(n) for n in names]

    def of(self, row):
        return self.net.predict(row)[self.order].tolist()

    def votes(self, frame, box):
        from scripts.arena_forest import features

        return self.of(features(frame, box))


class Named:
    def __init__(self, names):
        self.names = names

    def votes(self, frame, box):
        from arena_capture import shirt

        seen = [n == (color := shirt(frame, box)) and color != "unknown" for n in self.names]
        return [float(not any(seen))] + [float(s) for s in seen]


def reader(names, shirts):
    """The best available reader for these shirts, and what to call it."""
    if shirts.ready():
        return shirts, "taught"
    if names and set(names) <= set(HOUSE):
        return House(names), "house"
    return Named(names), "colour name"
