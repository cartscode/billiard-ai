"""Offline 1/9 trial. Only train and valid are opened. Never replace production weights."""
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.nn import functional as F

from scripts.detector import STRIPE_LIGHT
from scripts.relight import relight
from scripts.score_light import LIGHT
from scripts.train_yellow import augment
from scripts.yellow import crop, network, tensor


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(folder, seen):
    """Reject malformed annotations, duplicate frames and cross-split copies."""
    tiles, targets, classes = [], [], Counter()
    images = sorted((folder / "images").glob("*.jpg"))
    labels = {p.stem for p in (folder / "labels").glob("*.txt")}
    if not images or {p.stem for p in images} != labels:
        raise ValueError(f"{folder.name}: need paired jpg and txt files")
    for path in images:
        im = cv2.imread(str(path))
        if im is None:
            raise ValueError(f"Unreadable image {path.name}")
        key = hashlib.sha256(im).hexdigest()
        if key in seen:
            raise ValueError(f"Repeated pixels in {path.name} and {seen[key]}")
        seen[key] = path.name
        h, w = im.shape[:2]
        boxes = set()
        for line in (folder / "labels" / f"{path.stem}.txt").read_text().splitlines():
            k, x, y, width, height = map(float, line.split())
            if (k not in range(11) or not (0 <= x <= 1 and 0 <= y <= 1 and
                    0 < width <= 1 and 0 < height <= 1)):
                raise ValueError(f"Invalid label in {path.name}")
            box = k, x, y, width, height
            if box in boxes:
                raise ValueError(f"Repeated box in {path.name}")
            boxes.add(box)
            classes[int(k)] += 1
            if k in (0, 8):
                tiles.append(crop(im, x * w, y * h))
                targets.append(int(k == 8))
    if set(targets) != {0, 1}:
        raise ValueError("Both 1 and 9 must be represented")
    return tiles, targets, dict(images=len(images), classes=dict(sorted(classes.items())))


@torch.inference_mode()
def evaluate(model, checks, truth):
    model.eval()
    result = {}
    for name, tiles in checks.items():
        pred = torch.cat([model(batch) for batch in tiles.split(128)]).argmax(1)
        result[name] = torch.bincount(2 * truth + pred, minlength=4).reshape(2, 2).tolist()
    return result


def rank(report):
    """Prefer fewer unmodified errors, then equal weight per class across stresses."""
    raw = report["normal"]
    balanced = sum(m[0][1] / sum(m[0]) + m[1][0] / sum(m[1]) for m in report.values())
    return raw[0][1] + raw[1][0], balanced


def run(data, out, steps, source=STRIPE_LIGHT):
    if steps < 1:
        raise ValueError("Steps must be positive")
    out.mkdir(exist_ok=False, parents=True)
    seen = {}
    train, labels, training = load(data / "train", seen)
    valid, expected, validation = load(data / "valid", seen)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(4)
    torch.manual_seed(42)
    rng = np.random.default_rng(42)
    checks = {k: tensor([fn(im) for im in valid], device) for k, fn in LIGHT.items()}
    truth = torch.tensor(expected, device=device)
    model = network().to(device)
    model.load_state_dict(torch.load(source, map_location=device, weights_only=True))
    baseline = evaluate(model, checks, truth)
    report = dict(seed=42, device=device, steps_per_cycle=steps, train=training, valid=validation,
                  base=source.name, sha256=digest(source), baseline=baseline, trials=[],
                  selection="baseline", rows="actual 1,9", columns="predicted 1,9")
    best = rank(baseline)
    for cycle, lr in enumerate((0.0001, 0.00005, 0.000025), 1):
        # Preserve the original examples. Mix new light, blur and camera compression.
        tiles = list(train)
        for _ in range(6):
            for im in train:
                im = relight(im, rng)
                if cycle >= 2 and rng.random() < .35:
                    im = cv2.GaussianBlur(im, (0, 0), rng.uniform(.5, 2.1))
                if cycle >= 3 and rng.random() < .4:
                    quality = int(rng.integers(35, 90))
                    im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, quality])[1], 1)
                tiles.append(im)
        x, y = tensor(tiles, device), torch.tensor(labels * 7, device=device)
        weights = 1 / y.bincount().float()[y]
        opt = torch.optim.AdamW(model.parameters(), lr=lr)
        model.train()
        for _ in range(steps):
            idx = torch.multinomial(weights, 64, replacement=True)
            loss = F.cross_entropy(model(augment(x[idx])), y[idx])
            if not math.isfinite(loss.item()):
                raise ArithmeticError("Training loss diverged")
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        scores = evaluate(model, checks, truth)
        path = out / f"cycle-{cycle}.pt"
        torch.save(model.state_dict(), path)
        report["trials"].append(dict(file=path.name, rate=lr, sha256=digest(path), validation=scores))
        if rank(scores) < best:
            best, report["selection"] = rank(scores), path.name
        (out / "trial.json").write_text(json.dumps(report, indent=2) + "\n")
        print(cycle, scores, "Best validation:", report["selection"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--steps", type=int, default=200)
    args = parser.parse_args()
    run(args.data, args.out, args.steps)
