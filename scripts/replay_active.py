"""Run the reviewed detector and shot tracker on a fixed-camera clip. Output is for review."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from detector import Detector, REVIEWED
from in_play import in_play
from shot_tracker import ShotTracker


def active_detections(result):
    boxes = result.boxes.cpu()
    keep = in_play(np.column_stack((boxes.cls.numpy(), boxes.xywhn.numpy())))
    return [dict(bbox=b, conf=c, **{"class": result.names[int(k)]})
            for b, c, k, ok in zip(boxes.xyxyn.tolist(), boxes.conf.tolist(), boxes.cls.tolist(), keep)
            if ok]


def replay(video, weights, out, start, frames, stride, cpu=False):
    if start < 0 or min(frames, stride) < 1:
        raise ValueError("Invalid clip range")
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or fps <= 0 or not cap.set(cv2.CAP_PROP_POS_FRAMES, start):
        raise ValueError("Cannot open video or seek to start")
    detector = Detector(weights.resolve(), device="cpu" if cpu else None, use_stripe=True)
    out.mkdir(parents=True, exist_ok=False)
    tracker = ShotTracker(str(out / "state.json"),
                          aspect=cap.get(cv2.CAP_PROP_FRAME_HEIGHT) / cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    events = []
    try:
        with (out / "frames.jsonl").open("w") as f:
            for i in range(start, start + frames):
                if not cap.grab():
                    raise IOError(f"Video ended before frame {i}")
                if (i - start) % stride:
                    continue
                ok, frame = cap.retrieve()
                if not ok:
                    raise IOError(f"Failed decoding frame {i}")
                detections = active_detections(detector.predict(frame))
                events.extend(tracker.update(detections, i / fps))
                f.write(json.dumps(dict(frame=i, seconds=i/fps, detections=detections)) + "\n")
    finally:
        cap.release()
    tracker.save()
    summary = dict(fps=fps, start=start, frames=frames, stride=stride, samples=len(range(0, frames, stride)),
                   weights=weights.name, events=events, needs_review=True)
    (out / "events.json").write_text(json.dumps(summary, indent=2))
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--weights", type=Path, default=REVIEWED)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--frames", type=int, default=2400)
    parser.add_argument("--stride", type=int, default=6)
    parser.add_argument("--cpu", action="store_true")
    replay(**vars(parser.parse_args()))
