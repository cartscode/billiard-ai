"""Repeat player-head training to a validation plateau. Never select on test data."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

from arena_players import KITS, ROOT, encode
from calibrate_shirts import assess
from evaluate_cycles import extract, infer, load
from player_tracks import overlap
from train_arena import LABELS, crops, fit


def review_features(out, split, original, stance):
    path = out / (split + ".pt")
    frames = sorted(n for n in original if original[n]["split"] == split)
    if not path.exists():
        net = YOLO(str(ROOT / "yolo26n.pt"))
        video = cv2.VideoCapture(str(ROOT/"videos/sharks-arena.mp4"), cv2.CAP_FFMPEG,
                                 [cv2.CAP_PROP_N_THREADS, 4])
        try:
            if video.get(7) != 191777 or abs(video.get(5)-60) > .01:
                raise ValueError("Expected the original Sharks recording")
            data = {n: extract(n, video, original[n]["window"], stance[n]["window"],
                               net, 0 if torch.cuda.is_available() else "cpu") for n in frames}
        finally:
            video.release()
        torch.save(data, path)
    data = torch.load(path, weights_only=True, map_location="cpu")
    if sorted(data) != frames:
        raise ValueError("Unexpected review frame set")
    return data


def training_examples(rows, cache):
    net = YOLO(str(ROOT / "yolo26n.pt"))
    batch, features = [], []
    for image, box in crops(rows, ROOT / "videos/sharks-arena.mp4", cache):
        h, w = image.shape[:2]
        l, t, r, b = box
        dx, dy = round(.04*w), round(.04*h)
        # Preserve the original center. Model slight detector under-cropping,
        # blur on movement and exposure variation, without rotating the table.
        batch.extend([(image, box), (cv2.GaussianBlur(image, (7, 7), 1.8), box),
                      (image[dy:h-dy, dx:w-dx], (l+dx, t+dy, r-dx, b-dy)),
                      (cv2.convertScaleAbs(image, alpha=1.18, beta=4), box)])
        if len(batch) == 32:
            imgs, boxes = zip(*batch)
            features.append(encode(net, imgs, boxes, 0 if torch.cuda.is_available() else "cpu"))
            batch.clear()
    if batch:
        raise ValueError("Unexpected number of training crops")
    return torch.cat(features).reshape(len(rows), 4, -1)


def score(model, records, features, labels, timing):
    rows = [(infer(*features[r["frame"]], model, timing), r["target"]) for r in records]
    m = assess(rows, records, labels, .5, timing["threshold"])
    # A classifier cannot assign a jersey to a player who has no matching proposal.
    m["unmatched_by_detector"] = sum(
        name != "other" and not any(overlap(box, d["box"])[0] >= .5 for d in r["window"][-1])
        for r in records for box, name in labels[r["frame"]])
    return m


def compact(metrics):
    return {k: v for k, v in metrics.items() if not k.endswith("disagreements")}


def improved(m, best):
    return (m["wrong"] <= best["wrong"] and m["other_as_player"] <= best["other_as_player"]
            and m["correct"] >= best["correct"] and m["aim"]["precision"] >= best["aim"]["precision"]
            and m["aim"]["f1"] >= best["aim"]["f1"]
            and (m["correct"] > best["correct"] or m["aim"]["f1"] > best["aim"]["f1"]
                 or m["wrong"] < best["wrong"] or m["other_as_player"] < best["other_as_player"]))


def perfect(m):
    return (m["correct"] == m["players"] and m["other_as_player"] == 0
            and m["aim"]["f1"] == 1)


def run(out, cache):
    cv2.setNumThreads(2)
    torch.set_num_threads(3)
    torch.manual_seed(2026)
    out.mkdir(parents=True, exist_ok=True)
    if (out/"selection.json").exists():
        raise FileExistsError("Use a new directory for each training run")
    base = torch.load(ROOT/"models/arena-players.pt", map_location="cpu", weights_only=True)
    if hashlib.sha256((ROOT/"yolo26n.pt").read_bytes()).hexdigest() != base["base_sha256"]:
        raise ValueError("Wrong encoder")
    with LABELS.open() as f:
        rows = list(csv.DictReader(f))
    train = [r for r in rows if r["split"] == "train"]
    labels = {}
    for r in rows:
        box = [int(r[k]) for k in ("left", "top", "right", "bottom")]
        labels.setdefault(int(r["frame"]), []).append((box, r["kit"]))
    original = load(ROOT/"runs/arena_jerseys/windows.jsonl")
    stance = load(ROOT/"runs/stance/windows.jsonl")
    timing = json.loads((ROOT/"results/arena-timing.json").read_text())
    val, test = [[original[n] for n in sorted(original) if original[n]["split"] == s]
                 for s in ("val", "test")]
    if not (len(train) == 560 and max(int(r["frame"]) for r in train) < val[0]["frame"]
            and val[-1]["frame"] < test[0]["frame"] and len(val) == 83 and len(test) == 167):
        raise ValueError("Unexpected training or review intervals")
    features = review_features(out, "val", original, stance)
    best = score(base, val, features, labels, timing)
    benchmark = json.loads((ROOT/"results/arena-cycles.json").read_text())["val"]["arena-players"]
    if any(best[k] != v for k, v in benchmark.items()):
        raise ValueError("Could not reproduce reference validation")
    print("reference", best, flush=True)
    report = dict(validation_reference=best, rounds=[], selected={"kit": 0, "aim": 0})
    x = training_examples(train, cache)
    y = dict(kit=torch.tensor([KITS.index(r["kit"]) for r in train]),
             aim=torch.tensor([int(r["aiming"]) for r in train]))
    cols = torch.arange(x.shape[-1])
    selected = dict(base)
    stale = 0
    # Independent regularized refits avoid reinforcing the preceding round's errors.
    for i in range(1, 19):
        if perfect(best) or stale >= 6:
            break
        aug = ((0, 1), (0, 2), (0, 3), (0, 1, 2, 3), (0, 1, 2), (0, 2, 3))[(i-1) % 6]
        data = x[:, list(aug)].flatten(0, 1)
        reg = (.03, .01, .1)[(i-1)//6]
        record = dict(round=i, views=list(aug), examples=len(data), reg=reg, accepted=[])
        for key in ("kit", "aim"):
            balance = (key == "aim" and i % 2 == 0) or (key == "kit" and i % 3 == 0)
            view = cols[:-24] if key == "aim" and i % 3 == 0 else cols
            head = fit(data, y[key].repeat_interleave(len(aug)), reg, view, False, balance)
            candidate = dict(selected, **{key: head})
            m = score(candidate, val, features, labels, timing)
            record[key] = dict(balanced=balance, columns=len(view), metrics=compact(m))
            if improved(m, best):
                best, selected = m, candidate
                report["selected"][key] = i
                record["accepted"].append(key)
        stale = 0 if record["accepted"] else stale + 1
        report["rounds"].append(record)
        print(i, record["accepted"], best["correct"], best["aim"]["f1"], flush=True)
    report["stop"] = "perfect validation" if perfect(best) else "plateau" if stale >= 6 else "limit"
    report["validation_selected"] = best
    torch.save(selected, out/"selected.pt")
    report["sha256"] = hashlib.sha256((out/"selected.pt").read_bytes()).hexdigest()
    (out/"selection.json").write_text(json.dumps(report, indent=2)+"\n")
    features = review_features(out, "test", original, stance)
    ref = score(base, test, features, labels, timing)
    if any(ref[k] != v for k, v in timing["test"].items()):
        raise ValueError("Could not reproduce later reference")
    result = score(selected, test, features, labels, timing)
    report.update(test_reference=ref, test_selected=result)
    (out/"report.json").write_text(json.dumps(report, indent=2)+"\n")
    print(report["stop"], report["selected"], compact(result), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cache", type=Path)
    run(**vars(p.parse_args()))
