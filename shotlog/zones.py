"""Parts of the picture that do not count: LED walls, monitors, scoreboards, posters, mirrors, seats of the audience.

The operator draws or accepts them. The logger only proposes. They are kept per camera and view, with the place of
the table at that time, so a camera that was moved is noticed.
"""

import json
import math
import threading

import cv2
import numpy as np

KINDS = ("screen", "poster", "mirror", "audience", "other")
MOST = 12
MOVED = 0.02  # a pocket may sit this far from where it was, in picture widths
SMALL = (160, 90)


def clean(rows):
    """[{kind, points: [[x, y], ...]}] with points as parts of the picture, or a refusal in words."""
    if not isinstance(rows, list) or len(rows) > MOST:
        raise ValueError(f"Send up to {MOST} areas")
    out = []
    for r in rows:
        points = r.get("points") if isinstance(r, dict) else None
        if not isinstance(points, list) or not 3 <= len(points) <= 12 or r.get("kind") not in KINDS or not all(
                isinstance(p, list) and len(p) == 2 and all(type(v) in (int, float) and 0 <= v <= 1 for v in p) for p in points):
            raise ValueError("An area needs a kind and 3 to 12 corners inside the picture")
        if cv2.contourArea(np.float32(points)) < 0.0005:
            raise ValueError("That area is too small")
        out.append(dict(kind=r["kind"], points=[[round(float(v), 4) for v in p] for p in points]))
    return out


def inside(points, x, y):
    return cv2.pointPolygonTest(np.float32(points), (float(x), float(y)), False) >= 0


class Areas:
    """The areas of one view, ready to be asked."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.mask = None
        if self.rows:
            self.mask = np.zeros((SMALL[1] * 2, SMALL[0] * 2), np.uint8)
            for r in self.rows:
                cv2.fillPoly(self.mask, [np.int32(np.float32(r["points"]) * (SMALL[0] * 2, SMALL[1] * 2))], 1)

    def share(self, box):
        """How much of a box (parts of the picture) lies in an area, 0 to 1."""
        if self.mask is None:
            return 0.0
        h, w = self.mask.shape
        l, t, r, b = (max(0, min(1, v)) for v in box)
        part = self.mask[int(t * h) : max(int(t * h) + 1, math.ceil(b * h)), int(l * w) : max(int(l * w) + 1, math.ceil(r * w))]
        return float(part.mean()) if part.size else 0.0

    def outside(self, box):
        """For balls: is the middle of this box on the real table?"""
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return not any(inside(r["points"], x, y) for r in self.rows)


class Zones:
    """The file with all areas: {camera and view: {version, rows, table}}."""

    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        try:
            self.all = json.loads(file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            self.all = {}

    @staticmethod
    def key(source, layout, view, shape):
        return f"{source}|{layout}|{view}|{shape[1]}x{shape[0]}"

    def get(self, key):
        return self.all.get(key) or dict(version=0, rows=[], table=None)

    def put(self, key, rows, table):
        with self.lock:
            now = dict(version=self.get(key)["version"] + 1, rows=clean(rows), table=table if table and len(table) == 6 else None)
            self.all[key] = now
            part = self.file.with_suffix(".tmp")
            self.file.parent.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps(self.all), encoding="utf8")
            part.replace(self.file)
        return now


def moved(before, now):
    """Did the camera move or zoom since the areas were drawn? None: cannot tell."""
    if not before or not now or len(now) != 6:
        return None
    return sum(any(math.dist(a, b) <= MOVED for b in now) for a in before) < 4


class Screens:
    """Looks for screens and posters in the preview. It only proposes; people and the table are left out."""

    EVERY, LOOKS, STILL_S = 0.25, 16, 20.0

    def __init__(self):
        self.last, self.n, self.sum, self.square, self.count = -math.inf, 0, 0, 0, 0
        self.stand = {}  # person -> (since when, middle): a person who never moves at all is a picture
        self.found = []

    def update(self, frame, t, people, table):
        """people: [(track, box in parts)]. table: the six pockets in parts, or []."""
        for k, box in people:
            middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            since, where = self.stand.get(k, (t, middle))
            self.stand[k] = (since, where) if math.dist(middle, where) < 0.0025 else (t, middle)
        self.stand = {k: v for k, v in self.stand.items() if k in dict(people)}
        if t - self.last < self.EVERY:
            return
        self.last = t
        value = cv2.cvtColor(cv2.resize(frame, SMALL, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)[:, :, 2].astype(np.float32)
        free = np.ones_like(value)
        for _, (l, u, r, b) in people:
            free[max(0, int((u - 0.02) * SMALL[1])) : int((b + 0.03) * SMALL[1]), max(0, int((l - 0.02) * SMALL[0])) : int((r + 0.03) * SMALL[0])] = 0
        self.n += 1
        self.count = self.count + free
        self.sum, self.square = self.sum + value * free, self.square + value * value * free
        posters = [dict(kind="poster", why="A person in it has not moved at all", points=corners(box)) for k, box in people if t - self.stand[k][0] >= self.STILL_S]
        self.found = posters + (self.shapes(table) if self.n >= self.LOOKS else [])

    def shapes(self, table):
        mean = self.sum / np.maximum(self.count, 1)
        change = np.sqrt(np.maximum(self.square / np.maximum(self.count, 1) - mean**2, 0))
        hot = ((mean > 110) & (change > 12) | (change > 28)) & (self.count >= self.LOOKS / 2)
        if len(table) == 6:
            hull = cv2.convexHull(np.float32(table))[:, 0]
            wide = (hull - hull.mean(0)) * 1.12 + hull.mean(0)
            cv2.fillPoly(hot := hot.astype(np.uint8), [np.int32(wide * SMALL)], 0)
        hot = cv2.morphologyEx(np.uint8(hot), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        hot = cv2.morphologyEx(hot, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        out = []
        for shape in cv2.findContours(hot, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            around = cv2.minAreaRect(shape)
            if cv2.contourArea(shape) >= 0.006 * SMALL[0] * SMALL[1] and cv2.contourArea(shape) >= 0.7 * around[1][0] * around[1][1]:
                points = np.clip((cv2.boxPoints(around) + (0.5, 0.5)) / SMALL, 0, 1)
                out.append(dict(kind="screen", why="Bright, changing and with straight edges", points=[[round(float(v), 4) for v in p] for p in points]))
        return out[:4]


def corners(box):
    l, t, r, b = (round(max(0.0, min(1.0, v)), 4) for v in box)
    return [[l, t], [r, t], [r, b], [l, b]]
