"""A practice table with two players and an official, drawn by the computer. No camera, video or neural network.

It proves how the logger behaves, not how well a camera sees real people.
"""

import random

import cv2
import numpy as np

import simulation
from simulation import POCKETS, RACK, SPREAD, Scene

NAME = "practice"
SHIRTS = [(45, 45, 205), (205, 95, 35)]  # red and blue, as blue-green-red
SIZE = (1280, 720)
SPOTS = {0: 200, 1: 560, None: 980}  # where each person stands


class Practice(Scene):
    """aims: (player, from, to), the time that somebody is down on a shot."""

    def __init__(self, moves, length, aims):
        super().__init__(RACK, moves, length)
        self.aims = aims

    def aiming(self, player, t):
        return any(p == player and a <= t < b for p, a, b in self.aims)

    @staticmethod
    def who(box):
        return next(p for p, x in SPOTS.items() if abs((box[0] + box[2]) / 2 - x) < 100)


SCENE = Practice(
    [(0, 2, 2.6, (0.63, 0.5)), (0, 2.6, 3.4, (0.45, 0.6)), (1, 2.6, 3.6, POCKETS[5]), (1, 3.8, 3.8, None)]
    + [(n, 2.6, 3.8, SPREAD[n]) for n in range(2, 10)]
    + [  # Ana misses the 2, Ben pots it, somebody misses the 3, then Ana plays the 3 into the 9
        (0, 8, 8.7, (0.585, 0.385)), (2, 8.7, 9.3, (0.66, 0.45)), (0, 8.7, 9.2, (0.55, 0.45)),
        (0, 14, 14.5, (0.645, 0.45)), (2, 14.5, 15.3, POCKETS[5]), (2, 15.5, 15.5, None), (0, 14.5, 15, (0.6, 0.55)),
        (0, 20, 20.8, (0.32, 0.64)), (3, 20.8, 21.4, (0.25, 0.5)), (0, 20.8, 21.3, (0.36, 0.6)),
        (0, 26, 26.6, (0.265, 0.51)), (3, 26.6, 27.4, (0.68, 0.66)), (0, 26.6, 27, (0.3, 0.5)),
        (9, 27.4, 28, POCKETS[5]), (9, 28.2, 28.2, None),
    ],
    32,
    [(0, 0.3, 2.3), (0, 6.2, 8.3), (1, 12, 14.3), (0, 18.5, 20.2), (1, 18.3, 20.3), (0, 24, 26.3)],
)


class Table(simulation.Source):
    """The table camera, and the ball detector that goes with it."""

    def __init__(self):
        self.scene, self.start, self.now, self.fps = SCENE, 0, 0, SCENE.fps
        self.rng = random.Random(NAME)


class People:
    """The player camera, and the person detector that goes with it."""

    fps = SCENE.fps

    def __init__(self):
        self.rng = np.random.default_rng(5)
        self.back = cv2.GaussianBlur(self.rng.integers(25, 60, (SIZE[1], SIZE[0], 3), np.uint8), (0, 0), 9)

    def close(self):
        pass

    def boxes(self, t):
        for player, x in SPOTS.items():
            low = SCENE.aiming(player, t)
            yield player, low, [x - 75, 330 if low else 210, x + 75, 640]

    def sample(self, t):
        frame = self.back.copy()
        for player, low, (l, u, r, b) in self.boxes(t):
            h, shirt = b - u, (25, 25, 25) if player is None else SHIRTS[player]
            cv2.rectangle(frame, (l + 25, u + h // 2), (r - 25, b), (62, 52, 48), -1)
            cv2.rectangle(frame, (l + 8, u + h // 7), (r - 8, u + h * 11 // 20), shirt, -1)
            cv2.circle(frame, ((l + r) // 2, u + h // 12), h // 11, (125, 155, 195), -1, cv2.LINE_AA)
            if low:
                cv2.line(frame, (r - 20, u + h // 3), (r + 60, u + h // 5), (120, 170, 210), 7, cv2.LINE_AA)
        light = 0.92 + 0.08 * np.sin(t)
        frame = np.clip(frame * light + self.rng.normal(0, 3, (1, SIZE[0], 1)), 0, 255).astype(np.uint8)
        cv2.putText(frame, "PRACTICE - not a real match", (380, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (90, 200, 255), 2, cv2.LINE_AA)
        return round(t * self.fps), t, frame

    def find(self, frame, t, **_):
        shake = lambda v: int(v + self.rng.integers(-2, 3))
        return [dict(box=[shake(v) for v in box], aim=0.9 if low else 0.05) for _, low, box in self.boxes(t)]


def feeds():
    table, people = Table(), People()
    return dict(feeds=[table, people], simulation=table), people.find
