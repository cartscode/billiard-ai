"""Compare end-to-end aiming suggestions with the reviewed sample of arena frames."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import cv2
from arena_players import ROOT, ArenaPlayers, pick_shooter


def evaluate(video, out, weights):
    with Path(__file__).with_name("arena_labels.csv").open() as labels:
        rows = [r for r in csv.DictReader(labels) if r["split"]=="test"]
    positive = {int(r["frame"]): r["kit"] for r in rows if r["aiming"]=="1"}
    assert sum(r["aiming"]=="1" for r in rows)==len(positive)
    frames=sorted({int(r["frame"]) for r in rows})
    model=ArenaPlayers(weights)
    cap=cv2.VideoCapture(str(video))
    if not cap.isOpened() or cap.get(7)!=191777 or abs(cap.get(5)-60)>.01:
        raise ValueError("Expected the original Sharks recording")
    counts=Counter()
    out.mkdir(exist_ok=False,parents=True)
    try:
        with (out/"predictions.jsonl").open("w") as stream:
            for n in frames:
                if not cap.set(1,n): raise IOError(n)
                ok, im=cap.read()
                if not ok: raise IOError(n)
                people=model.predict(im)
                prediction=pick_shooter(people)
                target=positive.get(n)
                if prediction is None:
                    key="missed" if target else "correct_idle"
                elif prediction==target:
                    key="correct_player"
                else:
                    key="wrong_player" if target else "false_alarm"
                counts[key]+=1
                stream.write(json.dumps(dict(frame=n,actual=target,prediction=prediction,
                                             outcome=key,people=people))+"\n")
    finally:
        cap.release()
    correct=counts["correct_player"]
    calls=correct+counts["false_alarm"]+counts["wrong_player"]
    values=dict(frames=len(frames), labeled_aim=len(positive), suggestions=calls,
                correct_player=correct,wrong_player=counts["wrong_player"],
                false_alarm=counts["false_alarm"],missed=counts["missed"],
                correct_idle=counts["correct_idle"], precision=correct/max(1,calls),
                recall=correct/max(1,len(positive)))
    (out/"metrics.json").write_text(json.dumps(values,indent=2))
    print(values)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("video",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--weights",type=Path,default=ROOT/"models/arena-players.pt")
    evaluate(**vars(p.parse_args()))
