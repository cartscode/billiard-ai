"""Fine-tune the ball model and the 1-or-9 check for other light. Writes new files only.

python scripts/train_light.py balls  --images DIR --valid DIR --weights models/9ball-racks.pt --out NEW_DIR
python scripts/train_light.py yellow --images DIR --valid DIR --out NEW_DIR
DIR holds images/ and labels/. Compare with scripts/score_light.py before using a result.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np

if __package__:
    from .relight import relight
else:
    from relight import relight

NAMES = [f"{i}_ball" for i in range(1, 10)] + ["cue_ball", "pocket"]


def without_paths(path):
    """Keep only the last part of the folder names saved in a model file, so it can be shared."""
    import torch

    saved = torch.load(path, weights_only=False, map_location="cpu")
    inner = getattr(saved.get("model"), "__dict__", {})  # the model keeps its own copy of the settings
    more = inner.get("args") or {}
    for args in (saved["train_args"], inner, more if isinstance(more, dict) else vars(more)):
        for key in ("data", "project", "save_dir", "model", "pt_path"):
            if isinstance(args.get(key), (str, Path)):
                args[key] = str(args[key]).replace("\\", "/").rstrip("/").split("/")[-1]
    torch.save(saved, path)


def balls(a):
    os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", YOLO_CONFIG_DIR=str(a.out / "config"))
    import torch
    from ultralytics import YOLO
    from ultralytics.data import augment

    torch.set_num_threads(4)
    rng = np.random.default_rng(42)

    def apply_image(self, labels, params=None):
        labels["img"] = relight(labels["img"], rng)
        return labels

    augment.RandomHSV.apply_image = apply_image  # workers=0 keeps this in one process
    data = a.out / "data.yaml"
    sets = dict(train=(a.images / "images").resolve().as_posix(), val=(a.valid / "images").resolve().as_posix())
    data.write_text(json.dumps(dict(sets, names=NAMES)))  # JSON is valid YAML
    model = YOLO(str(a.weights))
    if list(model.names.values()) != NAMES:
        raise SystemExit("Expected the 11-class ball model")
    model.train(data=str(data), project=str(a.out), name="balls", imgsz=a.size, batch=4, nbs=16, workers=0,
                epochs=a.epochs, patience=0, save_period=5, device=0, seed=42, cache="ram", amp=True,
                freeze=a.freeze, optimizer="AdamW", lr0=a.rate, lrf=0.1, cos_lr=True, warmup_epochs=1,
                warmup_bias_lr=0.0001, flipud=0.5, scale=0.2, translate=0.04, degrees=2, mosaic=0,
                close_mosaic=0, erasing=0, plots=False)
    for name in ("last.pt", "best.pt"):
        without_paths(a.out / "balls" / "weights" / name)


def yellow(a):
    import cv2
    import torch
    from torch.nn import functional as F

    if __package__:
        from .train_yellow import augment
        from .yellow import crop, network, tensor
    else:
        from train_yellow import augment
        from yellow import crop, network, tensor
    torch.manual_seed(42)
    torch.set_num_threads(4)
    rng = np.random.default_rng(42)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    def tiles(folder, copies):
        out, names = [], []
        for path in sorted((folder / "images").glob("*.jpg")):
            image = cv2.imread(str(path))
            h, w = image.shape[:2]
            rows = np.loadtxt(folder / "labels" / f"{path.stem}.txt", ndmin=2)
            for k, x, y, *_ in rows[np.isin(rows[:, 0], (0, 8))]:
                tile = crop(image, x * w, y * h)
                out += [tile] + [relight(tile, rng) for _ in range(copies)]
                names += [int(k == 8)] * (copies + 1)
        return tensor(out, device), torch.tensor(names, device=device)

    x, y = tiles(a.images, 40)
    val, truth = tiles(a.valid, 10)
    print("Training and checking crops", y.bincount().tolist(), truth.bincount().tolist(), flush=True)
    model = network().to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=0.002)
    plan = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.steps)
    weights = 1 / y.bincount().float()[y]
    for _ in range(a.steps):
        i = torch.multinomial(weights, 64, replacement=True)
        loss = F.cross_entropy(model(augment(x[i])), y[i])
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        plan.step()
    model.eval()
    with torch.inference_mode():
        said = model(val).argmax(1)
    print("Checking crops, true by said", torch.bincount(2 * truth + said, minlength=4).view(2, 2).tolist())
    torch.save(model.cpu().state_dict(), a.out / "yellow.pt")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("part", choices=["balls", "yellow"])
    p.add_argument("--images", type=Path, required=True)
    p.add_argument("--valid", type=Path, required=True)
    p.add_argument("--weights", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--freeze", type=int, default=10, help="first layers kept as they are; 0 needs a 6 GB card at 1280")
    p.add_argument("--size", type=int, default=1280)
    p.add_argument("--rate", type=float, default=0.0002)
    p.add_argument("--steps", type=int, default=1500)
    args = p.parse_args()
    if args.part == "balls" and not (args.weights and args.weights.is_file()):
        p.error("Give the starting model with --weights")
    args.out.mkdir(parents=True)  # stops if it exists, so nothing is overwritten
    globals()[args.part](args)
