"""Simulated table sources. No camera, video file or neural network is involved.

They feed the same capture loop, tracker, review queue and rules as a real source, so they
prove how the software behaves. They prove nothing about how well a camera sees real balls.
"""

import random
import types

import cv2
import numpy as np

CLEAN = "SIMULATED 1 - break and a clean 9"
DISPUTED = "SIMULATED 2 - disputed shots"
TROUBLE = "SIMULATED 3 - camera cut, replay and unplugged feed"
DOUBTFUL = "SIMULATED 4 - dim light and a ball on the edge"
SLOW = "SIMULATED 5 - computer too slow"

NAMES = [f"{n}_ball" for n in range(1, 10)] + ["cue_ball", "pocket"]
POCKETS = [(x, y) for y in (0.2, 0.8) for x in (0.18, 0.5, 0.82)]
BALL, MOUTH = (0.015, 0.027), (0.035, 0.062)  # box sizes as fractions of the frame
COLORS = {1: (0, 200, 240), 2: (200, 80, 20), 3: (40, 40, 220), 4: (150, 40, 110), 5: (0, 120, 250),
          6: (60, 130, 20), 7: (40, 30, 120), 8: (20, 20, 20), 9: (0, 200, 240)}
CLOTH = (120, 128, 101)  # blue, green, red: as bright as the cloth on the training stills
RACK = {1: (0.64, 0.5), 2: (0.655, 0.485), 3: (0.655, 0.515), 4: (0.67, 0.47), 9: (0.67, 0.5),
        5: (0.67, 0.53), 6: (0.685, 0.485), 7: (0.685, 0.515), 8: (0.7, 0.5)}
SPREAD = {1: (0.35, 0.3), 2: (0.6, 0.35), 3: (0.3, 0.65), 4: (0.42, 0.42), 5: (0.7, 0.5),
          6: (0.38, 0.72), 7: (0.6, 0.72), 8: (0.72, 0.32), 9: (0.7, 0.68)}


class Scene:
    """Ball paths. Each move is (ball, start, end, target); target None takes the ball away."""

    def __init__(self, balls, moves, length, side=(), replay=(), broken=False,
                 dim=False, fps=30):
        self.balls, self.moves, self.length = {0: (0.3, 0.5), **balls}, moves, length
        self.side, self.replay, self.broken = side, replay, broken
        self.dim, self.fps = dim, fps

    def view(self, t):
        return "side" if any(a <= t < b for a, b in self.side) else "top"

    def at(self, t):
        """Positions at t. A replay shows an earlier part of the scene again."""
        for a, b, source in self.replay:
            if a <= t < b:
                t = t - a + source
        now = dict(self.balls)
        for ball, start, end, target in self.moves:
            if t < start:
                continue
            here = now.get(ball) or target
            if target is None:
                now.pop(ball, None)
            elif t >= end:
                now[ball] = target
            else:
                part = (t - start) / (end - start)
                now[ball] = tuple(a + (b - a) * part for a, b in zip(here, target))
        return now


# Breaks with a pot on the 1, then plays the 2 into the 9.
_clean = Scene(
    RACK,
    [(0, 2, 2.6, (0.63, 0.5)), (0, 2.6, 3.4, (0.45, 0.6)), (1, 2.6, 3.6, POCKETS[5]), (1, 3.8, 3.8, None)]
    + [(n, 2.6, 3.8, SPREAD[n]) for n in range(2, 10)]
    + [(0, 8, 8.7, (0.59, 0.37)), (0, 8.7, 9.2, (0.55, 0.45)), (2, 8.7, 9.2, (0.69, 0.66)),
       (9, 9.2, 9.9, POCKETS[5]), (9, 10.1, 10.1, None)],
    15,
)
_lip = (0.8025, 0.7689)  # the 1-ball hangs here: its centre is on the edge of the pocket mouth
_disputed = Scene(
    SPREAD,
    [  # hits the 5 before the 1
        (0, 2, 2.8, (0.68, 0.5)), (0, 2.8, 3.2, (0.62, 0.55)), (5, 2.8, 3.4, (0.74, 0.52)),
        # the 1 rolls to the pocket and stops on the lip
        (0, 7, 8, (0.37, 0.32)), (0, 8, 8.4, (0.4, 0.36)), (1, 8, 9.4, _lip),
        # the 1 drops and the cue ball follows it
        (0, 13, 14, (0.79, 0.75)), (1, 14, 14.2, POCKETS[5]), (1, 14.4, 14.4, None),
        (0, 14, 14.4, POCKETS[5]), (0, 14.6, 14.6, None), (0, 18, 18, (0.3, 0.5)),
        # the 9 touches the inside of the pocket and rolls back out
        (0, 21, 21.7, (0.59, 0.37)), (2, 21.7, 22.2, (0.69, 0.66)), (9, 22.2, 22.7, POCKETS[5]),
        (9, 22.8, 23.2, (0.76, 0.7)),
        # an arm hides the 3 in the middle of the table for three seconds
        (3, 24, 24, None), (3, 27, 27, (0.3, 0.65)),
    ],
    31,
)
_trouble = Scene(
    SPREAD,
    [(0, 2, 2.6, (0.36, 0.32)), (0, 2.6, 3, (0.4, 0.4)), (1, 2.6, 3.2, POCKETS[0]), (1, 3.4, 3.4, None),
     # the next shot starts just before the director cuts to the other camera
     (0, 7.6, 8.6, (0.59, 0.37)), (2, 8.6, 9.2, (0.5, 0.3))],
    20,
    side=[(8, 11)],
    replay=[(11, 17, 1)],
    broken=True,
)
_doubtful = Scene(
    SPREAD,
    [  # the 6 stops where the camera cannot tell the lip from the drop
        (0, 2, 2.8, (0.36, 0.32)), (0, 2.8, 3.2, (0.42, 0.36)), (1, 2.8, 3.6, (0.5, 0.45)),
        (6, 3.2, 4.4, (0.19, 0.7823)),
        # then a yellow ball drops, and it is too dark to say which one
        (0, 9, 9.6, (0.49, 0.44)), (0, 9.6, 10, (0.45, 0.5)), (1, 9.6, 10.2, (0.6, 0.6)),
        (9, 10.2, 10.9, POCKETS[5]), (9, 11.1, 11.1, None),
    ],
    15,
    dim=True,
)
# The clean rack again, four seconds later, at three pictures a second.
_slow = Scene(RACK, [(n, a + 4, b + 4, to) for n, a, b, to in _clean.moves], 20, fps=3)
SCENES = {CLEAN: _clean, DISPUTED: _disputed, TROUBLE: _trouble, DOUBTFUL: _doubtful, SLOW: _slow}


class Source:
    """Stands in for both a video file and the ball detector, so the two always agree."""

    device = "cpu"
    names = dict(enumerate(NAMES))

    def __init__(self, name, start=0):
        self.scene, self.start, self.now = SCENES[name], start, start
        self.fps = self.scene.fps
        self.rng = random.Random(name)

    def sample(self, t):
        self.now = t + self.start
        if self.now >= self.scene.length:
            if self.scene.broken:
                raise ConnectionError("Simulated camera unplugged")
            raise EOFError("Recording ended")
        return round(t * self.fps), t, self.picture()

    def close(self):
        pass

    def predict(self, frame, conf=None):
        rows = [(NAMES.index("pocket"), x, y, *MOUTH) for x, y in POCKETS]
        for ball, (x, y) in self.scene.at(self.now).items():
            # Real boxes move by about a pixel even when the ball is still.
            x, y = x + self.rng.gauss(0, 1) / 1920, y + self.rng.gauss(0, 1) / 1080
            rows.append((NAMES.index("cue_ball") if ball == 0 else ball - 1, x, y, *BALL))
        a = np.array(rows, float)
        box = np.column_stack((a[:, 1:3] - a[:, 3:5] / 2, a[:, 1:3] + a[:, 3:5] / 2))
        return types.SimpleNamespace(
            unsure={"1_ball": "dim", "9_ball": "dim"} if self.scene.dim else {},
            boxes=types.SimpleNamespace(xyxyn=box, conf=np.full(len(a), 0.9), cls=a[:, 0].astype(int))
        )

    def picture(self):
        h, w = 1080, 1920
        frame = np.full((h, w, 3), 30, np.uint8)
        put = lambda text, x, y, size=1.6: cv2.putText(
            frame, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, (90, 200, 255), 3, cv2.LINE_AA)
        if self.scene.view(self.now) == "side":
            cv2.fillConvexPoly(frame, np.int32([(760, 260), (1160, 260), (1300, 900), (620, 900)]), CLOTH)
            put("SIMULATED - other camera", 560, 120)
            return frame
        cv2.rectangle(frame, (300, 170), (1620, 910), (40, 60, 90), -1)
        cv2.rectangle(frame, (340, 210), (1580, 870), CLOTH, -1)
        for x, y in POCKETS:
            cv2.ellipse(frame, (int(x * w), int(y * h)), (34, 34), 0, 0, 360, (10, 10, 10), -1)
        for ball, (x, y) in self.scene.at(self.now).items():
            spot = int(x * w), int(y * h)
            cv2.circle(frame, spot, 15, COLORS.get(ball, (245, 245, 245)), -1, cv2.LINE_AA)
            if ball == 9:
                cv2.circle(frame, spot, 15, (245, 245, 245), 4, cv2.LINE_AA)
            if ball:
                cv2.putText(frame, str(ball), (spot[0] - 8, spot[1] + 8), 0, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
        if self.scene.dim:
            frame = (frame * 0.6).astype(np.uint8)
        put("SIMULATED - not a real match", 560, 120)
        return frame
