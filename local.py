"""Prepare the adjacent Roboflow export and run local detector experiments."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "dataset"
NAMES = [f"{i}_ball" for i in range(1, 10)] + ["cue_ball", "pocket"]
REPEATED = "cc1fd5758c5ba7d145a4d41e97c33f24802a2d30298c470373a9e3bffaba82f7"


def prepare(source, dest=DATA):
    """Never modify the export or overwrite local work."""
    if dest.exists():
        raise SystemExit(f"{dest} already exists. Keeping your local edits.")
    counts = {}
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp) / "data"
        for split in ("train", "valid", "test"):
            folder = source / split
            images = sorted((folder / "images").glob("*.jpg"))
            labels = {p.stem for p in (folder / "labels").glob("*.txt")}
            if not images or {p.stem for p in images} != labels:
                raise ValueError(f"Missing or unpaired files in {folder}")
            for part in ("images", "labels"):
                (stage / split / part).mkdir(parents=True)
            total = 0
            for image in images:
                label = folder / "labels" / (image.stem + ".txt")
                raw = label.read_bytes()
                rows = raw.decode("utf-8-sig").splitlines()
                # The audited 163856 file has an extra cue box and two full label sets.
                if split == "valid" and hashlib.sha256(raw).hexdigest() == REPEATED:
                    rows = rows[1:16]
                    print("Kept lines 2-16 of", label.name)
                for row in rows:
                    c, x, y, w, h = row.split()
                    x, y, w, h = map(float, (x, y, w, h))
                    if not (int(c) in range(len(NAMES)) and 0 < w <= 1 and 0 < h <= 1
                            and w/2 - 1e-7 <= x <= 1 - w/2 + 1e-7
                            and h/2 - 1e-7 <= y <= 1 - h/2 + 1e-7):
                        raise ValueError(f"Invalid box in {label}: {row}")
                total += len(rows)
                shutil.copyfile(image, stage / split / "images" / image.name)
                (stage / split / "labels" / label.name).write_text(
                    "".join(row + "\n" for row in rows), encoding="utf-8", newline="\n")
            counts[split] = (len(images), total)
        config = {"path": dest.resolve().as_posix(), "train": "train/images",
                  "val": "valid/images", "test": "test/images", "names": NAMES}
        (stage / "data.yaml").write_text(
            "".join(f"{k}: {json.dumps(v)}\n" for k, v in config.items()), encoding="utf-8")
        stage.rename(dest)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "check", "validate", "train", "test"])
    parser.add_argument("--source", type=Path, default=ROOT.parent)
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--reviewed", action="store_true", help="Use the visually corrected copy")
    parser.add_argument("--name", help="Run output folder under runs/")
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--patience", type=int, default=15,
                        help="Stop after this many epochs without improvement. Use 0 for the full run.")
    parser.add_argument("--cache-ram", action="store_true", help="Cache decoded training images in RAM")
    parser.add_argument("--batch", type=int, default=2)
    args = parser.parse_args()
    if args.action == "prepare":
        print("Images and boxes:", prepare(args.source.resolve()))
        from scripts.review import build
        build(DATA)
        return
    os.environ["YOLO_OFFLINE"] = "true"
    os.environ["YOLO_CONFIG_DIR"] = str(ROOT / ".local")
    os.environ["YOLO_AUTOINSTALL"] = "false"
    folder = DATA / "reviewed" if args.reviewed else DATA
    config = folder / "data.yaml"
    if not config.is_file():
        parser.error("First run python local.py prepare")
    if args.action == "test" and not args.weights:
        parser.error("Specify --weights for the final test.")
    weights = args.weights or ROOT / "models/9ball.pt"
    if not weights.is_file():
        parser.error(f"Missing local weights: {weights}")
    import torch
    from ultralytics import YOLO, settings
    disable = ("sync", "wandb", "comet", "mlflow", "clearml", "hub", "neptune", "raytune")
    settings.update({key: False for key in disable if key in settings})
    device = 0 if torch.cuda.is_available() else "cpu"
    print("Device:", torch.cuda.get_device_name(0) if device == 0 else device)
    model = YOLO(str(weights))
    if [model.names[i] for i in range(len(model.names))] != NAMES:
        parser.error("Weights do not match the 11 dataset classes.")
    if args.action == "check":
        image = next((folder / "valid/images").glob("*.jpg"))
        result = model.predict(str(image), imgsz=args.imgsz, device=device, conf=0.35)[0]
        print(f"{image.name}: {len(result.boxes)} detections")
        return
    params = dict(data=str(config), imgsz=args.imgsz, device=device, batch=args.batch,
                  workers=0, project=str(ROOT / "runs"), name=args.name or args.action)
    if args.action == "train":
        if args.patience < 0 or args.epochs < 1:
            parser.error("Expected nonnegative patience and at least one epoch.")
        if device == "cpu":
            parser.error("CUDA unavailable. Check the PyTorch installation before training.")
        model.train(**params, epochs=args.epochs, patience=args.patience, seed=42, amp=True,
                    cache="ram" if args.cache_ram else False,
                    freeze=10, optimizer="AdamW", lr0=0.0003, lrf=0.1, cos_lr=True,
                    warmup_epochs=1.0, warmup_bias_lr=0.001, nbs=16,
                    hsv_h=0.0, hsv_s=0.15, hsv_v=0.15, mosaic=0.0, close_mosaic=0,
                    flipud=0.5, scale=0.12, translate=0.04, plots=True)
    else:
        # Use the dashboard threshold to measure deployed precision and recall.
        result = model.val(**params, split="test" if args.action == "test" else "val",
                           conf=0.35, plots=True)
        matrix = result.confusion_matrix.matrix
        for i in (0, 8):
            precision = matrix[i, i] / max(1, matrix[i, :].sum())
            recall = matrix[i, i] / max(1, matrix[:, i].sum())
            print(f"{NAMES[i]} at 0.35: precision {precision:.3f}, recall {recall:.3f}")


if __name__ == "__main__":
    main()
