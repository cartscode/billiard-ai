"""Tell players apart by shirt. No face recognition.

Every reader answers votes(frame, box) -> [not a player, first shirt, second shirt, ...], adding up to 1.
Shirts learns from pictures taken before the match. House uses the trained lime and yellow model.
Named only knows colour names; it is a start until the shirts are taught.
"""

import cv2
import numpy as np

MOST, PLACES = 24, 4  # samples per shirt in one place, and places per shirt
SPREAD, STRANGE = 0.05, 0.40  # how fast a vote falls with distance, and where a shirt counts as unknown
HOUSE = ("lime", "yellow")


# The part of a person's box that shows the shirt: left, top, right, bottom. From above it is the middle.
CHEST = {"side": (0.22, 0.16, 0.78, 0.52), "overhead": (0.25, 0.25, 0.75, 0.75), "marked": (0, 0, 1, 1)}


def cut(frame, box, view="side"):
    l, t, r, b = box
    a, c, d, e = CHEST.get(view, CHEST["side"])
    w, h = r - l, b - t
    return frame[max(0, int(t + h * c)) : max(0, int(t + h * e)), max(0, int(l + w * a)) : max(0, int(l + w * d))]


def torso(frame, box, view="side"):
    part = cut(frame, box, view)
    return cv2.resize(part, (24, 24), interpolation=cv2.INTER_AREA) if part.size else np.zeros((24, 24, 3), np.uint8)


def usable(frame, box, view="side"):
    """Why this shirt picture proves nothing, or an empty text."""
    part = cut(frame, box, view)
    if min(part.shape[:2]) < 8:
        return "too small"
    gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
    if np.quantile(gray, 0.9) < 14:
        return "too dark"
    if (part.min(2) > 250).mean() > 0.4:
        return "glare"
    return ""


def spread(values, bins, wrap):
    """Each value votes for its two nearest bins, so a small shift in light changes the result only a little."""
    low = np.floor(values).astype(int)
    part = values - low
    place = (lambda k: k % bins) if wrap else (lambda k: np.clip(k, 0, bins - 1))
    return np.stack([place(low), place(low + 1)]), np.stack([1 - part, part])


def look(frame, box, view="side"):
    """What a shirt looks like: twelve hues, each dark or bright, and three shades: black, grey, white."""
    hue, sat, val = cv2.split(cv2.cvtColor(torso(frame, box, view), cv2.COLOR_BGR2HSV).astype(np.float32))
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
    def __init__(self, count=0, view="two"):
        self.rows, self.count = {}, count  # shirt number, or None for somebody who does not play -> samples
        self.spots = {}  # the place each sample was taken
        self.isolated = {}
        self.view = self.taught = view  # the camera layout now, and the one the samples come from

    def teach(self, shirt, row, place=""):
        """Add one sample. True when this place has enough; another place adds more."""
        if self.taught != self.view:  # a shirt looks different from another angle
            self.rows, self.spots, self.taught = {}, {}, self.view
        rows, spots = self.rows.setdefault(shirt, []), self.spots.setdefault(shirt, [])
        # Keep a separate, bounded set of operator-confirmed shooting poses,
        # even when all the setup positions have been filled.
        if str(place).startswith("shot "):
            if any(str(tag).startswith("shot ") and np.array_equal(r, row) for tag, r in zip(spots, rows)):
                return True
            if spots.count(place) >= MOST:
                index = spots.index(place)
                rows.pop(index)
                spots.pop(index)
        positions = {tag for tag in spots if not str(tag).startswith("shot ")}
        if spots.count(place) < MOST and (str(place).startswith("shot ") or place in spots or len(positions) < PLACES):
            rows.append(np.asarray(row, float))
            spots.append(place)
        if shirt is not None:
            self.count = max(self.count, shirt + 1)
        return spots.count(place) >= MOST or place not in spots

    def forget(self, shirt):
        self.rows.pop(shirt, None)
        self.spots.pop(shirt, None)
        self.isolated.pop(shirt, None)

    def move_sample(self, g, index, restore=False):
        rows, spots = self.rows.setdefault(g, []), self.spots.setdefault(g, [])
        held = self.isolated.setdefault(g, [])
        if type(index) is not int or not 0 <= index < len(held if restore else rows):
            raise ValueError("Choose a current sample")
        if restore:
            row, place = held.pop(index)
            rows.append(np.array(row))
            spots.append("verified " + str(place).removeprefix("verified "))
        else:
            held.append([rows.pop(index).tolist(), spots.pop(index)])

    def audit(self):
        """Quarantine only isolated readings that strongly match a different uniform."""
        for g in range(self.count):
            rows = self.rows.get(g, [])
            if len(rows) < 6:
                continue
            bad = []
            for i, row in enumerate(rows):
                if str(self.spots[g][i]).startswith("verified "):
                    continue
                own = self.distance(rows[:i] + rows[i+1:], row)
                rivals = [self.distance(v, row) for k, v in self.rows.items() if k != g and len(v) >= 5]
                if rivals and min(rivals) < .18 and own > min(rivals) + .15:
                    bad.append(i)
            for i in reversed(bad[:min(len(rows)-5, len(rows)//4)]):
                self.move_sample(g, i)

    def places(self):
        return [len(set(self.spots.get(i, ()))) for i in range(self.count)]

    def check(self):
        """A quick test before the match: is every sample recognised by the other samples?"""
        right, warnings = [], []
        for i in range(self.count):
            rows, good = self.rows.get(i, []), 0
            for k, row in enumerate(rows):
                rest = rows[:k] + rows[k + 1 :]
                good += bool(rest) and int(np.argmax(self.of(row, {i: rest}))) == i + 1
            right.append(round(100 * good / len(rows)) if rows else 0)
        if self.closest():
            warnings.append("Two shirts look almost the same. The camera will often leave the player open.")
        elif self.ready() and min(right) < 90:
            warnings.append("Some pictures of a shirt do not fit the others. Forget that shirt and teach it again.")
        if self.ready() and min(self.places()) < 2:
            warnings.append("Each shirt was taught in one place only. Teach it again at the table and further away.")
        if self.ready() and not self.rows.get(None):
            warnings.append("No referee or staff was marked. They can be taken for a player.")
        return dict(ready=self.ready() and min(right) >= 90 and not self.closest(), right=right, warnings=warnings)

    def counts(self):
        return [len(self.rows.get(i, ())) for i in range(self.count)]

    def ready(self):
        return self.count > 1 and self.taught == self.view and min(self.counts()) >= 5

    @staticmethod
    def distance(rows, row):
        """Hellinger distance to the three nearest samples: 0 is the same shirt, 1 has no colour in common."""
        near = np.sort(np.linalg.norm(np.stack(rows) - row, axis=1))[:3]
        return float(near.mean() / np.sqrt(2))

    def of(self, row, instead={}):
        rows = self.rows | instead
        far = [self.distance(rows[k], row) if rows.get(k) else np.inf for k in (None, *range(self.count))]
        far[0] = min(far[0], STRANGE)
        votes = np.exp(-(np.array(far) - min(far)) / SPREAD)
        return (votes / votes.sum()).tolist()

    def votes(self, frame, box):
        return self.of(look(frame, box, self.view))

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
        return dict(count=self.count, view=self.taught, isolated=list(self.isolated.items()), spots=[[k, v] for k, v in self.spots.items()],
                    rows=[[k, np.round(v, 4).tolist()] for k, v in self.rows.items()])

    @classmethod
    def load(cls, data):
        shirts = cls(data["count"], data.get("view", "two"))
        shirts.isolated = dict(data.get("isolated", []))
        shirts.spots = {k: list(v) for k, v in data.get("spots", [[k, [""] * len(v)] for k, v in data["rows"]])}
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


HUES = dict(red=0, orange=14, yellow=27, lime=40, green=65, blue=108, purple=138, pink=163)  # OpenCV hue, 0 to 180
SHADES = dict(black=(0, 48), gray=(48, 135), white=(135, 256))


def jersey_box(frame, box, names):
    """Prefer a broad jersey-colored shoulder/back region over an extended arm."""
    l, u, r, b = box
    part = cut(frame, box, "marked")
    if min(part.shape[:2]) < 32:
        return box, None
    hue, sat, val = cv2.split(cv2.cvtColor(cv2.resize(part, (48, 48)), cv2.COLOR_BGR2HSV))
    hits = []
    for i, name in enumerate(names):
        if name not in HUES or names.count(name) != 1:
            continue
        mask = ((np.abs((hue.astype(int)-HUES[name]+90)%180-90) < 12) & (sat > 75) & (val > 48)).astype('uint8')
        stats = cv2.connectedComponentsWithStats(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3,3), 'uint8')))[2]
        for x,y,w,h,area in stats[1:]:
            if area >= 125 and min(w,h) >= 9 and area > .35*w*h:
                hits.append((int(area), i, [int(l+x*(r-l)/48), int(u+y*(b-u)/48),
                                             int(l+(x+w)*(r-l)/48), int(u+(y+h)*(b-u)/48)]))
    hits.sort(reverse=True)
    if not hits or any(i != hits[0][1] and area*2 >= hits[0][0] for area,i,_ in hits):
        return box, None
    return hits[0][2], hits[0][1]


def referee_uniform(frame, box, view):
    """Dark torso plus a compact white patch outside the chest, consistent with a glove."""
    chest = torso(frame, box, view)
    if (chest.max(2) < 72).mean() < 0.53:
        return False
    part = cut(frame, box, "marked")
    if min(part.shape[:2]) < 32:
        return False
    image = cv2.resize(part, (80, 80))
    mask = ((image.min(2) > 165) & (np.ptp(image, axis=2) < 42)).astype("uint8")
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    return any(13 <= area <= 340 and 0.4 < w / h < 2.5 and area >= 0.4 * w * h
               and (x < 22 or x > 58 or y > 54) and y < 73
               for (_, _, w, h, area), (x, y) in zip(stats[1:], centers[1:]))


class Named:
    """Only the colour names of the players are compared, so each picture asks "which of these shirts", not "what colour"."""

    def __init__(self, names, view="side", secondary=None):
        aliases = {"grey": "gray", "dark gray": "gray", "dark grey": "gray", "lime green": "lime"}
        self.names, self.view = [aliases.get(n, n) for n in names], view
        self.secondary = [aliases.get(n, n) for n in secondary] if secondary else [""] * len(names)

    def votes(self, frame, box):
        hue, sat, val = cv2.split(cv2.cvtColor(torso(frame, box, self.view), cv2.COLOR_BGR2HSV).astype(np.float32))
        colored = (sat > 55) & (val > 28)
        share = []
        for n in self.names:
            if n in HUES:
                off = np.abs((hue - HUES[n] + 90) % 180 - 90)
                rival = [np.abs((hue - HUES[m] + 90) % 180 - 90) for m in self.names if m in HUES and m != n]
                fits = colored & (off < 16)
                for r in rival:
                    fits &= off < r
            else:
                low, high = SHADES.get(n, (0, 0))
                fits = ~colored & (val >= low) & (val < high)
            share.append(float(fits.mean()))
        best = int(np.argmax(share)) if share else 0
        if share and share[best] >= 0.25 and any(self.secondary):
            primary = self.names[best]
            tied = self.names.count(primary) > 1
            full = cv2.resize(cut(frame, box, "marked"), (48, 48))
            h, s, v = cv2.split(cv2.cvtColor(full, cv2.COLOR_BGR2HSV).astype(float))
            for i, accent in enumerate(self.secondary):
                if self.names[i] != primary or not accent:
                    continue
                if accent in HUES:
                    pixels = (s > 70) & (v > 55) & (np.abs((h - HUES[accent] + 90) % 180 - 90) < 10)
                else:
                    low, high = SHADES.get(accent, (0, 0))
                    pixels = (s <= 55) & (v >= low) & (v < high)
                strength = min(1.0, float(pixels.mean()) / 0.06)
                share[i] = share[i] * strength if tied else share[i] + 0.10 * strength
            best = int(np.argmax(share))
        clear = share and share[best] >= 0.35 and share[best] >= 2 * max([s for i, s in enumerate(share) if i != best], default=0)
        return [0.0 if clear else 1.0] + [float(bool(clear) and i == best) for i in range(len(share))]


def reader(names, shirts, secondary=None):
    """The best available reader for these shirts, and what to call it."""
    if shirts.ready():
        return shirts, "taught"
    if names and not any(secondary or []) and set(names) <= set(HOUSE) and shirts.view != "overhead":  # trained on the side camera, with its positions
        return House(names), "house"
    return Named(names, shirts.view, secondary), "colour name"
