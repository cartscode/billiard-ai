"""Camera-cut negative controls, known pot positive control and pose checks."""

import csv
import json
from pathlib import Path

from ultralytics import YOLO

from arena_capture import StreamTracker
from scripts.detector import Detector
from scripts.recheck_views import frames, root
from scripts.view_check import ViewGate, view


def detect(model, im):
    r = model.predict(im)
    return [
        dict(bbox=b, conf=c, **{"class": model.names[int(k)]})
        for b, c, k in zip(
            r.boxes.xyxyn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()
        )
    ]


def replay(samples, guard):
    gate = ViewGate()
    tracker = StreamTracker()
    counts = dict(starts=0, ends=0, pots=[])
    for i, (label, d) in enumerate(samples):
        reset, ready = gate.step(label, i / 10)
        if guard and reset:
            tracker = StreamTracker()
        if guard and not ready:
            continue
        for ev in tracker.update(d, i / 10):
            if ev["type"] == "shot_start":
                counts["starts"] += 1
            if ev["type"] == "shot_end":
                counts["ends"] += 1
                counts["pots"].extend(ev["potted"])
    return counts


def controls():
    top = next(Path("videos").glob("*Hadley*.mp4"))
    side = next(Path("videos").glob("2026-12-23*.mp4"))
    probes = [
        next(frames(path, t, 1))
        for path, t in [(top, 45), (side, 2490), (top, 197), (side, 2208), (top, 45)]
    ]
    result = {}
    for n in ("9ball", "9ball-reviewed", "9ball-full60", "9ball-racks"):
        model = Detector("models/" + n + ".pt")
        frozen = []
        for im in probes:
            frozen.extend([(view(im), detect(model, im))] * 30)
        result[n] = dict(original=replay(frozen, False), guard=replay(frozen, True))
        if n == "9ball-full60":
            pot = [(view(im), detect(model, im)) for im in frames(top, 197, 100)]
            result[n].update(
                positive=replay(pot, True), unguarded_positive=replay(pot, False)
            )
        print(n, result[n], flush=True)
    return result


def posed():
    truth = {}
    with Path("scripts/arena_labels.csv").open() as f:
        for r in csv.DictReader(f):
            if r["split"] != "test":
                continue
            idx = (int(r["frame"]) - 120) // 360
            truth.setdefault(idx, None)
            if r["aiming"] == "1":
                truth[idx] = r["kit"]
    out = {}
    for path in [
        Path("models/arena-joint.pt"),
        Path("models/arena-stance.pt"),
        root / "detector/weights/best.pt",
        *[root / f"cycle{i}/weights/best.pt" for i in range(1, 4)],
    ]:
        model = YOLO(str(path))
        joint = "joint" in path.name
        scores = dict(aiming_frames_hit=0, miss=0, false_alarm=0, correct_idle=0)
        for r in model.predict(
            str(root / "data/images/test"),
            device=0,
            stream=True,
            verbose=False,
            conf=0.25,
        ):
            key = int(Path(r.path).stem)
            targets = [model.names[int(k)] for k in r.boxes.cls.tolist()]
            calls = [n for n in targets if n.endswith("_aim") or n == "aiming"]
            if truth[key]:
                scores["aiming_frames_hit" if calls else "miss"] += 1
                if joint and calls == [truth[key] + "_aim"]:
                    scores["unique_correct_kit"] = (
                        scores.get("unique_correct_kit", 0) + 1
                    )
            else:
                scores["false_alarm" if calls else "correct_idle"] += 1
        out[
            str(path.relative_to(Path.cwd())) if path.is_absolute() else path.as_posix()
        ] = scores
    return out


if __name__ == "__main__":
    out = {"frozen_cuts": controls(), "frame_presence_no_iou": posed()}
    Path("results/cut-recheck.json").write_text(json.dumps(out, indent=2) + "\n")
