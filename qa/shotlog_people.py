"""Measure player proposals before and after excluding duplicate staff on labelled arena frames."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

from playertrain.models import SIDE
from scripts.player_tracks import overlap
from shotlog.shooter import find_people


def evaluate(video, split, weights=SIDE):
    labels = defaultdict(list)
    with open("scripts/arena_labels.csv") as file:
        for row in csv.DictReader(file):
            if row["split"] == split:
                labels[int(row["frame"])].append((row["kit"] == "other",
                    [int(row[k]) for k in ("left", "top", "right", "bottom")]))
    device = 0 if torch.cuda.is_available() else "cpu"
    stance, general = YOLO(str(weights)), YOLO("yolo26n.pt")
    stream = cv2.VideoCapture(str(video))
    if [stream.get(k) for k in (3, 4, 7)] != [1920, 1080, 191777] or abs(stream.get(5) - 60) > .01:
        stream.release()
        raise ValueError("Expected the labelled Sharks recording")
    scores = {stage: dict(player=0, other=0, unmatched=0) for stage in ("before", "after")}
    others = sum(other for people in labels.values() for other, _ in people)
    try:
        for index, truth in sorted(labels.items()):
            if not stream.set(cv2.CAP_PROP_POS_FRAMES, index):
                raise OSError(index)
            ok, frame = stream.read()
            if not ok:
                raise OSError(index)
            proposals = find_people(frame, index / 60, stance, device, general, {})
            for stage, counts in scores.items():
                boxes = [p["box"] for p in proposals if not p.get("reject")
                         or (stage == "before" and p["reject"] == "staff overlap")]
                pairs = [(overlap(box, ref)[0], i, j) for i, box in enumerate(boxes)
                         for j, (_, ref) in enumerate(truth)]
                used, matched = set(), set()
                for iou, i, j in sorted(pairs, reverse=True):
                    if iou >= .5 and i not in used and j not in matched:
                        used.add(i)
                        matched.add(j)
                        counts["other" if truth[j][0] else "player"] += 1
                counts["unmatched"] += len(boxes) - len(used)
    finally:
        stream.release()
    return dict(model=Path(weights).name, split=split, frames=len(labels), players=sum(map(len, labels.values())) - others,
                other=others, iou=.5, **scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--split", choices=["val", "test"], default="val")
    parser.add_argument("--weights", type=Path, default=SIDE)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.video, args.split, args.weights), indent=2))
