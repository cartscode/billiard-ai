"""Offline, read-only paired view audit. Run from repo root with python -m scripts.recheck_views."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from arena_capture import StreamTracker, shirt

from .arena_crops import CropNet, tiles
from .arena_live import Clip
from .arena_players import encode, probabilities
from .detector import Detector
from .fit_jerseys import KITS, Jerseys, features
from .view_check import ViewGate, view

root = Path("runs/arena_ft")
out = {}


def save():
    Path("results/view-recheck.json").write_text(json.dumps(out, indent=2) + "\n")
    print(list(out), flush=True)


def compare_players():
    labels = defaultdict(list)
    with Path("scripts/arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            if row["split"] == "test":
                labels[(int(row["frame"]) - 120) // 360].append(row)
    crops = []
    boxes = []
    truth = []
    poses = []
    colors = []
    trained = []
    angles = []
    jerseys = Jerseys()
    for idx, rows in labels.items():
        im = cv2.imread(str(root / "frames" / f"{idx}.jpg"))
        angles.append(view(im))
        for r in rows:
            l, t, x, y = box = [int(r[k]) for k in ("left", "top", "right", "bottom")]
            crops.append(im[t:y, l:x].copy())
            boxes.append(box)
            truth.append(KITS.index(r["kit"]))
            poses.append(int(r["aiming"]))
            colors.append(KITS.index(shirt(im, box)) if shirt(im, box) in KITS else 0)
            trained.append(jerseys.predict(features(im, box)).argmax())
    out["side_views"] = dict(Counter(angles))
    truth = np.array(truth)
    poses = np.array(poses)

    def metric(ids, aim=None):
        ids = np.asarray(ids)
        result = dict(
            correct=int((truth == ids).sum()),
            total=len(truth),
            players=int(((truth == ids) & (truth != 0)).sum()),
            player_total=int((truth != 0).sum()),
        )
        if aim is not None:
            y = np.asarray(aim) >= 0.5
            result["aim_f1"] = float(2 * (y * poses).sum() / (y.sum() + poses.sum()))
        return result

    out["labeled_crops"] = {"jerseys": metric(trained), "color_only": metric(colors)}
    save()
    net = YOLO("yolo26n.pt")
    x = torch.cat(
        [
            encode(net, crops[i : i + 32], boxes[i : i + 32], 0)
            for i in range(0, len(crops), 32)
        ]
    )
    for weights in [
        Path("models/arena-players.pt"),
        *sorted(Path("runs/retest-players").glob("cycle-*.pt")),
    ]:
        head = torch.load(weights, weights_only=True, map_location="cpu")
        out["labeled_crops"][weights.stem] = metric(
            probabilities(x, head["kit"]).argmax(1), probabilities(x, head["aim"])[:, 1]
        )
    crop = CropNet()
    crop.load_state_dict(
        torch.load("models/arena-crops.pt", weights_only=True, map_location="cpu")[
            "state"
        ]
    )
    with torch.no_grad():
        kits, aim = crop.eval().scores(tiles(crops))
    out["labeled_crops"]["arena-crops"] = metric(kits.argmax(1), aim)
    save()


def frames(path, start, n):
    cap = Clip(path, start)
    try:
        for i in range(n):
            yield cap.sample(i / 10)[2]
    finally:
        cap.close()


def compare_table():
    top = next(Path("videos").glob("*Hadley*.mp4"))
    side = next(Path("videos").glob("2026-12-23*.mp4"))
    angles = Counter()
    for t in range(20, 4340, 40):
        angles[view(next(frames(top, t, 1)))] += 1
    out["top_views"] = dict(angles)
    save()
    # Static cross-camera cut test: do not assume the recordings are synced.
    samples = [
        (key, im)
        for key, p, t in [
            ("top", top, 45),
            ("side", side, 2208),
            ("top", top, 197),
            ("side", side, 2490),
        ]
        for im in frames(p, t, 10)
    ]
    out["ball_probes"] = {}
    for n in ("9ball", "9ball-reviewed", "9ball-full60", "9ball-racks"):
        model = Detector("models/" + n + ".pt")
        counts = defaultdict(Counter)
        raw = StreamTracker()
        gated = StreamTracker()
        gate = ViewGate()
        for i, (key, im) in enumerate(samples):
            result = model.predict(im)
            d = [
                {"class": model.names[int(k)], "conf": c, "bbox": b}
                for b, c, k in zip(
                    result.boxes.xyxyn.tolist(),
                    result.boxes.conf.tolist(),
                    result.boxes.cls.tolist(),
                )
            ]
            names = [o["class"] for o in d]
            counts[key].update(
                frames=1,
                six_pockets=int(names.count("pocket") == 6),
                cue=int("cue_ball" in names),
                objects=sum(x not in ("pocket", "cue_ball") for x in names),
            )
            reset, ready = gate.step(view(im), i / 10)
            if reset:
                gated = StreamTracker()
            for tr, k in [(raw, "raw_starts"), (gated, "guarded_starts")]:
                if tr == gated and not ready:
                    continue
                for e in tr.update(d, i / 10):
                    if e["type"] == "shot_start":
                        counts[key][k] += 1
        out["ball_probes"][n] = dict(counts)
        save()


if __name__ == "__main__":
    compare_players()
    compare_table()
