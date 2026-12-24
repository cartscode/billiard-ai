"""Combine a match-specific detector with crop and jersey classifiers."""
import hashlib
from pathlib import Path

import torch
from ultralytics import YOLO

if __package__:
    from .arena_crops import CropNet, tiles
    from .arena_players import ROOT, encode, probabilities
else:
    from arena_crops import CropNet, tiles
    from arena_players import ROOT, encode, probabilities


class StancePlayers:
    def __init__(self, weights=ROOT/"models/arena-players.pt", base=ROOT/"yolo26n.pt",
                 device=None, detector=ROOT/"models/arena-stance.pt",
                 crops=ROOT/"models/arena-crops.pt"):
        self.device = device if device is not None else (0 if torch.cuda.is_available() else "cpu")
        self.params = torch.load(weights, map_location="cpu", weights_only=True)
        if hashlib.sha256(Path(base).read_bytes()).hexdigest() != self.params["base_sha256"]:
            raise ValueError("Unexpected jersey encoder")
        self.net = YOLO(str(detector))
        if self.net.names != {0:"idle", 1:"aiming", 2:"staff"}:
            raise ValueError("Unexpected stance labels")
        self.encoder = YOLO(str(base))
        self.crop_net = None
        if crops is not None:
            self.crop_net = CropNet()
            self.crop_net.load_state_dict(torch.load(crops, map_location="cpu", weights_only=True)["state"])
            self.crop_net.eval()

    @torch.inference_mode()
    def predict(self, frame):
        result = self.net.predict(frame, imgsz=640, rect=False, conf=.20,
                                  device=self.device, verbose=False)[0]
        boxes, classes, scores = [], [], []
        for l, t, r, b, conf, cls in result.boxes.data.tolist():
            box = list(map(round, (l, t, r, b)))
            if box[2] > box[0] and box[3] > box[1]:
                boxes.append(box)
                classes.append(int(cls))
                scores.append(conf)
        if not boxes:
            return []
        h, w = frame.shape[:2]
        scaled = [[l*1920/w, t*1080/h, r*1920/w, b*1080/h] for l,t,r,b in boxes]
        crops = [frame[t:b,l:r] for l,t,r,b in boxes]
        x = encode(self.encoder, crops, scaled, self.device)
        kit = probabilities(x, self.params["kit"]).tolist()
        pose = self.crop_net.scores(tiles(crops))[1].tolist() if self.crop_net else [None]*len(boxes)
        people = []
        for box, cls, conf, dist, crop in zip(boxes, classes, scores, kit, pose):
            # An uncertain detector label contributes less evidence in either direction.
            stance = .5 + (.5 if cls == 1 else -.5)*conf
            people.append(dict(box=box, kit_scores=dist, aim=stance, crop_aim=crop))
        return people


def blend(people, crop_weight):
    return [dict(p, aim=(1-crop_weight)*p["aim"] + crop_weight*p["crop_aim"]) for p in people]
