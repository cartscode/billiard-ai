"""Compare paired jersey tracking with v2 on the same reviewed detections."""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from player_tracks import PlayerTracks, suggest, overlap
from shirt_color import combine, distinct
from calibrate_players import evaluate
from calibrate_stance import check


def tracked(records, color_weight, pair_strength, min_light=0):
    rows = []
    for record in records:
        tracker = PlayerTracks()
        for i, ds in enumerate(record["window"]):
            people = tracker.update(combine(ds, color_weight), i/6)
        rows.append((distinct(people, pair_strength, min_light), record["target"]))
    return rows


def assess(rows, records, labels, jersey, stance):
    right = wrong = missing = staff = staff_calls = 0
    aim_errors = []
    identity_errors = []
    for (people,target),record in zip(rows,records):
        selected, call = suggest(people, jersey, stance)
        if call != target:
            aim_errors.append(dict(frame=record["frame"],seconds=record["frame"]/60,
                                   expected=target,predicted=call))
        truths = labels[record["frame"]]
        # Book each proposal at most once, even when people overlap.
        matches, used = {}, set()
        for iou,i,j in sorted(((overlap(box, d["box"])[0],i,j)
                               for i,(box,name) in enumerate(truths)
                               for j,d in enumerate(selected)), reverse=True):
            if iou >= .5 and i not in matches and j not in used:
                matches[i] = selected[j]["kit"]
                used.add(j)
        for i,(box,name) in enumerate(truths):
            predicted = matches.get(i)
            if predicted != name and (name != "other" or predicted in ("lime","yellow")):
                identity_errors.append(dict(frame=record["frame"],seconds=record["frame"]/60,
                                            expected=name,predicted=predicted))
            if name == "other":
                staff += 1
                staff_calls += predicted in ("lime","yellow")
            elif predicted == name:
                right += 1
            elif predicted in ("lime","yellow"):
                wrong += 1
            else:
                missing += 1
    return dict(players=right+wrong+missing, correct=right, wrong=wrong, missed=missing,
                other=staff, other_as_player=staff_calls, aim=evaluate(rows,jersey,stance),
                aim_disagreements=aim_errors, identity_disagreements=identity_errors)


def calibrate(data, out):
    records = [json.loads(line) for line in data.read_text().splitlines()]
    check(records)
    with np.load(data.with_name("shirts.npz"),allow_pickle=False) as head:
        min_light = float(head["min_light"])
    labels = {}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            box = [int(row[k]) for k in ("left","top","right","bottom")]
            labels.setdefault(int(row["frame"]),[]).append((box,row["kit"]))
    val, test = [[r for r in records if r["split"]==s] for s in ("val","test")]
    base = dict(color_weight=0, pair_strength=0)
    def assess_split(split, policy):
        return assess(tracked(split, **policy), split, labels, .5, .75)
    baseline = assess_split(val, base)
    candidates = []
    for weight in (0, .25, .5, .75):
        for strength in (0, .75, 1):
            policy = dict(color_weight=weight,pair_strength=strength,min_light=min_light)
            metrics = assess_split(val, policy)
            aim = metrics["aim"]
            rank = (aim["precision"] >= .9 and aim["f1"] >= baseline["aim"]["f1"],
                    metrics["correct"]-metrics["wrong"]-metrics["other_as_player"],
                    aim["f1"], -metrics["wrong"], -weight)
            candidates.append((rank,policy,metrics))
    _, chosen, metrics = max(candidates, key=lambda r:r[0])
    result = dict(policy=dict(jersey=.5,stance=.75,crop_weight=0,detector_weight=.75,**chosen),
                  baseline_val=baseline, val=metrics, baseline_test=assess_split(test,base),
                  test=assess_split(test,chosen),
                  without_guard=assess_split(test,dict(chosen,min_light=0)))
    for key in ("baseline_val","val","baseline_test","test"):
        print(key, {k:v for k,v in result[key].items() if not k.endswith("_disagreements")})
    print("Policy", chosen)
    result["validation_trials"] = [dict(**p, correct=m["correct"], wrong=m["wrong"],
                                         missed=m["missed"], other_as_player=m["other_as_player"],
                                         aim_f1=m["aim"]["f1"]) for _,p,m in candidates]
    out.write_text(json.dumps(result,indent=2)+"\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data",type=Path)
    p.add_argument("out",type=Path)
    calibrate(**vars(p.parse_args()))
