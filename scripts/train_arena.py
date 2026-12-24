"""Train two small classifiers on reviewed arena crops. Run from repository root."""
import argparse
import csv
import hashlib
from itertools import groupby
import json
from pathlib import Path
import cv2
import torch
from torch.nn import functional as F
from ultralytics import YOLO
from arena_players import ROOT, KITS, encode, probabilities

LABELS = Path(__file__).with_name("arena_labels.csv")


def crops(rows, video, cache):
    cap = cv2.VideoCapture(str(video)) if not cache else None
    try:
        for n, group in groupby(rows, key=lambda r:int(r["frame"])):
            if cache:
                frame = cv2.imread(str(cache/f"{(n-120)//360}.jpg"))
            else:
                cap.set(1,n)
                ok, frame = cap.read()
                if not ok:
                    raise ValueError(n)
                # The review queue stores 95-quality JPEGs.
                frame = cv2.imdecode(cv2.imencode(".jpg", frame, [1,95])[1], 1)
            if frame is None or frame.shape[:2] != (1080,1920):
                raise ValueError(f"Check frame {n} in the arena recording")
            for row in group:
                l,t,r,b = (int(row[k]) for k in ("left","top","right","bottom"))
                if not 0 <= l < r <= 1920 or not 0 <= t < b <= 1080:
                    raise ValueError(row)
                yield frame[t:b,l:r].copy(),(l,t,r,b)
    finally:
        if cap: cap.release()


def fit(x, y, reg, cols, rbf, balance):
    x = x[:,cols]
    mean, scale = x.mean(0), x.std(0).clamp_min(.01)
    x = ((x-mean)/scale).clamp(-5,5)
    head=dict(mean=mean, scale=scale, cols=cols)
    if rbf:
        head.update(centers=x, bandwidth=float(x.shape[1]))
        x=torch.exp(-torch.cdist(x,x).square()/head["bandwidth"])
    weight=y.bincount().float().reciprocal() if balance else None
    w = torch.zeros((x.shape[1], int(y.max())+1), requires_grad=True)
    b = torch.zeros(w.shape[1], requires_grad=True)
    opt = torch.optim.LBFGS([w,b], max_iter=120, line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        loss = F.cross_entropy(x @ w + b, y, weight=weight) + reg*w.square().sum()
        loss.backward()
        return loss
    opt.step(closure)
    return dict(w=w.detach(), b=b.detach(), **head)


def summary(probs, y, names):
    conf, pred = probs.max(1)
    n = len(names)
    matrix = torch.bincount(y*n+pred, minlength=n*n).reshape(n,n)
    keep = conf >= .75
    return dict(samples=len(y), correct=int((pred==y).sum()), classes=names,
                accuracy=float((pred==y).float().mean()), matrix_true_by_pred=matrix.tolist(),
                accepted=int(keep.sum()), correct_accepted=int(((pred==y)&keep).sum()))


def train(video, cache, out, base):
    torch.set_num_threads(4)
    cv2.setNumThreads(2)
    out.mkdir(exist_ok=False, parents=True)
    with LABELS.open() as f: rows=list(csv.DictReader(f))
    split = {s:torch.tensor([r["split"]==s for r in rows]) for s in ("train","val","test")}
    idx = torch.tensor([int(r["frame"]) for r in rows])
    if not (idx[split["train"]].max()<idx[split["val"]].min() and
            idx[split["val"]].max()<idx[split["test"]].min() and
            sum(int(m.sum()) for m in split.values())==len(rows)):
        raise ValueError("Chronological splits required")
    net=YOLO(str(base))
    device = 0 if torch.cuda.is_available() else "cpu"
    batch, features = [], []
    for i,c in enumerate(crops(rows,video,cache)):
        batch.append(c)
        if len(batch)==32 or i+1==len(rows):
            images, boxes = zip(*batch)
            features.append(encode(net,images,boxes,device))
            batch=[]
            if i%256==255: print(i+1,flush=True)
    x=torch.cat(features)
    assert len(x)==len(rows) and torch.isfinite(x).all()
    params=dict(base_sha256=hashlib.sha256(base.read_bytes()).hexdigest())
    report=dict(**params, labels_sha256=hashlib.sha256(LABELS.read_bytes()).hexdigest(),
                split_sizes={s:int(k.sum()) for s,k in split.items()})
    tr,va=split["train"],split["val"]
    kit=torch.tensor([KITS.index(r["kit"]) for r in rows])
    pose=torch.tensor([int(r["aiming"]) for r in rows])
    for key,y,names in [("kit",kit,KITS),("aim",pose,("other","aiming"))]:
        options=[]
        cols=torch.arange(x.shape[1])
        views = {"jersey":cols[-24:]} if key=="kit" else {"position":cols[-40:-24]}
        views["combined"]=cols
        for view,columns in views.items():
            for rbf in [False,True]:
                for balance in [False,True]:
                    for reg in [.001,.01,.1]:
                        head=fit(x[tr],y[tr],reg,columns,rbf,balance)
                        p=probabilities(x[va],head)
                        pred=p.argmax(1)
                        scores=[2*float(((pred==i)&(y[va]==i)).sum())/
                                max(1,int((pred==i).sum()+(y[va]==i).sum())) for i in range(len(names))]
                        score=sum(scores)/len(scores) if key=="kit" else scores[1]
                        criterion=(-score,float(F.nll_loss(p.clamp_min(1e-8).log(),y[va])))
                        options.append((criterion,dict(view=view,reg=reg,rbf=rbf,balance=balance),head))
        _,report[key],head=min(options,key=lambda v:v[0])
        params[key]=head
    torch.save(params,out/"arena-players.pt")
    for key,y,names in [("kit",kit,KITS),("aim",pose,("other","aiming"))]:
        p=probabilities(x,params[key])
        for s,mask in split.items():
            report[key][s]=summary(p[mask],y[mask],names)
        print(key,report[key]["test"],flush=True)
    (out/"metrics.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--video",type=Path,default=ROOT/"videos/sharks-arena.mp4")
    p.add_argument("--cache",type=Path)
    p.add_argument("--out",type=Path,default=ROOT/"runs/arena_players")
    p.add_argument("--base",type=Path,default=ROOT/"yolo26n.pt")
    train(**vars(p.parse_args()))
