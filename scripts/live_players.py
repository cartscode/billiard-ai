"""Player stream for the two-camera arena check."""
import json
from pathlib import Path

from arena_players import ROOT, ArenaPlayers
from arena_timing import adjust_aim
from fuse_players import fuse
from player_tracks import PlayerTracks, suggest
from shirt_color import brightness, distinct
from stance_players import StancePlayers
from ultralytics import YOLO

JOINT_NAMES = ["lime", "lime_aim", "yellow", "yellow_aim", "other"]


class Joint:
    def __init__(self, weights, device):
        self.net = YOLO(str(weights))
        if self.net.names != dict(enumerate(JOINT_NAMES)):
            raise ValueError("Expected the five-class Sharks player model")
        self.device = device

    def predict(self, frame):
        output = self.net.predict(frame, conf=.2, imgsz=640, rect=False, verbose=False,
                                  device=self.device)[0]
        people = []
        for left, top, right, bottom, conf, cls in output.boxes.data.tolist():
            box = list(map(round, (left, top, right, bottom)))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            cls = int(cls)
            name = 0 if cls == 4 else 1 + cls//2
            # One-hot votes weighted by detection confidence, not calibrated probabilities.
            votes = [(1-conf)/3]*3
            votes[name] += conf
            aim = .5 + (.5 if cls in (1,3) else -.5)*conf
            people.append(dict(box=box,kit_scores=votes,aim=aim))
        return people


class PlayerStream:
    def __init__(self, device, joint=None, original_timing=False):
        self.tracker = PlayerTracks()
        self.original = None
        self.timing = None
        if joint:
            self.model = Joint(joint, device)
            self.settings = dict(jersey=.5, stance=.75, pair_strength=0, min_light=0)
        else:
            self.settings = json.loads((ROOT/"results/arena-paired.json").read_text())["policy"]
            if self.settings["crop_weight"] or self.settings["color_weight"]:
                raise ValueError("Use the published v3 policy")
            self.model = StancePlayers(device=device,crops=None)
            self.original = ArenaPlayers(device=device)
            if not original_timing:
                timing = json.loads((ROOT/"results/arena-timing.json").read_text())
                self.timing = timing["model"]
                self.settings["stance"] = timing["threshold"]

    def update(self, frame, seconds):
        p = self.settings
        people = self.model.predict(frame)
        if self.original:
            people = fuse(self.original.predict(frame),people,p["detector_weight"])
            people = brightness(frame, people)
        people = self.tracker.update(people,seconds)
        people = distinct(people,p["pair_strength"],p["min_light"])
        if self.timing:
            people = adjust_aim(self.tracker,people,self.timing)
        return suggest(people,p["jersey"],p["stance"])
