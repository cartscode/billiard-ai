"""Train a color-only jersey head, then cache past-only detections from the original recording."""
import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from train_arena import crops, LABELS, KITS, fit, probabilities
from fuse_players import fuse
from shirt_color import describe, refine, light, brightness
from calibrate_stance import check


def train(cache, video, out):
    with LABELS.open() as f:
        rows = [r for r in csv.DictReader(f) if r["split"] in ("train","val")]
    features, levels = [], []
    for row,(image,_) in zip(rows,crops(rows,video,cache),strict=True):
        features.append(describe(image))
        if row["split"]=="train" and row["kit"]!="other":
            levels.append(light(image))
    x = torch.from_numpy(np.stack(features))
    y = torch.tensor([KITS.index(r["kit"]) for r in rows])
    tr = torch.tensor([r["split"]=="train" for r in rows])
    trials = []
    for reg in [.001,.01,.1]:
        head = fit(x[tr], y[tr], reg, torch.arange(x.shape[1]), False, False)
        pred = probabilities(x[~tr],head)
        loss = float(torch.nn.functional.nll_loss(pred.clamp_min(1e-8).log(),y[~tr]))
        trials.append((loss,reg,head,int((pred.argmax(1)==y[~tr]).sum())))
    loss,reg,head,correct = min(trials, key=lambda r:r[0])
    print("Training crops",int(tr.sum()),"validation correct",correct,"of",int((~tr).sum()),"reg",reg,flush=True)
    weights = {k:head[k].numpy() for k in ("mean","scale","w","b")}
    np.savez(out/"shirts.npz",reg=reg,min_light=min(levels),**weights)
    return weights


def collect(args, head):
    original, stance = [[json.loads(line) for line in p.read_text().splitlines()]
                        for p in (args.original,args.stance)]
    check(original)
    check(stance)
    camera = cv2.VideoCapture(str(args.video),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,5])
    if not camera.isOpened() or camera.get(7)!=191777 or abs(camera.get(5)-60)>.01:
        raise ValueError("Expected the 60 fps Sharks recording")
    try:
        with (args.out/"windows.jsonl").open("x") as dest:
            for count,(a,b) in enumerate(zip(original,stance)):
                n = a["frame"]
                if n!=b["frame"] or not camera.set(1,n-50):
                    raise ValueError(n)
                window = []
                for j in range(51):
                    if not camera.grab():
                        raise IOError(n)
                    if j%10 == 0:
                        ok,frame = camera.retrieve()
                        if not ok:
                            raise IOError(n)
                        people = fuse(a["window"][j//10],b["window"][j//10],.75)
                        window.append(refine(frame, brightness(frame,people), head))
                dest.write(json.dumps(dict(a,window=window))+"\n")
                if count%25==0:
                    dest.flush()
                    print(count,flush=True)
    finally:
        camera.release()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path)
    p.add_argument("--video", type=Path, default=Path("videos/sharks-arena.mp4"))
    p.add_argument("--original", type=Path, default=Path("runs/arena_jerseys/windows.jsonl"))
    p.add_argument("--stance", type=Path, default=Path("runs/stance/windows.jsonl"))
    p.add_argument("--out", type=Path, default=Path("runs/shirts"))
    args = p.parse_args()
    args.out.mkdir(exist_ok=False, parents=True)
    cv2.setNumThreads(2)
    torch.set_num_threads(3)
    collect(args,train(args.cache,args.video,args.out))
