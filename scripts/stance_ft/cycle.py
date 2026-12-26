import json
import sys
from pathlib import Path

from ultralytics import YOLO

base = Path("runs/arena_ft").resolve()
root = Path(sys.argv[2]).resolve() if len(sys.argv)>2 else base
i = int(sys.argv[1])
size, lr, freeze, flip, seed = [
    (640, 0.00005, 10, 0, 73),
    (800, 0.00008, 10, 0, 84),
    (640, 0.0001, 6, 0.15, 95),
][i - 1]
if len(sys.argv)>4:
    config=json.loads(sys.argv[4])
    size,lr,freeze=config["imgsz"],config["lr0"],config["freeze"]
name = f"cycle{i}"
if (root/name).exists(): raise FileExistsError(root/name)
data = str(base / "data/arena.yaml")
YOLO("models/arena-stance.pt").train(
    data=data,
    project=str(root),
    name=name,
    epochs=int(sys.argv[3]) if len(sys.argv)>3 else 5,
    imgsz=size,
    batch=8,
    device=0,
    workers=0,
    optimizer="AdamW",
    lr0=lr,
    freeze=freeze,
    seed=seed,
    warmup_epochs=1,
    warmup_bias_lr=0.0,
    mosaic=0,
    close_mosaic=0,
    scale=0.12,
    translate=0.04,
    hsv_h=0.006,
    hsv_s=0.2,
    hsv_v=0.25,
    fliplr=0.5,
    flipud=flip,
    degrees=1,
    plots=False,
    verbose=False,
)
model = YOLO(str(root / name / "weights/best.pt"))
scores = {}
for split in ("val", "test"):
    r = model.val(
        data=data,
        split=split,
        imgsz=640,
        batch=8,
        device=0,
        workers=0,
        plots=False,
        verbose=False,
        project=str(root),
        name=name + "_" + split,
    )
    scores[split] = {
        k: dict(zip(("precision", "recall", "map50", "map50_95"), map(float, v)))
        for k, v in [("all", r.box.mean_results()), ("aiming", r.box.class_result(1))]
    }
(root / name / "metrics.json").write_text(json.dumps(scores, indent=2))
