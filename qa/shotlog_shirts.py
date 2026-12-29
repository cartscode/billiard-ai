"""How well shirts are recognised after a short teach step, using only measurements stored in this repository.

models/jerseys.npz holds 560 measured people (lime, yellow, neither) from the training part of one recorded
match. Samples are taken from the first quarter, and the last 60 % is tested. Its seven hue shares stand in for
the hues in shotlog.shirts.look. It says nothing about other shirts, other matches or who was aiming.

    python qa/shotlog_shirts.py
"""

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shotlog.shirts import MOST, Shirts  # noqa: E402

with np.load(ROOT / "models/jerseys.npz") as a:
    x, y = a["x"].astype(float), a["y"]
share = x[:, [28 + 4 * k for k in range(7)]] ** 2  # part of the chest in each hue band
rows = np.sqrt(np.column_stack([share, np.clip(1 - share.sum(1), 0, 1)]))
rows /= np.linalg.norm(rows, axis=1, keepdims=True)


def trial(seed, samples, officials, pooled):
    rng = np.random.default_rng(seed)
    where = [np.flatnonzero(y == k) for k in range(3)]
    shirts = Shirts(2)
    for shirt, k in ((0, 1), (1, 2)):
        for i in rng.choice(where[k][: len(where[k]) // 4], samples, False):
            shirts.teach(shirt, rows[i])
    for i in where[0][:officials]:
        shirts.teach(None, rows[i])
    result = np.zeros((3, 3), int)  # truth by answer: neither, lime, yellow
    for k in range(3):
        test = where[k][33 if not k else int(0.4 * len(where[k])) :]
        for j in range(0, len(test) - pooled + 1, pooled):
            votes = np.mean([shirts.of(rows[i]) for i in test[j : j + pooled]], 0)
            result[k, votes.argmax() if votes.max() >= 0.65 else 0] += 1
    return result


def pct(value, digits):
    return round(float(value), digits)


out = []
for samples in (5, 12, MOST):
    for officials in (0, MOST):
        for pooled in (1, 4):
            m = sum(trial(s, samples, officials, pooled) for s in range(5))
            players = m[1:].sum()
            row = dict(samples=samples, officials=officials, pictures=pooled, right=pct(100 * (m[1, 1] + m[2, 2]) / players, 1),
                       wrong=pct(100 * (m[1, 2] + m[2, 1]) / players, 1), unknown=pct(100 * m[1:, 0].sum() / players, 1),
                       official_called_player=pct(100 * m[0, 1:].sum() / max(1, m[0].sum()), 1))
            out.append(row)
            print(row)
if len(sys.argv) > 1:
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1) + "\n", encoding="utf8", newline="\n")
