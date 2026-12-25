"""Compare a single-pass player detector to v3 on the same past-only windows."""
import argparse
import csv
import json
from pathlib import Path
import torch
import cv2
from live_players import Joint
from calibrate_shirts import tracked, assess
from calibrate_stance import check
from sample_players import collect
from arena_players import ROOT


def evaluate(video, weights, out):
    out.mkdir(parents=True, exist_ok=False)
    data = out/"windows.jsonl"
    net = Joint(weights,0 if torch.cuda.is_available() else "cpu")
    collect(video,data,None,model=net)
    records = [json.loads(line) for line in data.read_text().splitlines()]
    check(records)
    labels = {}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for r in csv.DictReader(f):
            labels.setdefault(int(r["frame"]),[]).append((
                [int(r[k]) for k in ("left","top","right","bottom")],r["kit"]))
    report = dict(weights=weights.name,policy=dict(jersey=.5,stance=.75))
    for split in ("val","test"):
        samples = [r for r in records if r["split"]==split]
        metrics = assess(tracked(samples,0,0),samples,labels,.5,.75)
        report[split] = {k:v for k,v in metrics.items() if not k.endswith("disagreements")}
        print(split, report[split],flush=True)
    (out/"metrics.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video",type=Path,default=ROOT/"videos/sharks-arena.mp4")
    p.add_argument("--weights",type=Path,default=ROOT/"runs/joint-live/detector/weights/best.pt")
    p.add_argument("--out",type=Path,default=ROOT/"runs/joint-live/benchmark")
    evaluate(**vars(p.parse_args()))
