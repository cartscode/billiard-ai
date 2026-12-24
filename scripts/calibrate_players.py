"""Choose a confidence policy on validation and evaluate on later sampled frames."""
import argparse
import json
from pathlib import Path
if __package__:
    from .player_tracks import PlayerTracks, suggest
else:
    from player_tracks import PlayerTracks, suggest


def evaluate(rows, jersey, stance):
    correct=wrong=false=missed=idle=0
    for people,target in rows:
        _,pred=suggest(people,jersey,stance)
        if pred is None:
            if target: missed+=1
            else: idle+=1
        elif pred==target: correct+=1
        elif target: wrong+=1
        else: false+=1
    total=correct+wrong+missed
    calls=correct+wrong+false
    return dict(frames=len(rows),labeled_aim=total,suggestions=calls,correct_player=correct,
                wrong_player=wrong,false_alarm=false,missed=missed,correct_idle=idle,
                precision=correct/max(calls,1),recall=correct/max(total,1),
                f1=2*correct/max(total+calls,1))


def select(rows):
    options=[]
    for jersey in [.5,.6,.7,.75,.8,.9]:
        for stance in [.4,.5,.6,.65,.7,.75,.8,.85]:
            metrics=evaluate(rows,jersey,stance)
            rank=(metrics["precision"]>=.9,metrics["f1"],metrics["precision"],jersey,stance)
            options.append((rank,dict(jersey=jersey,stance=stance),metrics))
    return max(options,key=lambda item:item[0])[1:]


def calibrate(data,out):
    samples={"val":[],"test":[]}
    for line in data.read_text().splitlines():
        record=json.loads(line)
        tracker=PlayerTracks()
        if len(record["window"])!=6: raise ValueError("Incomplete window")
        for i,dets in enumerate(record["window"]):
            smooth=tracker.update(dets,i/6)
        samples[record["split"]].append((smooth,record["target"]))
    if (len(samples["val"]),len(samples["test"]))!=(83,167):
        raise ValueError("Missing reviewed samples")
    policy,val=select(samples["val"])
    report=dict(policy=policy,val=val,test=evaluate(samples["test"],**policy))
    out.write_text(json.dumps(report,indent=2)+"\n")
    print(report)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path)
    parser.add_argument("out",type=Path)
    calibrate(**vars(parser.parse_args()))
