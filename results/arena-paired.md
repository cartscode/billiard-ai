# Sharks Arena player review v3

This tracker is for a fixed camera and two different shirts, lime and yellow. It identifies jerseys and suggests who appears to be aiming. It cannot verify cue contact, decide turns or award points. The ball detector and scoreboard are unchanged.

## Run the preview

Extract the ZIP and open PowerShell there. Supply the original 1080p60 recording separately. Skip installation if using the existing project environment.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/replay_players.py videos/sharks-arena.mp4 --start 2490 --seconds 60 --out runs/preview-v3
```

Use a fresh output directory. Add `--cpu` for CPU inference. The script writes a silent 720p preview and per-frame JSON at six samples per second. Add `--policy results/arena-stance.json` to run the previous tracker.

## What changed

The tracker uses the existing person, jersey and posture models. When a separate, more confident track already accounts for one shirt, the tracker discounts that color on the weaker track. It preserves the probability of a nonplayer and skips overlapping or poorly lit boxes. The minimum brightness comes from the dimmest labeled player crop in training. Pairing is specific to different jerseys. Use the previous policy if players share a color.

A separate color classifier was trained on 560 reviewed crops. Its best blend tied the existing jersey classifier with pairing on validation, so the default replay skips the extra classifier. The package includes those experimental weights for reproducibility.

## Results on the same 167 reviewed frames

| Metric | v2 | Paired | Paired with brightness check |
|---|---:|---:|---:|
| Correct jersey, of 311 player appearances | 282 | 296 | 296 |
| Missing or uncertain | 28 | 14 | 14 |
| Incorrect jersey | 1 | 1 | 1 |
| Other labeled as player, of 23 | 0 | 1 | 0 |
| Correct aiming player, of 56 | 38 | 41 | 41 |
| Wrong aiming player | 0 | 0 | 0 |
| False aiming calls | 2 | 2 | 2 |
| Aiming F1 | 79.17% | 82.83% | 82.83% |

Validation improved from 156 to 161 correct jersey matches in 162 appearances. Reviewing a dark background box at 45:26 in the later test interval prompted the brightness check. The threshold of 23 on a 0–255 scale came from training images. Both later results are diagnostic. The original labels are unchanged, including the disputed jersey assignment at 50:26. See `results/arena-paired.json` for disagreement timestamps.

## Reproduce the comparison

Follow the v2 training guide in `results/arena-stance.md` to generate the two input files with the same base weights, or run these commands with the bundled weights and the project environment activated.

```powershell
python scripts/sample_players.py videos/sharks-arena.mp4 runs/original.jsonl
python scripts/sample_players.py videos/sharks-arena.mp4 runs/stance.jsonl --stance-model models/arena-stance.pt
python scripts/train_shirts.py --original runs/original.jsonl --stance runs/stance.jsonl --out runs/new-shirts
python scripts/calibrate_shirts.py runs/new-shirts/windows.jsonl runs/new-policy.json
python scripts/replay_players.py videos/sharks-arena.mp4 --policy runs/new-policy.json --shirts runs/new-shirts/shirts.npz --start 2490 --seconds 60 --out runs/new-preview
```

Each evaluation window ends on a reviewed frame and uses five previous samples. A predicted box must match a labeled box at intersection over union of at least 0.5, one to one. Unknown, unmatched and nonplayer predictions on a player count as misses. The labels came from visual review of detector proposals. Unlabeled people and extra detections outside the annotations are outside this identity comparison. The same match was used during development. Use another match with independently verified timestamps to measure performance on new footage.
