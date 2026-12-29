"""How often is a partly covered shirt recognised, and how often wrongly? Drawn people, not real ones.

    python qa/shotlog_partial.py [folder of another version to compare]

A player in red, blue or black is covered from one side by the table, by another player, by the referee in black
or by a pale arm. "Named" means a certainty of at least 0.65 for one picture, as in the shot logger. The logger
leaves out the cloth, and the part of the picture where it found another person. An arm in front is not left out.
"""

import inspect
import random
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()))
from shotlog.shirts import Shirts, look  # noqa: E402

H, W, BOX = 240, 220, (60, 60, 160, 180)
SHIRTS = dict(red=(45, 45, 205), blue=(205, 95, 35), black=(25, 25, 25))
COVERS = dict(table=(150, 90, 20), opponent=None, referee=(25, 25, 25), arm=(150, 175, 215))


def scene(rng, color, cover=None, share=0.0):
    frame = np.random.default_rng(rng.randrange(1 << 30)).integers(40, 60, (H, W, 3), np.uint8)
    l, t, r, b = BOX
    light = rng.uniform(0.75, 1.15)
    cv2.rectangle(frame, (l, t), (r, b), tuple(int(min(255, c * light)) for c in color), -1)
    front = None
    if cover:
        side = rng.randrange(4)
        front = [(l - 60, t, l + (r - l) * share, b), (r - (r - l) * share, t, r + 60, b), (l, t - 60, r, t + (b - t) * share), (l, b - (b - t) * share, r, b + 60)][side]
        front = tuple(map(round, front))
        cv2.rectangle(frame, front[:2], front[2:], cover, -1)
    return np.clip(frame.astype(int) + np.random.default_rng(rng.randrange(1 << 30)).normal(0, 6, frame.shape), 0, 255).astype(np.uint8), front


def main():
    rng, reader = random.Random(5), Shirts(3, "overhead")
    for who, color in enumerate(SHIRTS.values()):
        for n in range(12):
            reader.teach(who, look(scene(rng, color)[0], BOX, "overhead"), n % 2)
    masks = "keep" in inspect.signature(reader.votes).parameters
    print(f"{'covered':9}" + "".join(f"{k:>24}" for k in COVERS) + "\n" + " " * 9 + "   right wrong unknown  " * len(COVERS))
    for share in (0, 0.3, 0.5, 0.65, 0.8, 0.9):
        line = f"{share:7.0%}  "
        for name, cover in COVERS.items():
            got = Counter()
            for n in range(150):
                who = n % 3
                if name == "referee" and who == 2:
                    continue  # black in front of black: nothing to tell apart
                frame, front = scene(rng, list(SHIRTS.values())[who], cover or list(SHIRTS.values())[(who + 1) % 2], share)
                if masks:
                    cloth = np.zeros((H, W), bool)
                    if name == "table" and share or share >= 0.35 and name != "arm":
                        cloth[max(0, front[1]) : front[3], max(0, front[0]) : front[2]] = True
                    votes = reader.votes(frame, BOX, lambda part, rows, columns: ~cloth[rows, columns])
                else:
                    votes = reader.votes(frame, BOX)
                best = None if votes is None or isinstance(votes, str) else int(np.argmax(votes[1:]))
                got["unknown" if best is None or votes[1 + best] < 0.65 else "right" if best == who else "wrong"] += 1
            total = sum(got.values())
            line += "".join(f"{100 * got[k] / total:7.0f}%" for k in ("right", "wrong", "unknown"))
        print(line)


if __name__ == "__main__":
    main()
