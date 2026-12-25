"""Cross-fit a temporal aiming calibrator on the 83 validation windows."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
from arena_timing import evidence, adjust_aim
from calibrate_shirts import assess
from calibrate_stance import check
from player_tracks import PlayerTracks, overlap
from shirt_color import distinct


def prepare(record):
    tracker = PlayerTracks()
    for i,frame in enumerate(record["window"]):
        people = tracker.update(frame,i/6)
    return tracker,distinct(people,1,23),record


def train(samples, labels, config):
    if config["type"]!="ridge":
        return config
    x,y=[],[]
    for tracker,people,r in samples:
        for p in people:
            if p["kit"]=="other":
                continue
            iou,kit = max((overlap(p["box"],box)[0],name) for box,name in labels[r["frame"]])
            if iou < .5 or kit=="other":
                continue
            x.append(evidence(tracker,p)+[1])
            y.append(int(kit==r["target"]))
    x=np.asarray(x)
    w=np.zeros(x.shape[1])
    penalty=np.diag([config["reg"]]*(len(w)-1)+[0.])
    for _ in range(40):
        prob=1/(1+np.exp(-np.clip(x@w,-30,30)))
        gradient=x.T@(prob-y)+penalty@w
        hessian=x.T@((prob*(1-prob))[:,None]*x)+penalty
        step=np.linalg.solve(hessian,gradient)
        w-=step
        if np.max(np.abs(step))<1e-7:
            break
    return dict(**config,weights=w[:-1].tolist(),bias=float(w[-1]),training_boxes=len(x))


def predict(samples,model):
    return [(adjust_aim(tracker,people,model),record["target"]) for tracker,people,record in samples]


def metrics(samples,rows,labels,threshold):
    report=assess(rows,[r for _,_,r in samples],labels,.5,threshold)
    return {k:v for k,v in report.items() if not k.endswith("disagreements")}


def main(data,out):
    records=[json.loads(line) for line in data.read_text().splitlines()]
    check(records)
    labels={}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            box=[int(row[k]) for k in ("left","top","right","bottom")]
            labels.setdefault(int(row["frame"]),[]).append((box,row["kit"]))
    val=[prepare(r) for r in sorted(records,key=lambda r:r["frame"]) if r["split"]=="val"]
    candidates=[dict(type="original")]+[dict(type="recent",current=w) for w in (.5,.8,1.)]
    candidates.extend(dict(type="ridge",reg=r) for r in (.1,1.,10.))
    trials=[]
    for config in candidates:
        rows=[]
        for start in range(0,len(val),17):
            # Blocked validation with one sample of separation on either side.
            training=val[:max(0,start-1)]+val[start+18:]
            rows.extend(predict(val[start:start+17],train(training,labels,config)))
        for threshold in (.45,.55,.65,.75,.85):
            m=metrics(val,rows,labels,threshold)["aim"]
            rank=(m["precision"]>=.90,m["f1"],m["precision"],-abs(threshold-.75))
            trials.append((rank,config,threshold,m))
    _,config,threshold,oof=max(trials,key=lambda item:item[0])
    model=train(val,labels,config)
    test=[prepare(r) for r in records if r["split"]=="test"]
    old=dict(type="original")
    result=dict(model=model,threshold=threshold,validation_oof=oof,
        baseline=metrics(test,predict(test,old),labels,.75),
        test=metrics(test,predict(test,model),labels,threshold))
    out.write_text(json.dumps(result,indent=2)+"\n")
    print(result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("data",type=Path)
    p.add_argument("out",type=Path)
    main(**vars(p.parse_args()))
