"""Fine-tune the shipped posture detector on the original train split only."""
import argparse
from pathlib import Path

from ultralytics import YOLO
from train_stance import prepare


def main(out, cache):
    out.mkdir(exist_ok=False, parents=True)
    config = prepare(cache, out/"data")
    model = YOLO("models/arena-stance.pt")
    if model.names != {0: "idle", 1: "aiming", 2: "staff"}:
        raise ValueError("Wrong starting detector")
    model.train(data=str(config), project=str(out.resolve()), name="detector",
                epochs=16, patience=6, imgsz=640, batch=8, workers=0, cache="ram",
                device=0, optimizer="AdamW", lr0=.00018, lrf=.1, freeze=6,
                warmup_epochs=1, seed=42, mosaic=0, close_mosaic=0,
                scale=.08, translate=.04, hsv_h=.004, hsv_s=.18, hsv_v=.22,
                fliplr=.5, flipud=0, degrees=.5, plots=False, verbose=False, amp=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--cache", type=Path, default=Path("runs/player_review/frames"))
    main(**vars(p.parse_args()))
