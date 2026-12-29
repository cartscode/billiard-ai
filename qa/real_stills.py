"""Check the pocket rule and the 1-or-9 question with the real detector on labelled stills.

usage: real_stills.py <reviewed dataset> lip | light <condition>...   (the default ball model of the desk)
Reads the stills only. Needs a working PyTorch. Nothing is written.
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import torch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from desk_config import CHOICES, DEFAULTS  # noqa: E402
from scripts.detector import Detector  # noqa: E402
from scripts.shot_tracker import ShotTracker  # noqa: E402

torch.set_num_threads(4)
DATA = Path(sys.argv[1])
LIP = "194579", "196735"  # a 6-ball rests on the lip of a pocket in both
LIGHT = {"normal": 1, "80%": 0.8, "70%": 0.7, "60%": 0.6, "40%": 0.4, "warm": np.array([0.8, 1, 1.1])}


def labels(path):
    return [list(map(float, r.split())) for r in path.read_text().splitlines()]


def boxes(det, frame):
    r = det.predict(frame, conf=0.45)
    return r, [dict(bbox=b, conf=c, **{"class": det.names[int(k)]}) for b, c, k in
               zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]


def lip():
    for model in [DEFAULTS["model"]]:
        det = Detector("models/" + model, "cpu")
        for size in CHOICES["size"][1]:
            det.sizes = (960, 1280) if size == "dual" else (int(size),)
            out = []
            for frame in LIP:
                _, dets = boxes(det, cv2.imread(str(next((DATA / "test/images").glob(f"*_{frame}_*")))))
                t, events = ShotTracker(), []
                t.save = lambda: None
                six = [d for d in dets if d["class"] == "6_ball"]
                for i in range(60):  # the cue ball rolls for a second, everything else rests
                    step = min(max(i - 10, 0), 10) * 0.02
                    events += t.update([dict(d, bbox=(d["bbox"][0] - step, d["bbox"][1], d["bbox"][2] - step, d["bbox"][3]))
                                        if d["class"] == "cue_ball" else d for d in dets], i / 10)
                false = any(e.get("ball") in (6, "6_ball") and e["type"] in ("pot", "pocket_entry") for e in events)
                depth = f"{t._pocket_depth(t._center(six[0]['bbox']))[0]:.2f}" if six else "not found"
                out.append(f"{frame}: {'FALSE POT' if false else 'no pot'} (depth {depth}, shots {len(t.shots)})")
            print(f"{model:22}{size:6}", " | ".join(out), flush=True)


def light(names):
    det = Detector("models/" + DEFAULTS["model"], "cpu")
    for name in names:
        n = dict(nine=0, right=0, asked=0, wrong_silent=0, lost=0)
        one, doubted, stills = dict(n), 0, 0
        for path in sorted((DATA / "valid/images").glob("*.jpg")):
            frame = np.clip(cv2.imread(str(path)) * np.asarray(LIGHT[name]), 0, 255).astype(np.uint8)
            rows = labels(DATA / "valid/labels" / (path.stem + ".txt"))
            pockets = [r for r in rows if r[0] == 10]
            r, dets = boxes(det, frame)
            stills += 1
            doubted += bool(r.unsure)
            for k, x, y, w, h in rows:
                if k not in (0, 8) or any(((x - p[1]) * 2 / p[3]) ** 2 + ((y - p[2]) * 2 / p[4]) ** 2 <= 1 for p in pockets):
                    continue
                count = n if k == 8 else one
                count["nine"] += 1
                here = [d["class"] for d in dets if d["class"][0].isdigit()
                        and np.hypot((d["bbox"][0] + d["bbox"][2]) / 2 - x, (d["bbox"][1] + d["bbox"][3]) / 2 - y) < w / 2]
                yellow = [c for c in here if c in ("1_ball", "9_ball")]
                if not yellow:
                    count["lost"] += 1
                elif yellow[0] in r.unsure:
                    count["asked"] += 1
                elif yellow[0] == ("9_ball" if k == 8 else "1_ball"):
                    count["right"] += 1
                else:
                    count["wrong_silent"] += 1
        for label, c in (("9-ball", n), ("1-ball", one)):
            print(f"{name:7}{label}: {c['nine']} in play | named right, sure {c['right']} | will ask {c['asked']} | "
                  f"WRONG WITHOUT WARNING {c['wrong_silent']} | not seen {c['lost']} | stills with a doubt {doubted}/{stills}", flush=True)


if __name__ == "__main__":
    lip() if sys.argv[2] == "lip" else light(sys.argv[3:])
