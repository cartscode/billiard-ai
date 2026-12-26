"""Recognize the bright rack surrounding the ball cluster on the Sharks overhead view."""

import math
from collections import Counter

import cv2
import numpy as np


class RackWatch:
    def __init__(self):
        self.center = None
        self.present = 0
        self.clear = 0
        self.last = None
        self.armed = False
        self.seen = Counter()
        self.recent = {}
        self.duplicates = set()

    def observe(self, people, t):
        colors = Counter(
            p["kit"]
            for p in people
            if p["samples"] >= 3 and p["kit"] not in ("unknown", "other")
        )
        for color, count in colors.items():
            if count > 1:
                self.duplicates.add(color)
            self.recent[color] = t
            self.seen[color] += 1
        for color in list(self.recent):
            if t - self.recent[color] > 45:
                del self.recent[color], self.seen[color]
                self.duplicates.discard(color)

    def colors(self, t):
        return [
            k
            for k, v in self.seen.most_common()
            if v >= 3 and t - self.recent[k] <= 45 and k not in self.duplicates
        ]

    def update(self, frame, dets, t):
        pts = []
        for d in dets:
            if not d["class"][0].isdigit():
                continue
            l, u, r, b = d["bbox"]
            pts.append(((l + r) / 2, (u + b) / 2))
        if self.last is None or t - self.last > 0.65:
            self.clear = self.present = 0
        if self.last is not None and t - self.last > 12:
            self.armed = False
            self.center = None
        if len(pts) < 4:
            self.present = self.clear = 0
            return None
        points = np.array(pts)
        x, y = np.median(points, axis=0)
        if (
            not (0.24 < x < 0.76 and 0.39 < y < 0.61)
            or max(np.linalg.norm((points - [x, y]) * [1, 0.5625], axis=1)) > 0.067
        ):
            self.present = self.clear = 0
            return None
        if self.center and math.dist(self.center, (x, y)) > 0.035:
            self.armed = False
            self.present = self.clear = 0
        self.center = (x, y)
        self.last = t
        h, w = frame.shape[:2]
        cx, cy = round(w * x), round(h * y)
        radius = round(w * 0.055)
        if radius < 12 or cy < radius or cy + radius >= h:
            return None
        region = frame[cy - radius : cy + radius, cx - radius : cx + radius]
        gray = cv2.cvtColor(cv2.resize(region, (128, 128)), cv2.COLOR_BGR2GRAY)
        yy, xx = np.ogrid[-64:64, -64:64]
        ring = gray[(xx / 48) ** 2 + (yy / 34) ** 2 > 1]
        # Require bright straight segments near the balls before accepting clearance.
        bright = (gray > min(215, np.median(ring) + 42)).astype(np.uint8) * 255
        bright[(xx / 39) ** 2 + (yy / 23) ** 2 < 1] = 0
        lines = cv2.HoughLinesP(
            bright, 1, np.pi / 180, 15, minLineLength=22, maxLineGap=6
        )
        rim = lines is not None and ring.std() > 12
        clear = ring.std() < 9 and len(pts) >= 7 and np.ptp(points[:, 0]) > 0.031
        self.present = self.present + 1 if rim else 0
        self.clear = self.clear + 1 if clear else 0
        if not self.armed and self.present >= 2:
            self.armed = True
            return "preparing"
        if self.armed and self.clear >= 3:
            self.armed = False
            self.present = self.clear = 0
            return "lifted"
        return None
