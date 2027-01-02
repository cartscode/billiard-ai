"""Score ball models on labelled pictures, as they are and in simulated other light.

python scripts/score_light.py DIR MODEL [MODEL...] [--stripe FILE] [--size N] [--exam] [--out FILE]
DIR holds images/ and labels/. Only balls in play count. --exam adds kinds of light that training
did not use (UNSEEN), and kinds that only the newest training used (EXAM). Choose a model on the validation pictures, then run the test pictures once.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false")
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / ".local"))

import cv2
import numpy as np
import torch

from scripts.detector import Detector
from scripts.in_play import in_play


def tint(blue, green, red):
    table = np.clip(np.arange(256)[:, None] * [blue, green, red], 0, 255).astype(np.uint8).reshape(1, 256, 3)
    return lambda im: cv2.LUT(im, table)


def one_lamp(im):
    h, w = im.shape[:2]
    shade = np.linspace(1.15, 0.4, w, dtype=np.float32)[None, :, None] * np.float32([0.85, 1, 1.12])
    return np.clip(im * np.broadcast_to(shade, (h, w, 3)), 0, 255).astype(np.uint8)


def dark_camera(im):
    return cv2.LUT(im, (np.linspace(0, 1, 256) ** 1.7 * 255).astype(np.uint8))


LIGHT = dict(
    normal=lambda im: im,
    dim=lambda im: cv2.convertScaleAbs(im, alpha=0.45),
    bright=lambda im: cv2.convertScaleAbs(im, alpha=1.35, beta=12),
    warm=tint(0.78, 1, 1.18),
    cool=tint(1.18, 1, 0.8),
    blurred=lambda im: cv2.GaussianBlur(im, (0, 0), 2.2),
    noisy=lambda im: np.clip(im + np.random.default_rng(0).normal(0, 18, im.shape), 0, 255).astype(np.uint8),
)
EXAM = dict(
    green_lamps=tint(0.92, 1.12, 0.9),
    one_lamp=one_lamp,
    dark_camera=dark_camera,
    grey=lambda im: cv2.addWeighted(im, 0.5, cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), 0.5, 0),
    compressed=lambda im: cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 15])[1], 1),
    haze=lambda im: cv2.convertScaleAbs(im, alpha=0.55, beta=70),
)


def glare(im):
    """A bright lamp mirrored on the cloth, one quarter of the table wide."""
    h, w = im.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    spot = 150 * np.exp(-(((x - w * 0.42) / (w * 0.12)) ** 2 + ((y - h * 0.45) / (h * 0.16)) ** 2))
    return np.clip(im + spot[..., None], 0, 255).astype(np.uint8)


def moving(im):
    line = max(3, round(im.shape[1] / 213))
    return cv2.filter2D(im, -1, np.full((1, line), 1 / line, np.float32))


def small_camera(im):
    h, w = im.shape[:2]
    return cv2.resize(cv2.resize(im, (w // 2, h // 2), interpolation=cv2.INTER_AREA), (w, h), interpolation=cv2.INTER_LINEAR)


UNSEEN = dict(glare=glare, moving=moving, small_camera=small_camera)


def overlap(a, b):
    low = np.maximum(a[:2] - a[2:] / 2, b[:2] - b[2:] / 2)
    high = np.minimum(a[:2] + a[2:] / 2, b[:2] + b[2:] / 2)
    both = np.prod(np.maximum(high - low, 0))
    return both / (np.prod(a[2:]) + np.prod(b[2:]) - both)


def compare(truth, found):
    """(right, wrong name, missed, extra) for boxes [class, x, y, w, h]."""
    right = wrong = 0
    left = list(range(len(found)))
    for ball in truth:
        best = max(left, key=lambda j: overlap(ball[1:], found[j][1:]), default=None)
        if best is None or overlap(ball[1:], found[best][1:]) < 0.5:
            continue
        left.remove(best)
        right += found[best][0] == ball[0]
        wrong += found[best][0] != ball[0]
    return np.array([right, wrong, len(truth) - right - wrong, len(left)])


def balls(rows):
    rows = np.asarray(rows, float).reshape(-1, 5)
    rows = rows[in_play(rows)]
    return rows[rows[:, 0] < 10]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path)
    p.add_argument("models", nargs="+")
    p.add_argument("--stripe", help="another 1-or-9 check")
    p.add_argument("--size", type=int, help="look once at this size, like the lighter settings of the desk")
    p.add_argument("--exam", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    torch.set_num_threads(4)
    pictures = []
    for path in sorted((a.folder / "images").glob("*.jpg")):
        truth = balls(np.loadtxt(a.folder / "labels" / f"{path.stem}.txt", ndmin=2))
        pictures.append((cv2.imread(str(path)), truth))
    result = {}
    for name in a.models:
        detector = Detector(name, use_stripe=True, stripe=a.stripe)
        if a.size:
            detector.sizes = (a.size,)
        for kind, change in (LIGHT | (EXAM | UNSEEN if a.exam else {})).items():
            total, whole = np.zeros(4, int), 0
            for image, truth in pictures:
                boxes = detector.predict(change(image)).boxes.cpu()
                one = compare(truth, balls(torch.cat([boxes.cls[:, None], boxes.xywhn], 1).numpy()))
                total += one
                whole += not one[1:].any()
            right, wrong, missed, extra = map(int, total)
            n = right + wrong + missed
            result.setdefault(Path(name).stem, {})[kind] = dict(
                right=right, wrong_name=wrong, missed=missed, extra=extra, balls=n, pictures_all_right=whole, pictures=len(pictures))
            print(f"{Path(name).stem:16} {kind:12} {right / n:6.1%} right  {wrong:3} wrong name  {missed:3} missed  {extra:2} extra"
                  f"  {whole}/{len(pictures)} pictures all right", flush=True)
    if a.out:
        a.out.write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
