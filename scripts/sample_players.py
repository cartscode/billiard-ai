"""Collect short, past-only windows for validation and test on the arena camera."""
import csv
import json
from pathlib import Path
import argparse
import cv2
import torch
from arena_players import ROOT, ArenaPlayers


def collect(video, out, weights, stance_model=None, crop_model=None, *, model=None):
    cv2.setNumThreads(2)
    torch.set_num_threads(4)
    with Path(__file__).with_name("arena_labels.csv").open() as labels:
        rows = [r for r in csv.DictReader(labels) if r["split"] in ("val","test")]
    targets = {int(r["frame"]):r["kit"] for r in rows if r["aiming"]=="1"}
    if model is None and stance_model:
        from stance_players import StancePlayers
        model = StancePlayers(weights, detector=stance_model, crops=crop_model)
    elif model is None:
        model = ArenaPlayers(weights)
    cap = cv2.VideoCapture(str(video),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,5])
    if not cap.isOpened() or cap.get(7)!=191777 or abs(cap.get(5)-60)>.01:
        raise ValueError("Use the original 60 fps Sharks recording")
    with out.open("x") as f:
        for count,(n,split) in enumerate(sorted({(int(r["frame"]),r["split"]) for r in rows})):
            if not cap.set(1,n-50):
                raise IOError(n)
            window=[]
            for j in range(51):
                if not cap.grab():
                    raise IOError(n)
                if j%10==0:
                    ok,frame=cap.retrieve()
                    if not ok: raise IOError(n)
                    window.append(model.predict(frame))
            f.write(json.dumps(dict(frame=n,split=split,target=targets.get(n),window=window))+"\n")
            if count%25==0:
                f.flush()
                print(count, split,flush=True)
    cap.release()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("video",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--weights",type=Path,default=ROOT/"models/arena-players.pt")
    p.add_argument("--stance-model",type=Path)
    p.add_argument("--crop-model",type=Path,default=ROOT/"models/arena-crops.pt")
    collect(**vars(p.parse_args()))
