"""Restore reviewed, stationary balls visible inside pockets in the training split."""
import csv
import json
from pathlib import Path
import shutil
import tempfile

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "dataset/reviewed"
OUT = ROOT / "dataset/pockets"
PAIRS = Path(__file__).with_name("pocket_pairs.csv")


def patch(path, center):
    image = cv2.imread(str(path))
    if image is None or image.shape[:2] != (1080, 1920):
        raise ValueError(path)
    return cv2.getRectSubPix(image, (38, 38), tuple(map(float, center)))[5:-5, 5:-5]


def prepare():
    if OUT.exists():
        raise FileExistsError(OUT)
    train = SOURCE / "train"
    labels = {int(p.name.split("_")[1]): p for p in
              (train / "labels").glob("20260708-Hadley-vs-Dennis_*.txt")}
    if len(labels) != 194 or max(labels) != 142835:
        raise ValueError("Unexpected training split")
    with PAIRS.open() as file:
        pairs = list(csv.DictReader(file))
    with tempfile.TemporaryDirectory(dir=OUT.parent) as directory:
        stage = Path(directory) / "pockets"
        shutil.copytree(train, stage / "train", ignore=shutil.ignore_patterns("*.cache"))
        for pair in pairs:
            target, source, cls = (int(pair[k]) for k in ("target", "source", "class_id"))
            if not 0 < abs(source-target) <= 7*539 or not 0 <= cls <= 9:
                raise ValueError(pair)
            src, dst = labels[source], labels[target]
            dest = stage / "train/labels" / dst.name
            references = [line for line in src.read_text().splitlines() if int(line.split()[0]) == cls]
            existing = np.loadtxt(dest, ndmin=2)
            if len(references) != 1 or cls in existing[:, 0]:
                raise ValueError(pair)
            center = np.array(references[0].split()[1:3], float) * [1920, 1080]
            dist = np.linalg.norm(existing[:, 1:3] * [1920, 1080] - center, axis=1)
            # In frame 35035 the visible parts of balls 1 and 2 stack 14.5 pixels apart.
            if min(dist[existing[:, 0] == 10]) > 50 or min(dist[existing[:, 0] < 10], default=99) < 14:
                raise ValueError(pair)
            a, b = [patch(train / "images" / (p.stem + ".jpg"), center) for p in (src, dst)]
            diff = cv2.absdiff(a, b)
            if diff.mean() >= 6 or np.percentile(diff, 90) >= 16:
                raise ValueError(pair)
            dest.write_text(dest.read_text().rstrip() + "\n" + references[0] + "\n", newline="\n")
        # Resolve validation and test directly from the same reviewed export.
        config = (SOURCE / "data.yaml").read_text().splitlines()
        config[0] = "path: " + json.dumps(SOURCE.as_posix())
        config[1] = "train: " + json.dumps((OUT / "train/images").as_posix())
        (stage / "data.yaml").write_text("\n".join(config) + "\n")
        stage.rename(OUT)
    print(f"Added {len(pairs)} boxes in {len(set(p['target'] for p in pairs))} training frames")


if __name__ == "__main__":
    prepare()
