"""Three cumulative training cycles on frozen YOLO features, with no test fitting."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.nn import functional as F
from ultralytics import YOLO
from arena_players import ROOT, KITS, encode, probabilities
from train_arena import LABELS, crops


def examples(rows, video, cache):
    for img,box in crops(rows,video,cache):
        l,t,r,b=box
        dark=cv2.LUT(img, np.uint8(255*(np.arange(256)/255)**1.42))
        flip=cv2.flip(img,1)
        # Broad partial shadow across the top of a jersey, preserving hue.
        gain=np.linspace(.45,1.1,img.shape[0],dtype=np.float32)[:,None,None]
        shadow=np.clip(img*gain,0,255).astype(np.uint8)
        yield img,box
        yield dark,box
        yield flip,(1920-r,t,1920-l,b)
        yield shadow,box


def update(head,x,y,epochs,lr):
    if "centers" in head:
        raise ValueError("Expected the published linear head")
    z=((x[:,head["cols"]]-head["mean"])/head["scale"]).clamp(-5,5)
    w=head["w"].clone().requires_grad_()
    b=head["b"].clone().requires_grad_()
    opt=torch.optim.AdamW([w,b],lr=lr,weight_decay=.01)
    def loss():
        return F.cross_entropy(z@w+b,y)
    before=loss().item()
    for _ in range(epochs):
        opt.zero_grad()
        loss().backward()
        opt.step()
    final=loss().item()
    if not np.isfinite(final):
        raise ArithmeticError("Nonfinite training loss")
    head.update(w=w.detach(),b=b.detach())
    return dict(start_loss=before,end_loss=final)


def train(args):
    torch.set_num_threads(3)
    cv2.setNumThreads(2)
    torch.manual_seed(2026)
    with LABELS.open() as f:
        rows=[r for r in csv.DictReader(f) if r["split"]=="train"]
    if len(rows)!=560 or max(int(r["frame"]) for r in rows)>=98760:
        raise ValueError("Unexpected training interval")
    params=torch.load(ROOT/"models/arena-players.pt",weights_only=True,map_location="cpu")
    base=ROOT/"yolo26n.pt"
    if params["base_sha256"]!=hashlib.sha256(base.read_bytes()).hexdigest():
        raise ValueError("Wrong encoder")
    args.out.mkdir(exist_ok=False,parents=True)
    net=YOLO(str(base))
    device=0 if torch.cuda.is_available() else "cpu"
    features,batch=[],[]
    for i,item in enumerate(examples(rows,args.video,args.cache),1):
        batch.append(item)
        if len(batch)==32 or i==len(rows)*4:
            images,boxes=zip(*batch)
            features.append(encode(net,images,boxes,device))
            batch=[]
        if i%448==0:
            print("encoded",i,flush=True)
    x=torch.cat(features).reshape(len(rows),4,-1)
    targets=dict(kit=torch.tensor([KITS.index(r["kit"]) for r in rows]),
                 aim=torch.tensor([int(r["aiming"]) for r in rows]))
    results=[]
    for cycle,(variant,lr) in enumerate([("darker",.001),("mirror",.0006),("shadow",.00035)],1):
        subset=x[:,:cycle+1].flatten(0,1)
        metrics=dict(cycle=cycle,added=variant,epochs=30,lr=lr,original_crops=len(rows),examples=len(subset))
        for key,y in targets.items():
            metrics[key]=update(params[key],subset,y.repeat_interleave(cycle+1),30,lr)
        checkpoint=args.out/f"cycle-{cycle}.pt"
        torch.save(params,checkpoint)
        metrics["sha256"]=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
        results.append(metrics)
        (args.out/"training.json").write_text(json.dumps(results,indent=2)+"\n")
        print(metrics,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video",type=Path,default=ROOT/"videos/sharks-arena.mp4")
    p.add_argument("--cache",type=Path)
    p.add_argument("--out",type=Path,required=True)
    train(p.parse_args())
