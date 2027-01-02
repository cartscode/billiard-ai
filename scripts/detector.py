"""Shared inference for the webcam, tracker and reviewed evaluation."""
import os
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

if __package__:
    from .yellow import crop, network, tensor
    from .yellow_doubt import name_yellows
else:
    from yellow import crop, network, tensor
    from yellow_doubt import name_yellows

ROOT = Path(__file__).resolve().parents[1]
REVIEWED = ROOT / "models/9ball-full60.pt"
RACKS = ROOT / "models/9ball-racks.pt"
EARLY = ROOT / "models/9ball-reviewed.pt"
LIGHT = ROOT / "models/9ball-light.pt"
STRIPE = ROOT / "models/yellow.pt"
STRIPE_LIGHT = ROOT / "models/yellow-light.pt"  # trained together with LIGHT
HALL = ROOT / "models/9ball-hall.pt"  # also green lamps, washed-out colour and haze
STRIPES = {LIGHT: STRIPE_LIGHT, HALL: ROOT / "models/yellow-hall.pt"}
SIZES = (960, 1280)
CONF = .45


def select(rows):
    """Keep one ball per identity and merge coincident boxes across scales."""
    keep = []
    seen = set()
    for row in sorted(rows, key=lambda b: -b[4]):
        x, y, right, bottom, _, label = row
        if label < 10 and label in seen:
            continue
        if any((a[5] == 10) == (label == 10) and
               (a[0] + a[2] - x - right)**2 + (a[1] + a[3] - y - bottom)**2 < (right - x)**2
               for a in keep):
            continue
        if label == 10 and sum(a[5] == 10 for a in keep) >= 6:
            continue
        seen.add(label)
        keep.append(row)
    return keep


class Detector:
    outside = None  # optional camera mask, in normalized picture coordinates

    def __init__(self, weights=None, device=None, *, use_stripe=None, stripe=None):
        path = ROOT / (weights or os.getenv("BILLIARD_WEIGHTS") or REVIEWED)
        self.device = device if device is not None else (0 if torch.cuda.is_available() else "cpu")
        self.model = YOLO(str(path))
        self.names = self.model.names
        self.stripe = None
        if use_stripe is None:
            use_stripe = path.resolve() in (REVIEWED.resolve(), EARLY.resolve(), RACKS.resolve(), *(p.resolve() for p in STRIPES))
        if use_stripe:
            self.stripe = network()
            stripe = stripe or next((s for p, s in STRIPES.items() if p.resolve() == path.resolve()), STRIPE)
            self.stripe.load_state_dict(torch.load(stripe, weights_only=True, map_location="cpu"))
            self.stripe.to(self.device).eval()

    @torch.inference_mode()
    def predict(self, frame, conf=None):
        if self.stripe is None:
            return self.model.predict(frame, device=self.device, imgsz=960, verbose=False,
                                      conf=.35 if conf is None else conf)[0]
        rows = []
        for size in getattr(self, "sizes", SIZES):
            result = self.model.predict(frame, device=self.device, imgsz=size, verbose=False,
                                        conf=CONF if conf is None else conf)[0]
            rows.extend(result.boxes.data.tolist())
        # Reject LED copies before one-per-number suppression. Otherwise a
        # clearer picture of a ball on the screen can erase the real ball.
        if self.outside:
            h, w = frame.shape[:2]
            rows = [b for b in rows if self.outside((b[0]/w, b[1]/h, b[2]/w, b[3]/h))]
        doubt = {}
        yellow = [b for b in rows if b[5] in (0, 8)]
        if yellow:
            tiles = [crop(frame, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in yellow]
            scores = self.stripe(tensor(tiles, self.device))
            for box, stripe in zip(yellow, scores.argmax(1).tolist()):
                box[5] = stripe * 8
            doubt = name_yellows(yellow, scores.float().softmax(1)[:, 1].tolist(), frame)
        boxes = np.asarray(select(rows), dtype=np.float32).reshape(-1, 6)
        result.update(boxes=torch.as_tensor(boxes, device=result.boxes.data.device))
        result.unsure = {result.names[label]: why for label, why in doubt.items()}
        return result
