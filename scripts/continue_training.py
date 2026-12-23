"""Fine-tune a local 9-ball checkpoint at 1280 pixels with a low learning rate."""
import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_CONFIG_DIR=str(ROOT / ".local"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", type=Path, default=ROOT / "models/9ball-full60.pt")
    parser.add_argument("--data", type=Path, default=ROOT / "dataset/reviewed/data.yaml")
    parser.add_argument("--name", default="continuation_1280")
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--batch", type=int, default=4)
    args = parser.parse_args()
    if not args.weights.is_file() or not args.data.is_file():
        parser.error("Missing weights or dataset configuration")
    if args.epochs < 1 or args.batch < 1 or Path(args.name).name != args.name:
        parser.error("Provide a new run name, positive epochs and batch size")
    if (ROOT / "runs" / args.name).exists():
        parser.error("Choose an unused name to preserve existing checkpoints")
    import torch
    from ultralytics import YOLO, settings

    if not torch.cuda.is_available():
        parser.error("CUDA is required for this training profile")
    torch.set_num_threads(4)
    integrations = ("sync", "wandb", "comet", "mlflow", "clearml", "hub", "neptune", "raytune")
    settings.update({k: False for k in integrations if k in settings})
    model = YOLO(str(args.weights.resolve()))
    expected = [f"{i}_ball" for i in range(1, 10)] + ["cue_ball", "pocket"]
    if list(model.names.values()) != expected:
        parser.error("Expected the 11-class 9-ball detector")
    model.train(data=str(args.data.resolve()), project=str(ROOT / "runs"), name=args.name,
                imgsz=1280, batch=args.batch, epochs=args.epochs, patience=0, device=0,
                seed=42, workers=0, cache="ram", amp=True, freeze=10, optimizer="AdamW",
                lr0=0.00006, lrf=0.15, cos_lr=True, nbs=16, warmup_epochs=1,
                warmup_bias_lr=0.0001, hsv_h=0, hsv_s=0.12, hsv_v=0.12,
                flipud=0.5, scale=0.12, translate=0.04, mosaic=0, close_mosaic=0,
                plots=False)


if __name__ == "__main__":
    main()
