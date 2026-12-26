"""Train a camera-specific posture detector on reviewed Sharks frames."""

import argparse
import csv
import shutil
from collections import defaultdict
from pathlib import Path


def prepare(cache, root, video=None):
    groups = defaultdict(list)
    with (Path(__file__).resolve().parents[1] / "arena_labels.csv").open() as f:
        for row in csv.DictReader(f):
            split = row["split"]
            if split not in ("train", "val", "test"):
                continue
            idx, rem = divmod(int(row["frame"]) - 120, 360)
            if rem:
                raise ValueError("Unexpected sample time")
            x, y, r, b = (int(row[k]) for k in ("left", "top", "right", "bottom"))
            cls = int(row["aiming"]) if row["kit"] != "other" else 2
            groups[split, idx].append(
                f"{cls} {(x + r) / 3840} {(y + b) / 2160} {(r - x) / 1920} {(b - y) / 1080}"
            )
    if video is not None:
        import cv2

        cache.mkdir(parents=True, exist_ok=False)
        cap = cv2.VideoCapture(str(video))
        try:
            if (int(cap.get(3)), int(cap.get(4)), int(cap.get(7))) != (
                1920,
                1080,
                191777,
            ) or abs(cap.get(5) - 60) > 0.01:
                raise ValueError("Expected the 1080p60 Sharks match")
            for split, idx in sorted(groups):
                frame = 120 + idx * 360
                if not cap.set(1, frame):
                    raise OSError(frame)
                ok, image = cap.read()
                if not ok or not cv2.imwrite(str(cache / f"{idx}.jpg"), image, [1, 95]):
                    raise OSError(frame)
        finally:
            cap.release()
    for (split, idx), labels in groups.items():
        for folder in ("images", "labels"):
            (root / folder / split).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cache / f"{idx}.jpg", root / "images" / split / f"{idx}.jpg")
        (root / "labels" / split / f"{idx}.txt").write_text("\n".join(labels) + "\n")
    config = root / "arena.yaml"
    config.write_text(
        f"path: {root.resolve().as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames: [idle, aiming, staff]\n"
    )
    return config.resolve()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("runs/arena_ft/frames"))
    parser.add_argument(
        "--video", type=Path, help="Extract train and validation JPEGs to a fresh cache"
    )
    parser.add_argument("--out", type=Path, default=Path("runs/arena_ft"))
    args = parser.parse_args()
    from ultralytics import YOLO

    data = prepare(args.cache, args.out / "data", args.video)
    YOLO("models/arena-stance.pt").train(
        data=str(data),
        project=str(args.out.resolve()),
        name="detector",
        epochs=8,
        imgsz=640,
        batch=8,
        device=0,
        workers=0,
        cache=False,
        patience=9,
        optimizer="AdamW",
        lr0=0.0002,
        freeze=8,
        warmup_epochs=2,
        seed=42,
        mosaic=0,
        close_mosaic=0,
        scale=0.15,
        translate=0.06,
        hsv_h=0.006,
        hsv_s=0.25,
        hsv_v=0.3,
        fliplr=0.5,
        flipud=0.3,
        degrees=1,
        plots=False,
        verbose=False,
        amp=True,
    )
