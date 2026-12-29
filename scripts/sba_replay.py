"""SBA v1.1. Build an isolated single-camera replay dataset, never official scores."""

import argparse
import hashlib
import json
import re
from pathlib import Path

import cv2
import numpy as np

from scripts.shot_tracker import CUE, OBJECT_BALLS, ShotTracker

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "runs/sba-v1.1"
NAMES = OBJECT_BALLS + [CUE, "pocket"]
BALLS = NAMES[:-1]
VERSION = "SBA-1.1-TBD"
POCKETS = [
    "top_left",
    "top_middle",
    "top_right",
    "bottom_left",
    "bottom_middle",
    "bottom_right",
]


def check_id(value):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", value):
        raise ValueError("Use a short alphanumeric identifier")
    return value


def center(d):
    l, u, r, b = d["bbox"]
    return [(l + r) / 2, (u + b) / 2]


def calibrate(rows):
    samples = []
    for _, ds in rows:
        pts = [center(d) for d in ds if d["class"] == "pocket"]
        if len(pts) != 6:
            continue
        pts.sort(key=lambda p: p[1])
        samples.append(sorted(pts[:3]) + sorted(pts[3:]))
    if len(samples) < 3:
        raise ValueError("Need six visible pockets on at least three frames")
    points = np.median(samples, axis=0)
    if (
        np.max(np.std(samples, axis=0)) > 0.025
        or min(np.diff(points[:, 0].reshape(2, 3), axis=1).flat) < 0.12
        or min(points[3:, 1] - points[:3, 1]) < 0.2
    ):
        raise ValueError(
            "Unstable pocket geometry. Use one continuous fixed overhead angle."
        )
    corners = points[[0, 2, 5, 3]].astype(np.float32)
    matrix = cv2.getPerspectiveTransform(
        corners, np.float32([[0, 0], [2, 0], [2, 1], [0, 1]])
    )
    return dict(
        version="pockets-1",
        pockets=dict(zip(POCKETS, points.tolist())),
        surface=corners.tolist(),
        homography=matrix.tolist(),
        six_pocket_frames=len(samples),
        status="PROPOSED",
    )


def project(matrix, xy):
    x, y, w = np.asarray(matrix) @ np.array([*xy, 1])
    return [round(float(x / w), 5), round(float(y / w), 5)]


class Evidence(ShotTracker):
    def save(self):
        pass

    def _near_pocket(self, tr):
        # Disappearance alone, including a predicted trajectory, cannot prove entry.
        return None


def timeline(rows, cal, metadata, folder):
    tr = Evidence(conf=0.45)
    tr.pockets = [(x, y * tr.cfg["aspect"]) for x, y in cal["pockets"].values()]
    tr.pocket_samples = tr.pockets * 30
    events = []
    last_outside = {}
    pending = {}
    entered = set()
    shot = 0

    def add(label, t, name=None, pocket=None, confidence=None, end=None, **details):
        row = dict(
            event_id=f"event_{len(events) + 1:05}",
            match_id=metadata["match_id"],
            rack_id=metadata["rack_id"],
            shot_id=shot,
            event_type=label,
            ball_id=name,
            pocket_id=pocket,
            start_time_ms=round(t * 1000),
            end_time_ms=round((end if end is not None else t) * 1000),
            camera_ids=["overhead"],
            ai_confidence=confidence,
            model=metadata["model"],
            rule_profile_version=VERSION,
            referee_status="NOT_REVIEWED",
            referee_decision=None,
            ruling="TBD",
            **details,
        )
        events.append(row)
        return row

    with (folder / "tracks.jsonl").open("w") as output:
        for t, ds in rows:
            seen = {d["class"]: d for d in ds if d["class"] in BALLS}
            signals = tr.update([d for d in ds if d["class"] not in entered], t)
            for event in signals:
                kind = event["type"]
                if kind == "shot_start":
                    shot += 1
                    add("SHOT_CANDIDATE", t)
                    add("CUE_STRIKE_CANDIDATE", t, CUE)
                elif kind == "pocket_entry":
                    name = event["ball"]
                    if name in entered:
                        continue
                    label = (
                        "CUE_BALL_SCRATCH"
                        if name == CUE
                        else "NINE_BALL_POCKETED"
                        if name == "9_ball"
                        else "OBJECT_BALL_POCKETED"
                    )
                    candidate = add(
                        label,
                        t,
                        name,
                        event["pocket"],
                        seen.get(name, {}).get("conf"),
                        evidence="INSIDE_ONLY",
                    )
                    if t - last_outside.get(name, -100) <= 0.5:
                        candidate["evidence"] = "CROSSED"
                    pending[name] = [candidate, t, 0]
                elif kind == "ball_lost":
                    add(
                        "OCCLUDED",
                        event["t"],
                        event["ball"],
                        end=t,
                        evidence="NO_ENTRY_OBSERVED",
                    )
                elif kind == "shot_end":
                    current = tr.shots[-1]
                    add(
                        "SHOT_SETTLED",
                        current["end"],
                        end=t,
                        first_motion=current["first_moved"] or None,
                    )
                    if not current["potted"] and not current["scratch"]:
                        add("SHOT_TYPE_UNKNOWN", current["start"], end=t)
                    if len(current["potted"]) > 1:
                        add("MULTIPLE_BALLS_POCKETED", t)
            states = {}
            for name in BALLS:
                d = seen.get(name)
                pos = center(d) if d else None
                inside = tr._inside_pocket((pos[0], pos[1] * 9 / 16)) if pos else None
                if name in pending:
                    record, last, missed = pending[name]
                    if d and not inside:
                        record["evidence"] = "REAPPEARED"
                        pending.pop(name)
                    elif d:
                        pending[name] = [record, t, 0]
                    else:
                        pending[name][2] += 1
                        if t - last >= 0.7 and missed + 1 >= 5:
                            if record["evidence"] == "CROSSED":
                                record["evidence"] = "CROSSING_AND_ABSENCE"
                                entered.add(name)
                            record["end_time_ms"] = round(t * 1000)
                            pending.pop(name)
                if name == CUE and pos and not inside:
                    entered.discard(name)
                if pos and not inside:
                    last_outside[name] = t
                track = tr.tracks.get(name)
                if name in entered:
                    state = "POCKETED"
                elif name in pending:
                    state = "UNKNOWN"
                elif not pos:
                    state = (
                        "OCCLUDED"
                        if t - last_outside.get(name, -100) < 1
                        else "UNKNOWN"
                    )
                elif not track or len(track.hist) < 2:
                    state = "ON_TABLE"
                else:
                    state = "MOVING" if track.speed() > 0.015 else "STATIONARY"
                states[name] = [state, project(cal["homography"], pos) if pos else None]
            print(
                json.dumps([round(t * 1000), states], separators=(",", ":")),
                file=output,
            )
    return events


def prepare(args):
    source = args.video.resolve()
    folder = DATA / check_id(args.session)
    if args.cache and args.split != "train":
        raise ValueError("This recording was already used for model development")
    if folder.exists():
        raise ValueError(
            "Use a new session ID. Existing evidence will not be overwritten."
        )
    video = cv2.VideoCapture(str(source))
    if not video.isOpened():
        raise ValueError("Cannot open recording")
    fps = video.get(cv2.CAP_PROP_FPS)
    w, h = [int(video.get(k)) for k in (3, 4)]
    if abs(w / h - 16 / 9) > 0.01:
        raise ValueError("Current tracker requires 16:9 footage")
    model = ROOT / "models/9ball-racks.pt"
    if args.cache:
        if source.name != "20260708 Hadley vs Dennis.mp4" or abs(fps - 59.94) > 0.01:
            raise ValueError("Cache belongs to the original overhead recording")
        rows = [
            json.loads(line)
            for name in ("pocket_dets", "pocket_tail")
            for line in (ROOT / f"runs/{name}.jsonl").read_text().splitlines()
        ]
        if len(rows) != 6489 or any(
            abs(t - 197 - i / 30) > 0.001 for i, (t, _) in enumerate(rows)
        ):
            raise ValueError("Incomplete or misaligned replay cache")
    else:
        from scripts.detector import Detector

        detector = Detector(str(model))
        rows = []
        if not 0 <= args.start < args.end:
            raise ValueError("Specify one rack interval")
        video.set(cv2.CAP_PROP_POS_FRAMES, round(args.start * fps))
        for i in range(round((args.end - args.start) * fps)):
            ok, image = video.read()
            if not ok:
                raise ValueError("Interval extends beyond video")
            r = detector.predict(image)
            rows.append(
                (
                    (round(args.start * fps) + i) / fps,
                    [
                        dict(bbox=b, conf=c, **{"class": detector.names[int(k)]})
                        for b, c, k in zip(
                            r.boxes.xyxyn.tolist(),
                            r.boxes.conf.tolist(),
                            r.boxes.cls.tolist(),
                        )
                    ],
                )
            )
    calibration = calibrate(rows)
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    meta = dict(
        session=args.session,
        match_id=check_id(args.match),
        rack_id=args.rack,
        split=args.split,
        video=source.name,
        format="singles",
        camera="overhead",
        width=w,
        height=h,
        source_fps=fps,
        frames=len(rows),
        model=model.name,
        model_hash=hashlib.sha256(model.read_bytes()).hexdigest(),
        rule_profile_version=VERSION,
        dataset_version="1.1",
        annotation_version="1",
        calibration=calibration,
        classes=NAMES,
        input_hash=digest,
    )
    (folder / "images").mkdir(parents=True)
    events = timeline(rows, calibration, meta, folder)
    samples = []
    indices = np.linspace(0, len(rows) - 1, min(360, len(rows)), dtype=int)
    for i in indices:
        t, ds = rows[i]
        frame = round(t * fps)
        if args.cache:
            offset = 197 if t < 272 else 272
            frame = round(offset * fps) + round((t - offset) * fps)
        if not samples:
            video.set(cv2.CAP_PROP_POS_FRAMES, frame)
        while video.get(cv2.CAP_PROP_POS_FRAMES) < frame:
            if not video.grab():
                raise ValueError("Missing frame")
        ok, img = video.read()
        if not ok or not cv2.imwrite(str(folder / "images" / f"{frame}.jpg"), img):
            raise ValueError("Image extraction failed")
        samples.append(dict(frame=frame, time_ms=round(t * 1000), boxes=ds))
    video.release()
    for name, value in [("frames", samples), ("events", events), ("manifest", meta)]:
        (folder / f"{name}.json").write_text(json.dumps(value, indent=1))
    print(args.session, len(samples), "samples", len(events), "review events")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--session", required=True)
    parser.add_argument("--match", required=True)
    parser.add_argument("--split", choices=["train", "val", "test"], required=True)
    parser.add_argument("--rack", type=int, default=1)
    parser.add_argument("--cache", action="store_true")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float, default=0)
    prepare(parser.parse_args())
