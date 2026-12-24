"""Fit a small two-head network using only the first two chronological splits."""
import argparse
import csv
import json
from pathlib import Path
import cv2
import torch
import torch.nn.functional as F
from arena_crops import CropNet, tiles
from train_arena import LABELS, KITS, crops


def augment(x):
    n = len(x)
    def noise(width):
        return torch.rand((n, width), device=x.device)*2-1
    affine = torch.zeros((n, 2, 3), device=x.device)
    affine[:, 0, 0] = noise(1).flatten().sign() * (.96 + .11*noise(1).flatten())
    affine[:, 1, 1] = .96 + .10*noise(1).flatten()
    affine[:, :, 2] = .09*noise(2)
    grid = F.affine_grid(affine, x.shape, align_corners=False)
    x = F.grid_sample(x, grid, padding_mode="border", align_corners=False)
    exposure = (1 + .35*noise(1) + .05*noise(3))[:, :, None, None]
    return (x*exposure).clamp(0, 1)


def run(cache, out, epochs, seed):
    torch.set_num_threads(3)
    cv2.setNumThreads(2)
    torch.manual_seed(seed)
    out.mkdir(parents=True, exist_ok=False)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    with LABELS.open() as f:
        rows = [r for r in csv.DictReader(f) if r['split'] in ('train','val')]
    x = tiles(c for c, box in crops(rows, None, cache)).to(device)
    kit = torch.tensor([KITS.index(r["kit"]) for r in rows], device=device)
    aim = torch.tensor([int(r["aiming"]) for r in rows], device=device)
    tr, va = [torch.tensor([i for i,r in enumerate(rows) if r["split"]==s], device=device)
              for s in ("train","val")]
    net = CropNet().to(device)
    optimizer = torch.optim.AdamW(net.parameters(), lr=.002)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, epochs)
    best = float('inf')
    with (out / "validation.jsonl").open("w") as log:
        for epoch in range(1, epochs+1):
            net.train()
            for i in tr[torch.randperm(len(tr), device=device)].split(48):
                scores = net(augment(x[i]))
                loss = F.cross_entropy(scores[:,:3], kit[i]) + F.cross_entropy(scores[:,3:], aim[i])
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                optimizer.step()
            schedule.step()
            net.eval()
            with torch.no_grad():
                k, a = net.scores(x[va])
                err = float(F.nll_loss(k.clamp_min(1e-8).log(), kit[va]) +
                            F.binary_cross_entropy(a, aim[va].float()))
                stats = dict(epoch=epoch, loss=err, kit=int((k.argmax(1)==kit[va]).sum()),
                             aim=int(((a>.5)==aim[va]).sum()), samples=len(va))
            print(json.dumps(stats), file=log, flush=True)
            if err < best:
                best = err
                torch.save(dict(state=net.state_dict(), validation=stats, seed=seed), out/"best.pt")
                print(stats, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path("runs/player_review/frames"))
    p.add_argument("--out", type=Path, default=Path("runs/arena_crops"))
    p.add_argument("--epochs", type=int, default=45)
    p.add_argument("--seed", type=int, default=27)
    run(**vars(p.parse_args()))
