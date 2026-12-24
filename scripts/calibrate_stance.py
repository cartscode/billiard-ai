"""Choose a posture blend on validation, then score it on the later time interval."""
import argparse
import csv
import json
from pathlib import Path

if __package__:
    from .fuse_players import fuse
    from .calibrate_players import evaluate, select
    from .player_tracks import PlayerTracks, suggest
else:
    from fuse_players import fuse
    from calibrate_players import evaluate, select
    from player_tracks import PlayerTracks, suggest


def check(records):
    expected = {}
    with Path(__file__).with_name("arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            if row["split"] in ("val", "test"):
                key = (row["split"], int(row["frame"]))
                expected.setdefault(key, None)
                if row["aiming"] == "1":
                    expected[key] = row["kit"]
    for rec in records:
        key = (rec["split"], rec["frame"])
        if len(rec["window"]) != 6 or key not in expected or rec["target"] != expected.pop(key):
            raise ValueError(f"Incorrect or duplicate evaluation sample {key}")
    if expected:
        raise ValueError("Missing evaluation samples")


def tracked(records, weight, detector_weight=None):
    if __package__:
        from .stance_players import blend
    else:
        from stance_players import blend
    rows = []
    for rec in records:
        tracker = PlayerTracks()
        for i, detections in enumerate(rec["window"]):
            combined = blend(detections, weight)
            if detector_weight is not None:
                combined = fuse(rec["original"][i], combined, detector_weight)
            people = tracker.update(combined, i/6)
        rows.append((people, rec["target"]))
    return rows


def calibrate(data, out, original=None):
    records = [json.loads(line) for line in data.read_text().splitlines()]
    check(records)
    if original:
        baseline = [json.loads(line) for line in original.read_text().splitlines()]
        check(baseline)
        windows = {r["frame"]:r["window"] for r in baseline}
        for rec in records:
            rec["original"] = windows[rec["frame"]]
    val = [r for r in records if r["split"] == "val"]
    test = [r for r in records if r["split"] == "test"]
    options = []
    for weight in (0, .25, .5, .75, 1):
        policy, metrics = select(tracked(val, weight))
        options.append(dict(policy=dict(**policy, crop_weight=weight), val=metrics))
    if original:
        for weight in (0, .5):
            for detector_weight in (.25, .5, .75):
                policy, metrics = select(tracked(val, weight, detector_weight))
                options.append(dict(policy=dict(**policy, crop_weight=weight,
                                                detector_weight=detector_weight), val=metrics))

    def rank(result):
        m = result["val"]
        return m["precision"] >= .9, m["f1"], m["precision"], -abs(result["policy"]["crop_weight"]-.5)

    choice = max(options, key=rank)
    thresholds = choice["policy"].copy()
    rows = tracked(test, thresholds.pop("crop_weight"), thresholds.pop("detector_weight", None))
    metrics = evaluate(rows, **thresholds)
    review = []
    for rec, (people, target) in zip(test, rows):
        _, prediction = suggest(people, **thresholds)
        if prediction != target:
            review.append(dict(frame=rec["frame"], seconds=rec["frame"]/60,
                               expected=target, prediction=prediction))
    report = dict(**choice, test=metrics, validation_trials=options, review=review)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(choice, metrics)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--original", type=Path, help="Also evaluate combinations with v1 on validation")
    calibrate(**vars(parser.parse_args()))
