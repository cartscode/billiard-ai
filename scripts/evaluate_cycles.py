"""Compare player heads on identical cached proposals and original video pixels."""
import argparse
import csv
import json
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO
from arena_players import encode, probabilities, ROOT
from arena_timing import adjust_aim
from calibrate_shirts import assess
from calibrate_stance import check
from fuse_players import fuse
from player_tracks import PlayerTracks
from shirt_color import brightness, distinct
from train_arena import LABELS


def load(path):
    records=[json.loads(s) for s in path.read_text().splitlines()]
    check(records)
    return {r["frame"]:r for r in records}


def extract(n,video,original,stance,net,device):
    if not video.set(1,n-50):
        raise IOError(n)
    batch=[]
    indices=[]
    for j in range(51):
        if not video.grab():
            raise IOError(n)
        if j%10:
            continue
        ok,frame=video.retrieve()
        if not ok:
            raise IOError(n)
        a=brightness(frame,original[j//10])
        b=stance[j//10]
        indices.append((len(batch),a,b))
        for d in a+b:
            l,t,r,bottom=d["box"]
            batch.append((frame[t:bottom,l:r].copy(),d["box"]))
    if batch:
        crops,boxes=zip(*batch)
        return indices,encode(net,crops,boxes,device)
    return indices,None


def infer(indices,x,head,timing):
    if x is None:
        return []
    kits=probabilities(x,head["kit"]).tolist()
    aims=probabilities(x,head["aim"])[:,1].tolist()
    tracker=PlayerTracks()
    for i,(start,a,b) in enumerate(indices):
        people=[dict(p,kit_scores=kits[k],aim=aims[k]) for k,p in enumerate(a,start)]
        second=[dict(p,kit_scores=kits[k]) for k,p in enumerate(b,start+len(a))]
        tracked=tracker.update(fuse(people,second,.75),i/6)
    return adjust_aim(tracker,distinct(tracked,1,23),timing["model"])


def rank(m):
    a=m["aim"]
    return (a["precision"]>=.9,
            (m["correct"]-m["wrong"]-m["other_as_player"])/m["players"]+a["f1"],
            a["precision"])


def main(args):
    cv2.setNumThreads(2)
    torch.set_num_threads(3)
    device=0 if torch.cuda.is_available() else "cpu"
    original,stance=load(args.original),load(args.stance)
    net=YOLO(str(ROOT/"yolo26n.pt"))
    video=cv2.VideoCapture(str(args.video),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,4])
    if video.get(7)!=191777 or abs(video.get(5)-60)>.01:
        raise ValueError("Wrong source recording")
    labels={}
    with LABELS.open() as f:
        for row in csv.DictReader(f):
            box=[int(row[k]) for k in ("left","top","right","bottom")]
            labels.setdefault(int(row["frame"]),[]).append((box,row["kit"]))
    paths=[ROOT/"models/arena-players.pt"]+[args.run/f"cycle-{i}.pt" for i in (1,2,3)]
    models={p.stem:torch.load(p,map_location="cpu",weights_only=True) for p in paths}
    timing=json.loads((ROOT/"results/arena-timing.json").read_text())
    report={}
    try:
        for split in ("val","test"):
            records=[original[n] for n in sorted(original) if original[n]["split"]==split]
            results={key:[] for key in models}
            for i,rec in enumerate(records):
                n=rec["frame"]
                inds,x=extract(n,video,rec["window"],stance[n]["window"],net,device)
                for key,head in models.items():
                    results[key].append((infer(inds,x,head,timing),rec["target"]))
                if i%25==0:
                    print(split,i,flush=True)
            report[split]={}
            for key,rows in results.items():
                m=assess(rows,records,labels,.5,timing["threshold"])
                report[split][key]={k:v for k,v in m.items() if not k.endswith("disagreements")}
                print(split,key,m["correct"],m["wrong"],m["other_as_player"],m["aim"],flush=True)
            if split=="val":
                report["selected"]=max(models,key=lambda k:rank(report["val"][k]))
            (args.run/"comparison.json").write_text(json.dumps(report,indent=2)+"\n")
    finally:
        video.release()
    if report["test"]["arena-players"]!=timing["test"]:
        raise ValueError("Baseline did not reproduce. Inspect before promotion.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video",type=Path,default=ROOT/"videos/sharks-arena.mp4")
    p.add_argument("--original",type=Path,default=ROOT/"runs/arena_jerseys/windows.jsonl")
    p.add_argument("--stance",type=Path,default=ROOT/"runs/stance/windows.jsonl")
    p.add_argument("--run",type=Path,required=True)
    main(p.parse_args())
