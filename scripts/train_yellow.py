"""Fit the stripe classifier on training boxes only."""
import argparse
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.nn import functional as F

if __package__:
    from .yellow import crop, network, tensor
else:
    from yellow import crop, network, tensor


def samples(folder, device):
    tiles, labels = [], []
    for path in sorted((folder / "images").glob("*.jpg")):
        image = cv2.imread(str(path))
        h, w = image.shape[:2]
        for k, x, y, _, _ in np.loadtxt(folder / "labels" / (path.stem + ".txt"), ndmin=2):
            if k in (0, 8):
                tiles.append(crop(image, x * w, y * h))
                labels.append(int(k == 8))
    return tensor(tiles, device), torch.tensor(labels, device=device)


def augment(x):
    n = len(x)
    def rand(*shape):
        return torch.rand(n, *shape, device=x.device)
    angle = rand() * (2 * torch.pi)
    scale = .85 + .30 * rand()
    a, b = angle.cos() * scale, angle.sin() * scale
    affine = torch.stack((a, -b, .2 * rand() - .1, b, a, .2 * rand() - .1), 1).view(n, 2, 3)
    grid = F.affine_grid(affine, x.shape, align_corners=False)
    x = F.grid_sample(x, grid, padding_mode="border", align_corners=False)
    return (x * (.8 + .4 * rand(1, 1, 1)) + .08 * rand(3, 1, 1) - .04).clamp(0, 1)


def main(out):
    torch.manual_seed(42)
    torch.set_num_threads(4)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    root = Path("dataset/reviewed")
    x, y = samples(root / "train", device)
    val, labels = samples(root / "valid", device)
    print("Train and validation counts", y.bincount().tolist(), labels.bincount().tolist(), flush=True)
    model = network().to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=.002)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=600)
    weights = 1 / y.bincount().float()[y]
    for step in range(600):
        idx = torch.multinomial(weights, 64, replacement=True)
        loss = F.cross_entropy(model(augment(x[idx])), y[idx])
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    model.eval()
    with torch.inference_mode():
        pred = model(val).argmax(1)
        print("Validation crop confusion, true by predicted", torch.bincount(
            2 * labels + pred, minlength=4).view(2, 2).tolist())
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.cpu().state_dict(), out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("runs/yellow.pt"))
    main(parser.parse_args().out)
