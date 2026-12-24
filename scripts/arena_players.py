"""Match-specific player and stance predictions on person detections."""
from pathlib import Path
import hashlib

import cv2
import numpy as np
import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]
KITS = ("other", "lime", "yellow")
LUT = np.uint8(np.sqrt(np.arange(256)/255)*255)


def descriptor(crop, box):
    """Measure jersey pixels and the box's position relative to the fixed table."""
    h, w = crop.shape[:2]
    a = cv2.resize(crop, (48, 64), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
    l,t,r,b = box
    x,y = (l+r)/3840, (t+b)/2160
    # The table is a trapezoid in the 1080p Sharks camera.
    half = .102 + .14 * (y-.33)
    edge = abs(x-.472)-half
    overlap = max(0, min(.472+half,r/1920)-max(.472-half,l/1920))
    pose = [np.log(w/h), min(w/h, 2), min(h/w, 3), w/1920,h/1080,
            edge, overlap*1920/w, overlap, abs(y-.49),t/1080,b/1080,
            max(0,min(.66,b/1080)-max(.33,t/1080))*1080/h]
    feats = []
    for part in [hsv, hsv[10:36, 9:39], hsv[15:44, 16:32], hsv[12:50, 5:43]]:
        hue, sat, val = cv2.split(part)
        # Suppress the orange and red video wall and the green sleeves of the yellow kit.
        for lo,hi in [(12,23),(32,50),(53,75)]:
            mask = (hue>=lo)&(hue<=hi)&(sat>50)&(val>32)
            feats.extend([np.sqrt(mask.mean()), np.sqrt((mask&(sat>95)).mean())])
        pose.append(((val>160)&(sat<58)).mean())
    return pose + feats


def encode(model, crops, boxes, device):
    tiles = [cv2.LUT(c, LUT) for c in crops]
    embeddings = model.embed(tiles, imgsz=160, device=device, rect=False, verbose=False,
                             batch=len(tiles))
    x = torch.stack(embeddings).detach().float().cpu()
    d = torch.tensor([descriptor(c,b) for c,b in zip(crops,boxes)], dtype=torch.float32)
    return torch.cat([x, d], 1)


def probabilities(x, head):
    x = x[:,head["cols"]]
    features = ((x - head["mean"]) / head["scale"]).clamp(-5, 5)
    if "centers" in head:
        features = torch.exp(-torch.cdist(features,head["centers"]).square()/head["bandwidth"])
    return (features @ head["w"] + head["b"]).softmax(1)


def pick_shooter(detections):
    """Only flag a single confident aiming candidate. No score changes."""
    candidates = [d for d in detections if d["kit"] in KITS[1:] and d["aim"] >= .75]
    if len(candidates) != 1:
        return None
    return candidates[0]["kit"]


class ArenaPlayers:
    def __init__(self, weights=ROOT/"models/arena-players.pt", base=ROOT/"yolo26n.pt", device=None):
        self.device = device if device is not None else (0 if torch.cuda.is_available() else "cpu")
        self.params = torch.load(weights, map_location="cpu", weights_only=True)
        if hashlib.sha256(Path(base).read_bytes()).hexdigest() != self.params["base_sha256"]:
            raise ValueError("Use the same base model as the training run")
        self.net = YOLO(str(base))
        self.encoder = YOLO(str(base))

    def predict(self, frame):
        bright = cv2.LUT(frame, LUT)
        results = self.net.predict(bright, classes=[0], imgsz=832, conf=.24, device=self.device,
                                   verbose=False)[0]
        boxes = results.boxes.xyxy.round().int().tolist()
        boxes = [b for b in boxes if b[2] > b[0] and b[3] > b[1]]
        if not boxes:
            return []
        h,w = frame.shape[:2]
        scaled = [[l*1920/w,t*1080/h,r*1920/w,b*1080/h] for l,t,r,b in boxes]
        x = encode(self.encoder, [frame[t:b, l:r] for l,t,r,b in boxes], scaled, self.device)
        kits = probabilities(x, self.params["kit"])
        scores, ids = kits.max(1)
        aim = probabilities(x, self.params["aim"])[:,1]
        return [dict(box=b, kit=KITS[k] if score >= .75 else "unknown",
                     confidence=score, aim=a, kit_scores=dist)
                for b,k,score,a,dist in zip(boxes, ids.tolist(), scores.tolist(), aim.tolist(), kits.tolist())]
