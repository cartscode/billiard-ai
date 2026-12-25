"""Fine-tune the arena detector for one-pass color and stance detection."""
import argparse
from pathlib import Path
from train_stance import prepare


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("runs/player_review/frames"))
    parser.add_argument("--video", type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/joint-live"))
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    from ultralytics import YOLO
    if args.resume:
        YOLO(str(args.out/"detector/weights/last.pt")).train(resume=True)
    else:
        data = prepare(args.cache, args.out / "data", args.video, joint=True)
        YOLO("models/arena-stance.pt").train(data=str(data), project=str(args.out.resolve()),
            name="detector", epochs=20, imgsz=640, batch=8, device=0, workers=0, cache="ram",
            patience=8, optimizer="AdamW", lr0=.0008, freeze=8, warmup_epochs=1, seed=43,
            mosaic=0, close_mosaic=0, scale=.12, translate=.04, hsv_h=.002, hsv_s=.25,
            hsv_v=.35, fliplr=.5, flipud=0, degrees=1, plots=False, verbose=False, amp=True)
