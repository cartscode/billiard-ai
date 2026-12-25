"""Fit random forests on train only and select the blend using validation only."""
import argparse
import csv
import json
from pathlib import Path
import cv2
import numpy as np
from arena_forest import Forest, adjust, features
from calibrate_shirts import tracked, assess
from calibrate_stance import check
from shirt_color import brightness, distinct


def fit(labels, cache, out):
    x,kit,aim = [],[],[]
    for n,rows in sorted(labels.items()):
        if rows[0]["split"]!="train":
            continue
        image=cv2.imread(str(cache/f"{(n-120)//360}.jpg"))
        if image is None:
            raise ValueError(f"Missing training image at frame {n}")
        for d in rows:
            assert d["split"]=="train"
            x.append(features(image,d["box"]))
            kit.append(("other","lime","yellow").index(d["kit"]))
            aim.append(int(d["aiming"]))
    if len(x)!=560:
        raise ValueError("Unexpected training count")
    x=np.stack(x)
    cv2.setRNGSeed(46)
    for key,y in (("kit",kit),("aim",aim)):
        model=cv2.ml.RTrees_create()
        model.setMaxDepth(12)
        model.setMinSampleCount(4)
        model.setActiveVarCount(15)
        model.setTermCriteria((cv2.TERM_CRITERIA_MAX_ITER,160,0))
        if not model.train(x,cv2.ml.ROW_SAMPLE,np.asarray(y,np.int32)):
            raise RuntimeError(key)
        model.save(str(out/f"arena-{key}.xml"))
        print(key,len(x),"training labels",flush=True)


def score(s, labels, policy, errors=False):
    samples=[]
    for r,people,kit,aim in s:
        p=adjust(people,kit,aim,policy)
        samples.append((distinct(p,policy["pair_strength"],policy["min_light"]),r["target"]))
    metrics=assess(samples,[row[0] for row in s],labels,policy["jersey"],policy["stance"])
    return {k:v for k,v in metrics.items() if errors or not k.endswith("disagreements")}


def select(samples,labels,base):
    trials=[]
    for kit in (0,.35,.65,1):
        for aim in (0,.35,.65,1):
            for threshold in (.45,.55,.65,.75):
                policy=dict(base,kit_mix=kit,aim_mix=aim,stance=threshold)
                m=score(samples,labels,policy)
                a=m["aim"]
                # Prefer high precision, then the joint quality of identities and aims.
                identity=(m["correct"]-m["wrong"]-m["other_as_player"])/m["players"]
                rank=(a["precision"]>=.9,identity+a["f1"],identity,a["precision"],
                      -abs(threshold-.75),-kit-aim)
                trials.append((rank,policy,m))
    return max(trials,key=lambda row:row[0])[1:]


def run(args):
    cv2.setNumThreads(2)
    args.out.mkdir(exist_ok=False,parents=True)
    labels={}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            row["box"]=[int(row[k]) for k in ("left","top","right","bottom")]
            labels.setdefault(int(row["frame"]),[]).append(row)
    fit(labels,args.cache,args.out)
    truth={n:[(r["box"],r["kit"]) for r in rows] for n,rows in labels.items()}
    forest=Forest(args.out)
    streams={}
    for name,path in (("v3",args.v3),("joint",args.joint)):
        data=[json.loads(s) for s in path.read_text().splitlines()]
        check(data)
        streams[name]={r["frame"]:(r,people) for r,(people,_) in zip(data,tracked(data,0,0))}
    report={}
    video=None
    if not args.raw:
        video=cv2.VideoCapture(str(args.video))
        if video.get(7)!=191777 or abs(video.get(5)-60)>.01:
            raise ValueError("Expected original Sharks video")
    for split in ("val","test"):
        samples={key:[] for key in streams}
        for n in sorted(streams["v3"]):
            if labels[n][0]["split"]!=split:
                continue
            if args.raw:
                frame=cv2.imread(str(args.raw/f"{n}.png"))
            else:
                if not video.set(1,n):
                    raise IOError(n)
                _,frame=video.read()
            if frame is None:
                raise IOError(n)
            for name,index in streams.items():
                r,people=index[n]
                people=brightness(frame,people)
                samples[name].append((r,people,*forest.votes(frame,people)))
        for name,rows in samples.items():
            base=dict(kit_mix=0,aim_mix=0,stance=.75,jersey=.5,
                      pair_strength=int(name=="v3"),min_light=23)
            if split=="val":
                policy,metrics=select(rows,truth,base)
                report[name]=dict(policy=policy,val=metrics,baseline_val=score(rows,truth,base))
            else:
                policy=report[name]["policy"]
                metrics=score(rows,truth,policy)
                report[name].update(test=metrics,baseline_test=score(rows,truth,base))
                errors=score(rows,truth,policy,errors=True)
                (args.out/f"{name}-review.json").write_text(json.dumps(errors,indent=2))
            print(name,split,policy,metrics,flush=True)
        (args.out/"metrics.json").write_text(json.dumps(report,indent=2)+"\n")
    if video:
        video.release()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache",type=Path,default=Path("runs/player_review/frames"))
    p.add_argument("--raw",type=Path)
    p.add_argument("--video",type=Path,default=Path("videos/sharks-arena.mp4"))
    p.add_argument("--v3",type=Path,default=Path("runs/shirts-final/windows.jsonl"))
    p.add_argument("--joint",type=Path,default=Path("runs/joint-live/benchmark/windows.jsonl"))
    p.add_argument("--out",type=Path,default=Path("runs/forest/model"))
    run(p.parse_args())
