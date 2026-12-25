"""Evaluate a continued stance detector with fixed live decision thresholds."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import cv2
import torch

from arena_players import ROOT
from arena_timing import adjust_aim
from calibrate_shirts import assess
from evaluate_cycles import load
from fuse_players import fuse
from player_tracks import PlayerTracks
from repeat_players import compact, improved
from shirt_color import brightness, distinct
from stance_players import StancePlayers
from train_arena import LABELS


def paired(first, second, timing):
    tracker = PlayerTracks()
    for j, (a, b) in enumerate(zip(first, second, strict=True)):
        people = tracker.update(fuse(a, b, .75), j/6)
    return adjust_aim(tracker, distinct(people, 1, 23), timing["model"])


def evaluate(weights, out):
    cv2.setNumThreads(2)
    torch.set_num_threads(3)
    timing = json.loads((ROOT/"results/arena-timing.json").read_text())
    previous = json.loads((ROOT/"results/arena-cycles.json").read_text())
    original = load(ROOT/"runs/arena_jerseys/windows.jsonl")
    stance = load(ROOT/"runs/stance/windows.jsonl")
    labels = {}
    with LABELS.open() as f:
        for r in csv.DictReader(f):
            box = [int(r[k]) for k in ("left", "top", "right", "bottom")]
            labels.setdefault(int(r["frame"]), []).append((box, r["kit"]))
    model = StancePlayers(detector=weights, crops=None)
    video = cv2.VideoCapture(str(ROOT/"videos/sharks-arena.mp4"), cv2.CAP_FFMPEG,
                             [cv2.CAP_PROP_N_THREADS, 4])
    if video.get(7) != 191777 or abs(video.get(5)-60) > .01:
        raise ValueError("Use the original arena file")
    report = dict(sha256=hashlib.sha256(weights.read_bytes()).hexdigest())
    try:
        for split in ("val", "test"):
            records = [original[n] for n in sorted(original) if original[n]["split"] == split]
            ref, trial = [], []
            for i, rec in enumerate(records):
                n = rec["frame"]
                if not video.set(1, n-50):
                    raise IOError(n)
                first, second = [], []
                for j in range(51):
                    if not video.grab():
                        raise IOError(n)
                    if j % 10:
                        continue
                    ok, frame = video.retrieve()
                    if not ok:
                        raise IOError(n)
                    first.append(brightness(frame, rec["window"][j//10]))
                    second.append(model.predict(frame))
                ref.append((paired(first, stance[n]["window"], timing), rec["target"]))
                trial.append((paired(first, second, timing), rec["target"]))
                if i % 20 == 0:
                    print(split, i, flush=True)
            baseline = assess(ref, records, labels, .5, timing["threshold"])
            if compact(baseline) != previous[split]["arena-players"]:
                raise ValueError(f"Reference did not reproduce on {split}: {compact(baseline)}")
            candidate = assess(trial, records, labels, .5, timing["threshold"])
            report[split] = dict(reference=compact(baseline), candidate=candidate)
            if split == "val":
                report["selected"] = "continued" if improved(candidate, baseline) else "original"
            out.write_text(json.dumps(report, indent=2)+"\n")
            print(report["selected"], split, compact(candidate), flush=True)
            if report["selected"] == "original":
                break
    finally:
        video.release()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--weights", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    evaluate(**vars(p.parse_args()))
