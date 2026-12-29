"""Human-reviewed annotations, session isolation and versioned YOLO export."""

import argparse
import json
import math
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone

from scripts.sba_replay import DATA, NAMES, ROOT, VERSION, check_id

PROFILE = json.loads((ROOT / "configs/sba_v1_1.json").read_text())
LABELS = {label for group in PROFILE["labels"].values() for label in group}
SPLITS = ("train", "val", "test")


def sessions():
    return sorted(p.parent.name for p in DATA.glob("*/manifest.json"))


def read_session(session):
    folder = DATA / check_id(session)
    if not (folder / "manifest.json").is_file():
        raise ValueError("Unknown session")
    return {
        k: json.loads((folder / (k + ".json")).read_text())
        for k in ("manifest", "frames", "events")
    }


def db():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "review.sqlite")
    con.execute("""CREATE TABLE IF NOT EXISTS audit(
        revision INTEGER PRIMARY KEY, session TEXT, item TEXT, evidence TEXT, status TEXT,
        decision TEXT, reviewer TEXT, at TEXT, model_hash TEXT, profile TEXT)""")
    return con


def latest(session):
    with db() as con:
        rows = con.execute(
            "SELECT item,status,decision,at,revision FROM audit WHERE session=? ORDER BY revision",
            (session,),
        )
        return {
            k: dict(status=s, decision=json.loads(d), at=t, revision=i)
            for k, s, d, t, i in rows
        }


def checked_boxes(boxes):
    if not isinstance(boxes, list):
        raise ValueError("Expected box list")
    cleaned = []
    for box in boxes:
        if not isinstance(box, dict) or box.get("class") not in NAMES:
            raise ValueError("Invalid detection class")
        b = box.get("bbox")
        if (
            not isinstance(b, list)
            or len(b) != 4
            or not all(
                type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in b
            )
            or b[0] >= b[2]
            or b[1] >= b[3]
        ):
            raise ValueError("Boxes need normalized left, top, right, bottom")
        cleaned.append({"class": box["class"], "bbox": b})
    return cleaned


def review(session, item, status, decision):
    bundle = read_session(session)
    manifest = bundle["manifest"]
    if status not in ("ACCEPTED", "REJECTED", "CORRECTED"):
        raise ValueError("Invalid status")
    frames = {str(f["frame"]): f for f in bundle["frames"]}
    events = {r["event_id"]: r for r in bundle["events"]}
    if item in frames:
        original = frames[item]
        decision = (
            None
            if status == "REJECTED"
            else checked_boxes(original["boxes"] if status == "ACCEPTED" else decision)
        )
    elif item in events:
        original = events[item]
        if status == "ACCEPTED":
            decision = original["event_type"]
        elif status == "REJECTED":
            decision = None
        elif not isinstance(decision, str) or decision not in LABELS:
            raise ValueError("Choose a valid label")
    else:
        raise ValueError("Unknown evidence")
    with db() as con:
        con.execute(
            "INSERT INTO audit(session,item,evidence,status,decision,reviewer,at,model_hash,profile) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                session,
                item,
                json.dumps(original),
                status,
                json.dumps(decision),
                PROFILE["reviewer"],
                datetime.now(timezone.utc).isoformat(),
                manifest["model_hash"],
                VERSION,
            ),
        )
    return latest(session)[item]


def partition(manifests):
    groups = {}
    for m in manifests:
        if m["split"] not in SPLITS:
            raise ValueError("Invalid split")
        for key in ("session", "match_id", "input_hash"):
            if groups.setdefault((key, m[key]), m["split"]) != m["split"]:
                raise ValueError(f"Data leakage across {key}")
    return groups


def export(name):
    dest = DATA / "exports" / check_id(name)
    if dest.exists():
        raise ValueError("Use a new export version")
    bundles = [read_session(s) for s in sessions()]
    metas = [b["manifest"] for b in bundles]
    partition(metas)
    selected = []
    events = []
    for b in bundles:
        m = b["manifest"]
        session = m["session"]
        rulings = latest(session)
        for f in b["frames"]:
            record = rulings.get(str(f["frame"]))
            if record and record["status"] in ("ACCEPTED", "CORRECTED"):
                selected.append((m, f, record))
        for e in b["events"]:
            events.append(
                dict(
                    e,
                    session=session,
                    split=m["split"],
                    review=rulings.get(e["event_id"]),
                )
            )
    missing = [
        split
        for split in SPLITS
        if not any(m["split"] == split and r["decision"] for m, _, r in selected)
    ]
    if missing:
        raise ValueError(
            "Missing reviewed positive frames in independent splits: "
            + ", ".join(missing)
        )
    dest.mkdir(parents=True)
    for m, f, r in selected:
        stem = f"{m['session']}_{f['frame']}"
        for kind in ("images", "labels"):
            (dest / kind / m["split"]).mkdir(exist_ok=True, parents=True)
        shutil.copyfile(
            DATA / m["session"] / "images" / f"{f['frame']}.jpg",
            dest / "images" / m["split"] / (stem + ".jpg"),
        )
        lines = []
        for box in checked_boxes(r["decision"]):
            l, u, x, y = box["bbox"]
            lines.append(
                f"{NAMES.index(box['class'])} {(l + x) / 2} {(u + y) / 2} {x - l} {y - u}"
            )
        (dest / "labels" / m["split"] / (stem + ".txt")).write_text("\n".join(lines))
    (dest / "manifest.json").write_text(
        json.dumps(
            dict(
                version=name,
                sessions=metas,
                annotations=[r["revision"] for _, _, r in selected],
            ),
            indent=2,
        )
    )
    (dest / "events.json").write_text(json.dumps(events))
    yaml = dest / "data.yaml"
    yaml.write_text(
        json.dumps(
            dict(
                path=str(dest.resolve()),
                names=NAMES,
                **{k: "images/" + k for k in SPLITS},
            )
        )
    )
    return yaml


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("--train", action="store_true")
    args = parser.parse_args()
    try:
        path = export(args.version)
    except ValueError as exc:
        parser.error(str(exc))
    print(path)
    if args.train:
        subprocess.run(
            [
                sys.executable,
                "scripts/continue_training.py",
                "--data",
                str(path),
                "--name",
                "sba_" + args.version,
                "--weights",
                "models/9ball-racks.pt",
            ],
            cwd=ROOT,
            check=True,
        )
