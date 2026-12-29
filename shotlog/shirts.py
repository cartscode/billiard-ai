"""Tell players apart by shirt. No face recognition.

Every reader answers votes(frame, box) -> [not a player, first shirt, second shirt, ...], adding up to 1.
Shirts learns from pictures taken before the match. House uses the trained lime and yellow model.
Named only knows colour names; it is a start until the shirts are taught.
"""

import cv2
import numpy as np

MOST, PLACES = 24, 4  # samples per shirt in one place, and places per shirt
FIX = "fix:"  # the place name of a sample that comes from a correction
SPREAD, STRANGE = 0.05, 0.40  # how fast a vote falls with distance, and where a shirt counts as unknown
HOUSE = ("lime", "yellow")


# The part of a person's box that shows the shirt: left, top, right, bottom. From above it is the middle.
CHEST = {"side": (0.22, 0.16, 0.78, 0.52), "overhead": (0.25, 0.25, 0.75, 0.75), "marked": (0, 0, 1, 1)}


def chest(box, view="side"):
    l, t, r, b = box
    a, c, d, e = CHEST.get(view, CHEST["side"])
    w, h = r - l, b - t
    return slice(max(0, int(t + h * c)), max(0, int(t + h * e))), slice(max(0, int(l + w * a)), max(0, int(l + w * d)))


def cut(frame, box, view="side"):
    return frame[chest(box, view)]


def torso(frame, box, view="side"):
    part = cut(frame, box, view)
    return cv2.resize(part, (24, 24), interpolation=cv2.INTER_AREA) if part.size else np.zeros((24, 24, 3), np.uint8)


def free(part, keep, rows, columns):
    """Which pixels belong to no screen, cloth or other person, 0 to 1 in 24 x 24. keep: see Shooter.keeper, or None for all."""
    if keep is None or not part.size:
        return np.ones((24, 24), np.float32)
    return cv2.resize(np.float32(keep(part, rows, columns)), (24, 24), interpolation=cv2.INTER_AREA)


def usable(frame, box, view="side", keep=None):
    """Why this shirt picture proves nothing, or an empty text."""
    part = cut(frame, box, view)
    if min(part.shape[:2]) < 8:
        return "too small"
    if free(part, keep, *chest(box, view)).mean() < 0.35:
        return "covered"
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


def look(frame, box, view="side", keep=None):
    """What a shirt looks like: twelve hues, each dark or bright, and three shades: black, grey, white."""
    clean = free(cut(frame, box, view), keep, *chest(box, view)).ravel() + 1e-6
    hue, sat, val = cv2.split(cv2.cvtColor(torso(frame, box, view), cv2.COLOR_BGR2HSV).astype(np.float32))
    colored = np.clip((sat - 45) / 40, 0, 1) * np.clip((val - 25) / 25, 0, 1)
    hues, share = spread(hue.ravel() / 15, 12, True)
    bright = np.clip((val.ravel() - 60) / 80, 0, 1)
    shades, part = spread(np.clip(np.log2(np.maximum(val.ravel(), 1) / 24) / 1.5, 0, 2), 3, False)
    out = np.zeros(27)
    for k in (0, 1):
        for half, weight in ((0, 1 - bright), (12, bright)):
            np.add.at(out, hues[k] + half, share[k] * weight * colored.ravel() * clean)
        np.add.at(out, shades[k] + 24, part[k] * (1 - colored.ravel()) * clean)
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
        self.view = self.taught = view  # the camera layout now, and the one the samples come from
        self.whose, self.away = [], set()  # for every sample of a non-player: who it was. And who of them is in view, and left out by name
        self.alone = False  # the operator said that no referee is in view

    def known(self):
        """The samples to compare with. A non-player who is followed and left out raises no doubt about others in that colour."""
        if None not in self.rows or not self.away:
            return self.rows
        whose = self.whose + [None] * len(self.rows[None])
        return self.rows | {None: [r for r, w in zip(self.rows[None], whose) if w not in self.away]}

    def teach(self, shirt, row, place="", who=None):
        """Add one sample. True when this place has enough; another place adds more."""
        if self.taught != self.view:  # a shirt looks different from another angle
            self.rows, self.spots, self.whose, self.taught = {}, {}, [], self.view
        rows, spots = self.rows.setdefault(shirt, []), self.spots.setdefault(shirt, [])
        places = {p for p in spots if not str(p).startswith(FIX)}
        if spots.count(place) < MOST and (place in spots or len(places) < PLACES * (1 + (shirt is None))):  # there can be more than one referee
            if shirt is None:
                self.whose += [None] * (len(rows) - len(self.whose)) + [who]
            rows.append(np.asarray(row, float))
            spots.append(place)
        if shirt is not None:
            self.count = max(self.count, shirt + 1)
        return spots.count(place) >= MOST or place not in spots

    def add(self, uid, shirt, row):
        """A shirt from a shot that the operator corrected. It can be taken back by its name."""
        rows, spots = self.rows.setdefault(shirt, []), self.spots.setdefault(shirt, [])
        if FIX + uid not in spots and sum(str(p).startswith(FIX) for p in spots) < MOST:
            rows.append(np.asarray(row, float))
            spots.append(FIX + uid)

    def withdraw(self, uid):
        for shirt, spots in self.spots.items():
            if FIX + uid in spots:
                k = spots.index(FIX + uid)
                del spots[k], self.rows[shirt][k]

    def fits(self, shirt, row):
        """Is this the shirt of that player, and not somebody else's? None: there is nothing to compare it with."""
        known = self.known()
        far = lambda k: self.distance(known[k], row) if known.get(k) else None
        own, others = far(shirt), [d for k in known if k != shirt and (d := far(k)) is not None]
        if own is None:
            return False if others and min(others) < 0.3 else None
        return own < STRANGE and all(own < d - 0.05 for d in others)

    def forget(self, shirt):
        self.rows.pop(shirt, None)
        self.spots.pop(shirt, None)
        self.whose = [] if shirt is None else self.whose

    def places(self):
        return [len({p for p in self.spots.get(i, ()) if not str(p).startswith(FIX)}) for i in range(self.count)]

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
        if self.ready() and not self.rows.get(None) and not self.alone:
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
        rows = self.known() | instead
        far = [self.distance(rows[k], row) if rows.get(k) else np.inf for k in (None, *range(self.count))]
        far[0] = min(far[0], STRANGE)
        votes = np.exp(-(np.array(far) - min(far)) / SPREAD)
        return (votes / votes.sum()).tolist()

    def votes(self, frame, box, keep=None):
        whole = self.of(look(frame, box, self.view, keep)) if usable(frame, box, self.view, keep) not in ("too small", "covered") else [1.0] + [0.0] * self.count
        return whole if max(whole[1:], default=0) >= 0.65 or whole[0] > 0.9 and self.staff(frame, box, keep) else self.pieces(frame, box, keep) or whole

    def staff(self, frame, box, keep):
        """The whole shirt is one that was taught as "not a player": then small coloured spots prove nothing."""
        rows = self.known().get(None)
        return bool(rows) and self.distance(rows, look(frame, box, self.view, keep)) < 0.3

    def pieces(self, frame, box, keep=None):
        """A sleeve, a shoulder or half a back: small squares that each look like one taught shirt. Nothing when two shirts are possible."""
        l, t, r, b = box
        if self.view not in ("overhead",):
            b = t + 0.62 * (b - t)  # not the trousers
        wide, high = (r - l) / 4, (b - t) / 4
        if min(wide, high) < 8:
            return None
        found = [0] * (self.count + 1)
        for k in range(16):
            x, y = l + wide * (k % 4), t + high * (k // 4)
            square = [x, y, x + wide, y + high]
            if not usable(frame, square, "marked", keep):
                votes = self.of(look(frame, square, "marked", keep))
                best = int(np.argmax(votes))
                found[best] += votes[best] >= 0.9
        best = max(range(1, self.count + 1), key=found.__getitem__, default=0)
        others = max([n for i, n in enumerate(found) if i not in (0, best)], default=0)
        if not best or found[best] < 2 or found[best] < 3 * others:
            return None
        sure = min(0.85, 0.63 + 0.03 * found[best])  # more squares, more certain, but never as certain as a whole shirt
        return [1 - sure] + [sure * (i == best) for i in range(1, self.count + 1)]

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
        return dict(count=self.count, view=self.taught, alone=self.alone, spots=[[k, v] for k, v in self.spots.items()],
                    rows=[[k, np.round(v, 4).tolist()] for k, v in self.rows.items()])

    @classmethod
    def load(cls, data):
        shirts = cls(data["count"], data.get("view", "two"))
        shirts.spots = {k: list(v) for k, v in data.get("spots", [[k, [""] * len(v)] for k, v in data["rows"]])}
        shirts.rows = {k: [np.array(r) for r in v] for k, v in data["rows"]}
        shirts.alone = bool(data.get("alone"))
        return shirts


class House:
    """The trained lime and yellow classifier of the Sharks tables."""

    def __init__(self, names):
        from scripts.fit_jerseys import Jerseys

        self.net, self.order = Jerseys(), [0] + [1 + HOUSE.index(n) for n in names]

    def of(self, row):
        return self.net.predict(row)[self.order].tolist()

    def votes(self, frame, box, keep=None):
        from scripts.arena_forest import features

        if usable(frame, box, "side", keep) or keep is not None and free(cut(frame, box), keep, *chest(box)).mean() < 0.9:
            return [1.0] + [0.0] * (len(self.order) - 1)  # it was not trained with parts of a shirt

        return self.of(features(frame, box))


HUES = dict(red=0, orange=14, yellow=27, lime=40, green=65, blue=108, purple=138, pink=163)  # OpenCV hue, 0 to 180
SHADES = dict(black=(0, 48), gray=(48, 135), white=(135, 256))


class Named:
    """Only the colour names of the players are compared, so each picture asks "which of these shirts", not "what colour"."""

    def __init__(self, names, view="side"):
        self.names, self.view = ["gray" if n == "grey" else n for n in names], view

    def votes(self, frame, box, keep=None):
        hue, sat, val = cv2.split(cv2.cvtColor(torso(frame, box, self.view), cv2.COLOR_BGR2HSV).astype(np.float32))
        clean = free(cut(frame, box, self.view), keep, *chest(box, self.view))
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
            share.append(float((fits * clean).mean() / max(0.35, clean.mean())))
        best = int(np.argmax(share)) if share else 0
        clear = share and share[best] >= 0.35 and share[best] >= 2 * max([s for i, s in enumerate(share) if i != best], default=0)
        return [0.0 if clear else 1.0] + [float(bool(clear) and i == best) for i in range(len(share))]


class Both:
    """Colour names first. Where they do not help, the few shirts that corrections have shown so far."""

    def __init__(self, first, shirts):
        self.first, self.shirts = first, shirts

    def votes(self, frame, box, keep=None):
        votes = self.first.votes(frame, box, keep)
        return votes if max(votes[1:], default=0) >= 0.65 else self.shirts.votes(frame, box, keep)


def reader(names, shirts):
    """The best available reader for these shirts, and what to call it."""
    if shirts.ready():
        return shirts, "taught"
    if shirts.count > 1 and shirts.taught == shirts.view and min(shirts.counts()) >= 1 and sum(shirts.counts()) >= 3:
        return Both(Named(names, shirts.view), shirts), "colour name"
    if names and set(names) <= set(HOUSE) and shirts.view != "overhead":  # trained on the side camera, with its positions
        return House(names), "house"
    return Named(names, shirts.view), "colour name"
