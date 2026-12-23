"""Separate pocketed balls from active balls by center position, using normalized xywh."""
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np


def in_play(rows):
    """Keep pockets and all balls whose centers are outside the pocket ellipses."""
    rows = np.asarray(rows, dtype=float).reshape(-1, 5)
    pockets = rows[rows[:, 0] == 10, 1:]
    if not len(pockets):
        return np.ones(len(rows), dtype=bool)
    if np.any(pockets[:, 2:] <= 0):
        raise ValueError("Invalid pocket dimensions")
    relative = (rows[:, None, 1:3] - pockets[:, :2]) * 2 / pockets[:, 2:]
    inside = (np.sum(relative ** 2, axis=-1) <= 1).any(axis=1)
    return (rows[:, 0] == 10) | ~inside


def prepare():
    root = Path(__file__).resolve().parents[1] / "dataset"
    source = root / "expanded"
    target = root / "inplay"
    if target.exists():
        raise FileExistsError(target)
    removed = {}
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "inplay"
        shutil.copytree(source / "train", stage / "train", ignore=shutil.ignore_patterns("*.cache"))
        labels = sorted((stage / "train/labels").glob("*.txt"))
        if len(labels) != 235:
            raise ValueError("Expected 235 reviewed training images")
        for file in labels:
            lines = file.read_text().splitlines()
            mask = in_play([row.split() for row in lines])
            if not mask.all():
                removed[file.name] = [r for r, keep in zip(lines, mask) if not keep]
                file.write_text("".join(r + "\n" for r, keep in zip(lines, mask) if keep))
        config = (source / "data.yaml").read_text().splitlines()
        config[1] = "train: " + json.dumps((target / "train/images").as_posix())
        (stage / "data.yaml").write_text("\n".join(config) + "\n")
        (stage / "excluded_train.json").write_text(json.dumps(removed, indent=2))
        stage.rename(target)
    print(len(labels), "training frames;", sum(map(len, removed.values())), "pocketed centers excluded")


if __name__ == "__main__":
    prepare()
