"""Build a local review queue from the training interval of the original match."""
import argparse
import json
import os
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_CONFIG_DIR=str(ROOT / ".local"))
TRAIN = ROOT / "dataset/pockets/train"
LIMIT = 142835
SIZE = np.array([1920, 1080, 1920, 1080])


def read_frame(cap, n):
    if not cap.set(cv2.CAP_PROP_POS_FRAMES, n):
        raise ValueError(f"Cannot seek to {n}")
    ok, frame = cap.read()
    if not ok or frame.shape[:2] != (1080, 1920):
        raise ValueError(f"Cannot decode frame {n}")
    return frame


def patch(img, center):
    return cv2.getRectSubPix(img, (26, 26), tuple(map(float, center[:2])))


def delta(a, b, center):
    return float(cv2.absdiff(patch(a, center), patch(b, center)).mean())


def distance(a, b):
    return float(np.linalg.norm(a[:2] - b[:2]))


def reference(path):
    a = np.loadtxt(path, ndmin=2)
    a[:, 1:] *= SIZE
    return {int(r[0]): r[1:] for r in a if r[0] < 10}, a[a[:, 0] == 10, 1:]


def photo(label):
    return cv2.imread(str(TRAIN / "images" / (label.stem + ".jpg")))


def verify(cap, labels):
    errors = {}
    for n in sorted(labels)[::35]:
        a = photo(labels[n])
        b = read_frame(cap, n)
        boxes, _ = reference(labels[n])
        errors[n] = round(float(np.median([delta(a, b, v) for v in boxes.values()])), 2)
    print("Median per-ball pixel differences at training anchors", errors, flush=True)
    if max(errors.values()) > 18:
        raise ValueError("Check source alignment before transferring any labels")
    return errors


def propose(frame, src, boxes, pockets, detector):
    if len(pockets) != 6 or 9 not in boxes:
        return
    preds = detector.predict(frame, conf=.38).boxes.data.tolist()
    if sum(r[5] == 10 and r[4] > .55 for r in preds) != 6:
        return
    confident = {}
    for x, y, r, b, score, k in preds:
        if k == 10:
            continue
        if k not in boxes:
            return
        confident[int(k)] = (np.array([(x+r)/2, (y+b)/2, r-x, b-y]), score)
    result, moved = {}, []
    for k, box in boxes.items():
        change = delta(frame, src, box)
        if change < 10:
            if k in confident and distance(confident[k][0], box) > 16:
                return
            result[k] = box
        elif k in confident:
            candidate, score = confident[k]
            if score < .58 or min(candidate[2:]) < 18 or max(candidate[2:]) > 44:
                return
            if min(distance(candidate, p) for p in pockets) < 45:
                return
            result[k] = candidate
            if distance(candidate, box) >= 32:
                moved.append(k)
        else:
            return
    if not moved:
        return
    if any(distance(result[k], result[j]) < 21 for k in moved for j in result if k != j):
        return
    return result, moved


def main(video, out, check, limit):
    labels = {int(p.name.split("_")[1]): p for p in (TRAIN / "labels").glob("*.txt")}
    assert len(labels) == 194 and max(labels) == LIMIT
    if not 0 < limit <= LIMIT:
        raise ValueError("Frame limit must stay in the training interval")
    labels = {n: path for n,path in labels.items() if n < limit}
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise SystemExit("A complete original MP4 is required")
    print("FPS, frames", cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT), flush=True)
    errors = verify(cap, labels)
    if check:
        cap.release()
        return
    from detector import Detector, ROOT as MODEL_ROOT
    detector = Detector(MODEL_ROOT / "models/9ball-full60.pt")
    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    (out / "labels").mkdir()
    refs = {f: reference(p) for f, p in labels.items()}
    previous = {f: b for f, (b, _) in refs.items()}
    queue = []
    for idx, n in enumerate(sorted(labels)):
        if idx % 20 == 0:
            print(idx, "of", len(labels), "anchors,", len(queue), "candidates", flush=True)
        boxes, pockets = refs[n]
        src = photo(labels[n])
        for offset in (170, 355):
            f = n + offset
            if f >= limit or f in labels:
                continue
            frame = read_frame(cap, f)
            match = propose(frame, src, boxes, pockets, detector)
            if match is None:
                continue
            found, moved = match
            if any(found.keys() == other.keys() and
                   all(distance(found[k], other[k]) < 25 for k in found) for other in previous.values()):
                continue
            stem = f"training_{f:06d}"
            if not cv2.imwrite(str(out / "images" / (stem + ".jpg")), frame, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                raise IOError(stem)
            data = list(found.items()) + [(10, v) for v in pockets]
            lines = [str(k) + " " + " ".join(f"{v:.8f}" for v in box / SIZE) for k, box in data]
            (out / "labels" / (stem + ".txt")).write_text("\n".join(lines) + "\n")
            queue.append(dict(frame=f, anchor=n, moved=moved, stem=stem))
            previous[f] = found
            break
    cap.release()
    (out / "queue.json").write_text(json.dumps(dict(alignment=errors, frames=queue), indent=2))
    print(len(queue), "candidates saved for review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "runs/video_review")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--limit", type=int, default=LIMIT, help="Exclusive training frame cutoff")
    opts = parser.parse_args()
    main(opts.video, opts.out, opts.check, opts.limit)
