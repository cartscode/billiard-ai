"""Recordings, pictures, labels and frozen dataset versions. Everything stays in one work folder that git never sees."""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("train", "val", "test")
VIEWS = ("overhead", "opposite", "side-left", "side-right", "switched")  # opposite: overhead from the other end
LABELS, PLAYERS, AIMING = ("person", "partial", "nonplayer", "screen"), ("A", "B", "C", "D", "none"), ("yes", "no", "unclear")
NOBODY = ("nonplayer", "screen")  # screen: a figure on an LED wall, monitor or poster, or in a mirror. Not a person at all.
EVENTS = ("cue-ball onset", "break", "rack formed", "rack end", "next rack", "hard negative", "lag", "no event")
TAGS = ("partial shirt", "white glove", "black shirt player", "screen figure", "player crosses screen", "lag", "active stroke", "wrong prediction",
        "nothing happens")
ENOUGH_MATCHES, ENOUGH_TRAIN = 3, 100  # before training makes sense: a sensible start, not measured
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)$")  # Windows cannot make these folders


def now():
    return datetime.now().isoformat(timespec="seconds")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".tmp")
    part.write_text(json.dumps(data, indent=1), encoding="utf8")
    part.replace(path)


def named(value, what):
    value = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", value) or RESERVED.match(value):
        raise ValueError(f"Use letters, numbers, - and _ for the {what} name (at most 40)")
    return value


def person(value, what):
    value = " ".join(str(value or "").split())[:60]
    if not value:
        raise ValueError(f"Give the name of the person who {what}")
    return value


def picture(path):
    """cv2.imread cannot open every Windows path."""
    import cv2  # here and not at the top: doctor must also run where nothing is installed yet
    import numpy as np

    image = cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"{path} is not a picture")
    return image


def private(folder):
    """The folder, if git ignores it. Player pictures must never be committed by accident."""
    folder = Path(folder).expanduser().resolve()
    repo = next((p for p in (folder, *folder.parents) if (p / ".git").exists()), None)
    hidden = not folder.is_relative_to(ROOT / "models") and folder != ROOT
    if repo and hidden:
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
        name = folder.relative_to(repo).as_posix()
        try:
            hidden = git("check-ignore", "-q", "--", f"{name}/probe.txt").returncode == 0 and not git("ls-files", "--", name).stdout.strip()
        except OSError:  # git is not installed
            hidden = folder.is_relative_to(ROOT / ".local")
    if not hidden:
        raise ValueError(f"{folder} is a folder that git keeps. Choose a work folder outside the project, or use .local")
    return folder


def one_split(videos):
    """A match, or the same recording under two names, in two splits would make the test worthless."""
    seen = {}
    for v in videos:
        if v["split"] not in SPLITS:
            raise ValueError("The split must be train, val or test")
        for key in (v["match"], v["sha256"]):
            if seen.setdefault(key, v["split"]) != v["split"]:
                raise ValueError(f"{v['match']} is in two splits: {seen[key]} and {v['split']}")


def clean_boxes(rows, width, height):
    if not isinstance(rows, list) or len(rows) > 50:
        raise ValueError("Send a list of boxes")
    out = []
    for r in rows:
        box = r.get("box") if isinstance(r, dict) else None
        if not isinstance(box, list) or len(box) != 4 or not all(type(v) in (int, float) and math.isfinite(v) for v in box):
            raise ValueError("A box needs left, top, right and bottom")
        l, u, x, y = box
        if not (0 <= l < x <= width and 0 <= u < y <= height):
            raise ValueError("A box is outside the picture or has no size")
        if r.get("label") not in LABELS or r.get("player") not in PLAYERS or r.get("aiming") not in AIMING or type(r.get("shooter")) is not bool:
            raise ValueError("Every box needs a label, a player, aiming and shooter")
        if r["label"] in NOBODY and (r["player"] != "none" or r["aiming"] != "no" or r["shooter"]):
            raise ValueError("A nonplayer or a figure on a screen has no player letter and does not aim or shoot")
        out.append({k: r[k] for k in ("box", "label", "player", "aiming", "shooter")})
    if sum(r["shooter"] for r in out) > 1:
        raise ValueError("A picture can have only one shooter")
    return out


def clean_tags(tags):
    if not isinstance(tags, (list, tuple)) or any(t not in TAGS for t in tags):
        raise ValueError(f"Choose the tags from: {', '.join(TAGS)}")
    return [t for t in TAGS if t in tags]


class Store:
    def __init__(self, work):
        self.work = private(work)

    def manifest(self):
        return [dict(view=VIEWS[0]) | v for v in read(self.work / "manifest.json", [])]  # older ones do not say the view

    # ------------------------------------------------------------ recordings and pictures

    def add(self, video, match, split, approved_by, view=VIEWS[0]):
        import cv2

        match, approved_by = named(match, "match"), person(approved_by, "approved the use of this recording")
        video, videos = Path(video).expanduser().resolve(), self.manifest()
        if not video.is_file():
            raise ValueError(f"{video} was not found")
        if view not in VIEWS:
            raise ValueError(f"Choose the view from: {', '.join(VIEWS)}")
        for v in videos:
            if v["match"] == match and v["split"] != split:
                raise ValueError(f"{match} is already in {v['split']}. One match stays in one split.")
        cap = cv2.VideoCapture(str(video))
        fps, frames, width, height = (cap.get(k) for k in (cv2.CAP_PROP_FPS, cv2.CAP_PROP_FRAME_COUNT, cv2.CAP_PROP_FRAME_WIDTH,
                                                         cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        if not (fps > 0 and frames > 0 and width > 0):
            raise ValueError(f"{video} cannot be read as a video")
        key = sha(video)
        if old := next((v for v in videos if v["sha256"] == key), None):
            raise ValueError(f"This recording is already imported for {old['match']}")
        row = dict(path=str(video), sha256=key, fps=round(fps, 3), width=int(width), height=int(height), duration=round(frames / fps, 2),
                   match=match, split=split, view=view, approved_by=approved_by, approved_at=now())
        one_split([*videos, row])
        write(self.work / "manifest.json", [*videos, row])
        return row

    def videos(self, match):
        match = named(match, "match")
        if found := [v for v in self.manifest() if v["match"] == match]:
            return found
        raise ValueError(f"No recording of {match} is imported")

    def unchanged(self, v):
        return Path(v["path"]).is_file() and sha(v["path"]) == v["sha256"]

    def take(self, v, want, cap=None):
        """The picture at this second of a recording, written once. None if it cannot be read."""
        import cv2

        own = cap or cv2.VideoCapture(v["path"])
        own.set(cv2.CAP_PROP_POS_MSEC, want * 1000)
        ok, image = own.read()
        at = own.get(cv2.CAP_PROP_POS_MSEC)  # the time of the picture that really came
        if not cap:
            own.release()
        if not ok:
            return None
        if abs(at - want * 1000) > 2000 / v["fps"]:
            at = want * 1000  # some readers do not tell the time
        path = self.work / "frames" / v["match"] / f"{v['match']}_{v['sha256'][:8]}_{round(at):09d}ms.jpg"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes())
        return path

    def extract(self, match, every, start=0, end=None):
        import cv2

        if not every > 0 or start < 0 or (end is not None and end < start):
            raise ValueError("Check --every, --from and --to")
        done = dict(new=0, kept=0, unreadable=0)
        for v in self.videos(match):
            if not self.unchanged(v):
                raise ValueError(f"{v['path']} is missing or changed since the import")
            cap, there = cv2.VideoCapture(v["path"]), {p["path"].name for p in self.pictures(match)}
            last = min(v["duration"] if end is None else end, v["duration"] - 1 / v["fps"])
            for i in range(math.floor((last - start) / every + 1e-6) + 1):
                path = self.take(v, start + i * every, cap)
                done["unreadable" if not path else "kept" if path.name in there else "new"] += 1
                there.add(path and path.name)
            cap.release()
        return done

    def pictures(self, match=None):
        rows = []
        for v in self.manifest() if match is None else self.videos(match):
            for path in sorted((self.work / "frames" / v["match"]).glob(f"{v['match']}_{v['sha256'][:8]}_*ms.jpg")):
                rows.append(dict(id=path.stem, match=v["match"], split=v["split"], view=v["view"], video=v["sha256"], time=int(path.stem[-11:-2]) / 1000, path=path))
        return rows

    # ------------------------------------------------------------ labels

    def label(self, key):
        row = read(self.work / "labels" / f"{key}.json")
        return row and dict(tags=[]) | row

    def save(self, key, boxes, by, proposed_by=None, tags=()):
        """by: the person who checked every box. Without a name it stays an unverified draft."""
        p = next((p for p in self.pictures() if p["id"] == key), None)
        if not p:
            raise ValueError("Unknown picture")
        height, width = picture(p["path"]).shape[:2]
        by = " ".join(str(by or "").split())[:60]
        row = dict(picture_sha256=sha(p["path"]), width=width, height=height, boxes=clean_boxes(boxes, width, height),
                   tags=clean_tags(tags), verified=bool(by), verified_by=by or None, saved_at=now(), proposed_by=proposed_by)
        write(self.work / "labels" / f"{key}.json", row)
        return row

    def propose(self, match, guess, model):
        """The models draw first boxes. Anything a person saved is left alone."""
        done = dict(proposed=0, kept=0)
        for p in self.pictures(match):
            old = self.label(p["id"])
            if old and not old["proposed_by"]:
                done["kept"] += 1
                continue
            self.save(p["id"], guess(picture(p["path"])), None, proposed_by=model)
            done["proposed"] += 1
        return done

    def events(self):
        return read(self.work / "events.json", [])

    def mark(self, key, time, kind, observable, by):
        p = next((p for p in self.pictures() if p["id"] == key), None)
        v = p and next(v for v in self.manifest() if v["sha256"] == p["video"])
        if not p or type(time) not in (int, float) or not 0 <= time <= v["duration"] or kind not in EVENTS or type(observable) is not bool:
            raise ValueError("An event needs a picture, a time inside the recording, a type, and whether it can be seen")
        rows = self.events()
        row = dict(id=max((e["id"] for e in rows), default=0) + 1, match=v["match"], video=v["sha256"], time=time, type=kind,
                   observable=observable, by=person(by, "checked this event"), at=now())
        write(self.work / "events.json", [*rows, row])
        return row

    def unmark(self, number):
        write(self.work / "events.json", [e for e in self.events() if e["id"] != number])

    # ------------------------------------------------------------ versions

    def freeze(self, name, leave_out=False):
        """Copy the verified pictures and labels into a version that is never changed again."""
        from playertrain import corrections  # not at the top: it needs this file

        name = named(name, "version")
        final, part = self.work / "versions" / name, self.work / "versions" / f"{name}.part"
        if final.exists():
            raise ValueError(f"{name} already exists. A version never changes: choose a new name.")
        one_split(self.manifest())
        corrections.refresh(self)  # one that was taken back since the last look needs a new review
        rows, waiting, linked = [], 0, {}
        for c in corrections.links(self):
            if not c.get("withdrawn"):
                linked.setdefault(c["picture"], []).append(c["uid"])
        for p in self.pictures():
            label = self.label(p["id"])
            if not label or not label["verified"]:
                waiting += 1
            elif sha(p["path"]) != label["picture_sha256"]:
                raise ValueError(f"{p['id']} changed after it was verified. Check it again.")
            else:
                rows.append(p | label | dict(corrections=linked.get(p["id"], [])))
        if waiting and not leave_out:
            raise ValueError(f"{waiting} pictures are not verified. Finish the review, or add --leave-out-unverified.")
        for r in rows:  # an unclear pose has no right answer to teach, but the people can still be counted in the test
            r["taught"] = all(b["aiming"] != "unclear" for b in r["boxes"])
        for split in SPLITS:
            if not any(r["split"] == split and (r["taught"] or split == "test") for r in rows):
                raise ValueError(f"There are no usable verified pictures in {split}")
        twins = {}
        for r in rows:
            if twins.setdefault(r["picture_sha256"], r["split"]) != r["split"]:
                raise ValueError(f"{r['id']} is the same picture in two splits")
        shutil.rmtree(part, ignore_errors=True)
        counts = {s: {} for s in SPLITS}
        for r in rows:
            n = counts[r["split"]].setdefault(r["match"], Counter())
            n.update(["pictures", *["used for YOLO"] * r["taught"], *(f"tag {t}" for t in r["tags"])])
            for b in r["boxes"]:
                n.update([b["label"], *([f"aiming {b['aiming']}"] if b["label"] not in NOBODY else []),
                          *([f"player {b['player']}"] if b["player"] != "none" else []), *["shooter"] * b["shooter"]])
            if not r["taught"] and r["split"] != "test":
                continue
            image, text = part / "images" / r["split"] / f"{r['id']}.jpg", part / "labels" / r["split"] / f"{r['id']}.txt"
            for path in (image, text):
                path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(r["path"], image)
            if r["taught"]:
                text.write_text("".join(yolo(b, r["width"], r["height"]) for b in r["boxes"] if b["label"] != "screen"), encoding="utf8")
        write(part / "labels.json", [{k: v for k, v in r.items() if k != "path"} for r in rows])
        write(part / "events.json", self.events())
        write(part / "recordings.json", self.manifest())
        (part / "data.yaml").write_text("# The test pictures are left out on purpose: training must not see them.\n"
                                        "train: images/train\nval: images/val\nnames: [idle, aiming, staff]\n", encoding="utf8")
        files = {f.relative_to(part).as_posix(): sha(f) for f in sorted(part.rglob("*")) if f.is_file()}
        info = dict(name=name, made_at=now(), data_hash=digest(files), left_out_unverified=waiting, counts=counts,
                    corrections=sorted({u for r in rows for u in r["corrections"]}), files=files)
        write(part / "version.json", info)
        for f in part.rglob("*"):
            if f.is_file():
                os.chmod(f, 0o444)
        part.replace(final)
        corrections.tell(self, info["corrections"], "in dataset", f"version {name}")
        return info

    def version(self, name):
        """A version, after checking that every file is still what was frozen."""
        folder = self.work / "versions" / named(name, "version")
        info = read(folder / "version.json")
        if not info:
            raise ValueError(f"There is no version {name}")
        for cache in folder.glob("labels/*.cache"):
            cache.unlink()  # written by the training program; made again when needed
        files = {f.relative_to(folder).as_posix(): sha(f) for f in folder.rglob("*") if f.is_file() and f.name != "version.json"}
        if files != info["files"] or digest(files) != info["data_hash"]:
            raise ValueError(f"The files of {name} changed after it was frozen. Make a new version.")
        return info | dict(folder=folder)

    def status(self):
        rows, empty = {}, lambda: dict(recordings=0, pictures=0, verified=0)
        for v in self.manifest():
            row = rows.setdefault(v["match"], dict(split=v["split"], **empty(), views={}))
            for n in (row, row["views"].setdefault(v["view"], empty())):
                n["recordings"] += 1
        for p in self.pictures():
            row, checked = rows[p["match"]], bool((self.label(p["id"]) or {}).get("verified"))
            for n in (row, row["views"][p["view"]]):
                n["pictures"] += 1
                n["verified"] += checked
        return rows

    def inventory(self):
        """The same counts, the verified pictures per view and split, and what is missing before training makes sense."""
        rows, views = self.status(), {}
        for r in rows.values():
            for view, n in r["views"].items():
                views.setdefault(view, dict.fromkeys(SPLITS, 0))[r["split"]] += n["verified"]
        usable, pictures = [r["split"] for r in rows.values() if r["verified"]], sum(n["train"] for n in views.values())
        missing = [f"no match with verified pictures in {s}" for s in SPLITS if s not in usable]
        if len(usable) < ENOUGH_MATCHES:
            missing.append(f"{len(usable)} of {ENOUGH_MATCHES} matches with verified pictures")
        if pictures < ENOUGH_TRAIN:
            missing.append(f"{pictures} of {ENOUGH_TRAIN} verified pictures to train")
        missing += [f"{view} has pictures to train but none to test" for view, n in views.items() if n["train"] and not n["test"]]
        return dict(matches=rows, views=views, missing=missing)


def digest(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def yolo(b, width, height):
    """One line in the classes of models/arena-stance.pt: 0 idle, 1 aiming, 2 staff."""
    l, u, r, d = b["box"]
    kind = 2 if b["label"] == "nonplayer" else int(b["aiming"] == "yes")
    return f"{kind} {(l + r) / 2 / width:.6f} {(u + d) / 2 / height:.6f} {(r - l) / width:.6f} {(d - u) / height:.6f}\n"
