import json
import os
from pathlib import Path

import numpy as np
from ultralytics import YOLO

dataset = Path("runs/arena_ft").resolve()
root = Path(os.getenv("STANCE_ROOT", "runs/arena_ft")).resolve()
split = os.getenv("STANCE_SPLIT", "test")
if split not in ("test", "val"):
    raise ValueError("Choose val or test")
output = root / (
    "dashboard_metrics.json" if split == "test" else "validation_metrics.json"
)
out = {}
for i in range(4):
    name = "cycle" + str(i) if i else "current"
    m = YOLO(str(root / name / "weights/best.pt") if i else "models/arena-stance.pt")

    scores = []
    total = 0
    for r in m.predict(
        str(dataset / "data/images" / split),
        stream=True,
        verbose=False,
        device=0,
        conf=0.25,
    ):
        a = np.loadtxt(
            dataset / "data/labels" / split / (Path(r.path).stem + ".txt"), ndmin=2
        )
        g = a[a[:, 0] == 1, 1:] * [1920, 1080, 1920, 1080]
        total += len(g)

        targets = [[x - w / 2, y - h / 2, x + w / 2, y + h / 2] for x, y, w, h in g]
        for x, y, u, v, c, k in r.boxes.data.cpu().numpy():
            if k != 1:
                continue
            ious = []
            for l, t, b, d in targets:
                inter = max(0, min(u, b) - max(x, l)) * max(0, min(v, d) - max(y, t))
                ious.append(inter / ((u - x) * (v - y) + (b - l) * (d - t) - inter))
            hit = max(ious, default=0) >= 0.5
            if hit:
                targets.pop(int(np.argmax(ious)))
            scores.append((float(c), bool(hit)))

    def metric(th, scores, total):
        tp = sum(h for c, h in scores if c >= th)
        n = sum(c >= th for c, h in scores)
        return {
            "tp": tp,
            "fp": n - tp,
            "fn": total - tp,
            "f1": 2 * tp / (n + total),
        }

    out[name] = metric(0.25, scores, total)
    output.write_text(json.dumps(out, indent=2))
    print(name, out[name], flush=True)
