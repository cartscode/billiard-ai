"""Compare heads on reviewed holdout crops, not on full match detection."""

import csv
import json

import torch
from arena_players import KITS, ROOT, encode, probabilities
from train_arena import LABELS, crops
from ultralytics import YOLO


def main():
    torch.set_num_threads(3)
    run = ROOT / "runs/sba12-players"
    cache = ROOT / "runs/arena_ft/frames"
    net = YOLO(str(ROOT / "yolo26n.pt"))
    with LABELS.open() as f:
        labels = list(csv.DictReader(f))
    report = {}
    for split in ("val", "test"):
        rows = [r for r in labels if r["split"] == split]
        features = []
        for i in range(0, len(rows), 32):
            images, boxes = zip(*crops(rows[i : i + 32], None, cache))
            features.append(
                encode(net, images, boxes, 0 if torch.cuda.is_available() else "cpu")
            )
        x = torch.cat(features)
        y = torch.tensor([KITS.index(r["kit"]) for r in rows])
        aim = torch.tensor([int(r["aiming"]) for r in rows])
        report[split] = {}
        for model in [
            ROOT / "models/arena-players.pt",
            *sorted(run.glob("cycle-*.pt")),
        ]:
            params = torch.load(model, weights_only=True, map_location="cpu")
            kit = probabilities(x, params["kit"]).argmax(1)
            stance = probabilities(x, params["aim"]).argmax(1)
            report[split][model.name] = dict(
                n=len(rows),
                correct_kit=int((kit == y).sum()),
                correct_aim=int((stance == aim).sum()),
                staff_as_player=int(((kit != 0) & (y == 0)).sum()),
            )
    print(report)
    (run / "holdout.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
