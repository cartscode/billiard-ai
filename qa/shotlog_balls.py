"""Measure the deployed ball pipeline on reviewed stills, separately from shot outcomes."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import torch

from scripts.detector import Detector, LIGHT, STRIPE_LIGHT
from scripts.score_light import balls, compare
from scripts.stripe_trial import digest


def evaluate(folder, stripe):
    detector = Detector(LIGHT, stripe=stripe)
    images = sorted((folder / "images").glob("*.jpg"))
    if not images:
        raise ValueError("No labelled jpg images found")
    counts = np.zeros(4, dtype=int)
    exact = complete = six = localized = pocket_labels = pocket_predictions = 0
    seconds = []
    per_frame = []
    for image in images:
        frame = cv2.imread(str(image))
        if frame is None:
            raise ValueError(image.name)
        truth = np.loadtxt(folder / "labels" / (image.stem + ".txt"), ndmin=2).reshape(-1, 5)
        start = perf_counter()
        boxes = detector.predict(frame).boxes.cpu()
        predicted = torch.cat([boxes.cls[:, None], boxes.xywhn], dim=1).numpy()
        seconds.append(perf_counter() - start)
        actual, found = balls(truth), balls(predicted)
        score = compare(actual, found)
        counts += score
        exact += int(len(actual) == len(found))
        complete += int(not score[1:].any())
        refs, pts = truth[truth[:, 0] == 10], predicted[predicted[:, 0] == 10]
        hits = int(compare(refs, pts)[0])
        localized += hits
        pocket_labels += len(refs)
        pocket_predictions += len(pts)
        six += int(hits == 6 and len(refs) == len(pts) == 6)
        if score[1:].any() or hits != len(refs) or hits != len(pts):
            per_frame.append(dict(index=len(seconds) - 1, balls=score.tolist(),
                                  pockets=[hits, len(refs), len(pts)]))
    right, wrong, missed, extra = map(int, counts)
    return dict(detector=LIGHT.name, detector_sha256=digest(LIGHT), stripe_sha256=digest(stripe),
                split=folder.name, frames=len(images), iou=.5, active_balls=dict(
                    right=right, wrong=wrong, missed=missed, extra=extra,
                    exact_count_frames=exact, perfect_frames=complete),
                pockets=dict(matched=localized, annotated=pocket_labels, predicted=pocket_predictions,
                             six_matched_frames=six),
                median_ms_after_first=round(float(np.median(seconds[1:])) * 1000, 1) if len(seconds)>1 else None,
                errors=per_frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--stripe", type=Path, default=STRIPE_LIGHT)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.folder, args.stripe), indent=2))
