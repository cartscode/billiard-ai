"""Fit a nearest-neighbor jersey classifier from reviewed Sharks crops."""

import csv
import json
from pathlib import Path

import cv2
import numpy as np

if __package__:
    from .arena_forest import features
else:
    from arena_forest import features

KITS = ("other", "lime", "yellow")
MODELS = Path(__file__).resolve().parents[1] / "models"
MODEL = MODELS / "jerseys-hall.npz"  # the same people in 16 kinds of light, made by train_light.py
FIRST = MODELS / "jerseys.npz"


class Jerseys:
    def __init__(self, path=MODEL):
        with np.load(path) as a:
            self.x, self.y, self.scale = a["x"], a["y"], a["scale"]

    def predict(self, x):
        d = np.linalg.norm((self.x - x) / self.scale, axis=1)
        return np.bincount(self.y[d.argsort()[:7]], minlength=3) / 7


if __name__ == "__main__":
    data = {s: [] for s in ["train", "val", "test"]}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for r in csv.DictReader(f):
            idx = (int(r["frame"]) - 120) // 360
            im = cv2.imread(f"runs/arena_ft/frames/{idx}.jpg")
            box = [int(r[k]) for k in ("left", "top", "right", "bottom")]
            data[r["split"]].append((features(im, box), KITS.index(r["kit"])))
    x, y = map(np.array, zip(*data["train"]))
    np.savez_compressed(FIRST, x=x, y=y, scale=x.std(0).clip(0.01))
    model = Jerseys(FIRST)
    results = {}
    for s in ["val", "test"]:
        m = np.zeros((3, 3), int)
        for row, k in data[s]:
            m[k, model.predict(row).argmax()] += 1
        results[s] = dict(
            correct=int(m.trace()), total=int(m.sum()), confusion=m.tolist()
        )
    print(results)
    Path("results/jersey-crops.json").write_text(json.dumps(results, indent=2) + "\n")
