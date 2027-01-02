"""Annotate one image using both the 9-ball detector and the stripe classifier."""
import argparse
import os
from pathlib import Path

os.environ.setdefault("YOLO_OFFLINE", "true")
os.environ.setdefault("YOLO_AUTOINSTALL", "false")
import cv2
from scripts.detector import Detector, REVIEWED


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("--weights", type=Path, default=REVIEWED)
    parser.add_argument("--stripe", type=Path, help="Optional 1/9 classifier for offline comparisons")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("prediction.jpg"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output filename with --out")
    frame = cv2.imread(args.image)
    if frame is None:
        parser.error("Cannot read the input image")
    model = Detector(args.weights.resolve(), device="cpu" if args.cpu else None, use_stripe=True, stripe=args.stripe)
    result = model.predict(frame)
    if not cv2.imwrite(str(args.out), result.plot(conf=False, line_width=2)):
        raise SystemExit("Could not save output")
    print(len(result.boxes), "detections", [result.names[int(k)] for k in result.boxes.cls.tolist()])
    print("Saved", args.out)


if __name__ == "__main__":
    main()
