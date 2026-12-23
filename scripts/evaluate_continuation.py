"""Compare a 1280-pixel run's endpoints on validation before testing one of them.

Run from the repository root. The existing model and its thresholds stay fixed.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from evaluate_reviewed import DATA, ROOT, REVIEWED, STRIPE, evaluate, settings, torch


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rank(m):
    return (-(m["one_as_nine"] + m["nine_as_one"]), m["balls"]["f1"],
            m["per_class"]["1_ball"]["correct"], m["per_class"]["9_ball"]["correct"],
            m["all"]["f1"])


def bucket_counts(folder, split):
    """Summarize recall by proximity to the center of an annotated pocket."""
    with (folder / "errors.csv").open(newline="") as f:
        errors = {(Path(row["frame"]).stem, row["label"]) for row in csv.DictReader(f)
                  if row["label"] not in ("background", "pocket")}
    metrics = read(folder / "metrics.json")
    counts = np.zeros((2, 2), dtype=int)
    for path in (DATA / ("valid" if split == "val" else "test") / "labels").glob("*.txt"):
        rows = np.loadtxt(path, ndmin=2)
        xy = rows[:, 1:3] * [1920, 1080]
        pockets = xy[rows[:, 0] == 10]
        seen = set()
        for k, center in zip(rows[:, 0], xy):
            if k == 10:
                continue
            name = metrics["order"][int(k)]
            if name in seen:
                raise ValueError(f"Multiple labels for {name} in {path}")
            seen.add(name)
            near = np.linalg.norm(pockets - center, axis=1).min() <= 50
            counts[int(near), int((path.stem, name) not in errors)] += 1
    if counts[:, 1].sum() != metrics["balls"]["correct"] or counts.sum() != metrics["balls"]["actual"]:
        raise ValueError("Label or error counts do not match evaluation")
    return {k: dict(correct=int(c[1]), actual=int(sum(c))) for k, c in zip(("other", "near"), counts)}


def compare(run):
    with (run / "results.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    if [int(row["epoch"]) for row in rows] != list(range(1, 11)):
        raise ValueError("Expected 10 complete epochs")
    if not all(math.isfinite(float(v)) for row in rows for v in row.values()):
        raise ValueError("Invalid training metrics")
    settings.update({"sync": False})
    torch.set_num_threads(4)
    baseline = read(ROOT / "results/full60_val.json")
    for path, key in [(REVIEWED, "sha256"), (STRIPE, "stripe_sha256")]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != baseline[key]:
            raise ValueError("Baseline weights changed")

    def measure(name, split):
        out = run / f"{name}_{split}"
        evaluate(run / "weights" / f"{name}.pt", split, out,
                 0 if torch.cuda.is_available() else "cpu", refined=True)
        scores = read(out / "metrics.json")
        proximity = bucket_counts(out, split)
        (out / "proximity.json").write_text(json.dumps(proximity, indent=2))
        print(name, split, scores["balls"], proximity, flush=True)
        return scores

    val = {name: measure(name, "val") for name in ("best", "last")}
    winner = max(val, key=lambda name: rank(val[name]))
    candidate = val[winner]
    improved = (rank(candidate) > rank(baseline)
                and candidate["balls"]["f1"] >= baseline["balls"]["f1"]
                and candidate["all"]["f1"] >= baseline["all"]["f1"]
                and all(candidate["per_class"][k]["correct"] >= baseline["per_class"][k]["correct"]
                        for k in ("1_ball", "9_ball")))
    peak = max(rows, key=lambda r: float(r["metrics/mAP50-95(B)"]))
    decision = dict(peak_epoch=int(peak["epoch"]), final_epoch=len(rows), chosen=winner,
                    promote=improved, validation_rank={k: rank(v) for k, v in val.items()},
                    incumbent_rank=rank(baseline))
    (run / "selection.json").write_text(json.dumps(decision, indent=2))
    print(decision, flush=True)
    measure(winner, "test")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    compare(parser.parse_args().run.resolve())
