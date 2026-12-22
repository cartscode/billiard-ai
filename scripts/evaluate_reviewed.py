"""Evaluate both fixed detectors on reviewed splits. Do not use test results to tune training."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "reviewed"
os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_CONFIG_DIR=str(ROOT / ".local"))

import torch
from ultralytics import YOLO, settings
from ultralytics.utils.metrics import ConfusionMatrix
from ultralytics.utils.ops import xywh2xyxy


def scores(matrix, ids):
    matched = int(sum(matrix[i, i] for i in ids))
    actual = int(matrix[:, ids].sum())
    predicted = int(matrix[ids, :].sum())
    return dict(correct=matched, actual=actual, predicted=predicted,
                precision=matched / max(1, predicted), recall=matched / max(1, actual),
                f1=2 * matched / max(1, predicted + actual))


def evaluate(weights, split, out, device):
    folder = DATA / ("valid" if split == "val" else "test")
    paths = sorted((folder / "images").glob("*.jpg"))
    assert len(paths) == (47 if split == "val" else 110)
    model = YOLO(str(weights))
    assert list(model.names.values()) == [f"{i}_ball" for i in range(1, 10)] + ["cue_ball", "pocket"]
    metrics = model.val(data=str(DATA / "data.yaml"), split=split, imgsz=960, device=device, batch=4,
                        workers=0, conf=0.001, plots=False, project=str(out), name="ap",
                        exist_ok=True, verbose=False, half=False)
    # Match exactly the one-frame, rectangular, full-precision input used by run_tracker.
    detector = YOLO(str(weights))
    cm = ConfusionMatrix(names=detector.names)
    mismatches = []
    for path in paths:
        result = detector.predict(str(path), imgsz=960, conf=0.35, verbose=False, rect=True,
                                  device=device, half=False)[0]
        label = folder / "labels" / (path.stem + ".txt")
        rows = torch.tensor([list(map(float, s.split())) for s in label.read_text().splitlines()])
        before = cm.matrix.copy()
        boxes = result.boxes.cpu()
        cm.process_batch(dict(cls=boxes.cls, conf=boxes.conf, bboxes=boxes.xyxyn),
                         dict(cls=rows[:, 0], bboxes=xywh2xyxy(rows[:, 1:])),
                         conf=0.35, iou_thres=0.5)
        delta = cm.matrix - before
        for i, j in zip(*delta.nonzero()):
            if i != j:
                mismatches.append([path.name, detector.names.get(int(j), "background"),
                                   detector.names.get(int(i), "background"), int(delta[i, j])])
    out.mkdir(parents=True, exist_ok=True)
    with (out / "errors.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "label", "prediction", "count"])
        w.writerows(mismatches)
    mat = cm.matrix
    names = list(model.names.values())
    values = dict(weights=weights.name, sha256=hashlib.sha256(weights.read_bytes()).hexdigest(),
                  split=split, frames=len(paths), map50=float(metrics.box.map50), map50_95=float(metrics.box.map),
                  confidence=0.35, match_iou=0.5, all=scores(mat, list(range(11))),
                  balls=scores(mat, list(range(10))), per_class={n: scores(mat, [i]) for i, n in enumerate(names)},
                  one_as_nine=int(mat[8, 0]), nine_as_one=int(mat[0, 8]),
                  unmatched_predictions=int(mat[:, -1].sum()), misses=int(mat[-1, :].sum()),
                  order=names + ["background"], predicted_by_true=mat.astype(int).tolist())
    (out / "metrics.json").write_text(json.dumps(values, indent=2))
    print(out.name, values["all"], "swaps", values["one_as_nine"], values["nine_as_one"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("weights", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "comparison")
    args = parser.parse_args()
    settings.update({"sync": False})
    assert args.weights.is_file()
    for split in ("val", "test"):
        for role, path in [("original", ROOT / "models" / "9ball.pt"), ("trained", args.weights)]:
            evaluate(path, split, args.out.resolve() / f"{role}_{split}", 0 if torch.cuda.is_available() else "cpu")
