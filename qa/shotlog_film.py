"""A drawn film from ONE camera above the table: two racks, two players, a referee, a re-rack by hand.

It proves how the logger behaves. It proves nothing about how well a camera sees real people or balls.
"""

import math
import random
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import simulation
from simulation import NAMES, POCKETS, RACK, SPREAD, Scene

RED, BLUE, BLACK = (45, 45, 205), (205, 95, 35), (25, 25, 25)
FOUR_LEFT = {n: SPREAD[n] for n in (2, 3, 9)}


def rack(start, winner_pot):
    """Moves of one short rack: a break with the 1, a miss on the 2, a pot of the 2 and the 2-3 into the 9."""
    s = start
    return ([(0, s + 2, s + 2.6, (0.63, 0.5)), (0, s + 2.6, s + 3.4, (0.45, 0.6)), (1, s + 2.6, s + 3.6, POCKETS[5]), (1, s + 3.8, s + 3.8, None)]
            + [(n, s + 2.6, s + 3.8, SPREAD[n]) for n in range(2, 10)]
            + [(0, s + 9, s + 9.7, (0.585, 0.385)), (2, s + 9.7, s + 10.3, (0.66, 0.45)), (0, s + 9.7, s + 10.2, (0.55, 0.45)),
               (0, s + 16, s + 16.5, (0.645, 0.45)), (2, s + 16.5, s + 17.3, POCKETS[5]), (2, s + 17.5, s + 17.5, None), (0, s + 16.5, s + 17, (0.6, 0.55)),
               (0, s + 23, s + 23.7, (0.315, 0.645)), (3, s + 23.7, s + 24.5, (0.68, 0.66)), (0, s + 23.7, s + 24.1, (0.36, 0.6)),
               (9, s + 24.5, s + 25.1, POCKETS[5]), (9, s + 25.3, s + 25.3, None)])


SECOND = 44  # the second rack is set up from second 30 to 40
PILE = {n: (0.4 + 0.03 * n, 0.3 + 0.05 * (n % 5)) for n in range(1, 10)}
gather = [(n, 30, 30, PILE[n]) for n in range(1, 10)] + [(n, 34 + n / 9, 35 + n / 9, RACK[n]) for n in range(1, 10)] + [(0, 37, 37, (0.3, 0.5))]


class Film(simulation.Source):
    """Ball positions and people, both drawn into the same picture."""

    FPS = 30
    SCENE = Scene(RACK, rack(0, 0) + gather + rack(SECOND, 0), SECOND + 29)
    # Who stands at the cue ball, from when to when. The other player waits at the short side.
    TURNS = [(0, 0, 3), (0, 6, 10.2), (1, 13, 17), (1, 20, 24.2), (1, SECOND - 2, SECOND + 3), (1, SECOND + 6, SECOND + 10.2),
             (0, SECOND + 13, SECOND + 17), (0, SECOND + 20, SECOND + 24.2)]
    TRUTH = [(1, 1, "Ana", "pot", True), (1, 2, "Ana", "miss", False), (1, 3, "Ben", "pot", False), (1, 4, "Ben", "pot", False),
             (2, 1, "Ben", "pot", True), (2, 2, "Ben", "miss", False), (2, 3, "Ana", "pot", False), (2, 4, "Ana", "pot", False)]
    SCORE = [1, 1]
    now_open = None

    def __init__(self, *a):
        self.scene, self.start, self.now, self.fps, self.rng = self.SCENE, 0, 0, self.FPS, random.Random(4)
        self.back = None
        type(self).now_open = self

    def sample(self, t):
        Film.now_open = self  # the drawn detectors answer for the film that is read now
        return super().sample(t)

    def people(self, t):
        """[(who, box in pixels of 1920 x 1080)]: whoever plays stands behind the cue ball, on the line of the stroke."""
        out = [("staff", (1700, 380, 1840, 600))]
        at = next((p for p, a, b in self.TURNS if a <= t < b), None)
        for who, spot in ((0, (80, 120)), (1, (80, 860))):
            x, y = spot
            if who == at:
                shot = min((m for m in self.SCENE.moves if m[0] == 0 and m[2] > t and m[2] - m[1] > 0.3), key=lambda m: m[1], default=None)
                if shot:
                    cue = self.SCENE.at(shot[1] - 0.01).get(0, (0.3, 0.5))
                    dx, dy = (cue[0] - shot[3][0]) * 1920, (cue[1] - shot[3][1]) * 1080
                    far = math.hypot(dx, dy)
                    x, y = cue[0] * 1920 + dx / far * 240 - 75, cue[1] * 1080 + dy / far * 240 - 75
            x, y = max(0, min(1770, int(x))), max(0, min(930, int(y)))
            out.append((who, (x, y, x + 150, y + 150)))
        return out

    def picture(self):
        frame = super().picture()
        for who, (l, u, r, b) in self.people(self.now):
            c = (l + r) // 2, (u + b) // 2
            cv2.ellipse(frame, c, (62, 50), 0, 0, 360, {0: RED, 1: BLUE}.get(who, BLACK), -1, cv2.LINE_AA)
            cv2.circle(frame, c, 14, (120, 150, 190), -1, cv2.LINE_AA)
        return frame


class Finder:
    """Stands in for the person networks. From above, the trained model does not see who is aiming."""

    def __init__(self):
        self.rng = random.Random(8)

    def __call__(self, frame, t, **_):
        shake = lambda v: v + self.rng.randint(-2, 2)
        return [dict(box=[shake(v) for v in box], aim=0.0, **({"reject": "staff"} if who == "staff" else {}))
                for who, box in Film.now_open.people(t)]


class Balls:
    """The ball detector: it always answers for the film that is open now."""

    device, names = "cpu", Film.names

    def predict(self, frame, conf=None):
        return Film.now_open.predict(frame, conf)


class film:
    TRUTH, SCORE, Film = Film.TRUTH, Film.SCORE, Film

    @staticmethod
    def install(put, arena_capture):
        """put(module, name, value): only the networks and the video decoder are replaced."""
        import shotlog.live

        put(arena_capture, "networks", lambda: None)
        put(arena_capture, "YOLO", lambda path: str(path))
        put(arena_capture, "Detector", lambda **k: Balls())
        put(arena_capture, "Clip", Film)
        put(shotlog.live, "find_people", Finder())

    @staticmethod
    def teach(shirts):
        from shotlog.shirts import look

        source = Film()
        shirts.view = "overhead"
        for k in range(24):
            source.now = k * 1.7
            for who, box in source.people(source.now):
                shirts.teach(None if who == "staff" else who, look(source.picture(), box, "overhead"), k % 3)


if __name__ == "__main__":  # python qa/shotlog_film.py PORT FOLDER: the logger with this film as its only recording
    import arena_capture
    from shotlog import server

    folder = Path(sys.argv[2])
    (folder / "v").mkdir(parents=True, exist_ok=True)
    (folder / "v" / "two-racks.mp4").write_bytes(b"")
    sys.modules["qa.shotlog_film"] = sys.modules["__main__"]
    film.install(setattr, arena_capture)
    server.create(folder / "d", videos=folder / "v").run("127.0.0.1", int(sys.argv[1]), threaded=True)
