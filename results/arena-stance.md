# Sharks Arena player review v2

Use the player overlay to review who appears to be aiming in this match. The two identities are shirt colors. Cue contact, legal shots, fouls and points still require verification. The dashboard and ball models are unchanged.

## Replay

On Windows, extract the ZIP and open PowerShell in the extracted directory. Use Python 3.12. If you have the project environment already, skip the first two commands. Supply the original recording separately and choose a new output directory.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/replay_players.py videos/sharks-arena.mp4 --policy results/arena-stance.json --start 2490 --seconds 60 --out runs/preview-v2
```

Add `--cpu` for CPU inference. The output contains a silent 720p preview and a JSON record per sample. The default stride processes six frames per second on this 60 fps source. Track IDs are short-lived. To repeat the old tracked baseline use `--policy results/arena-tracking.json`.

## Evaluation

| Tracker | Correct of 56 | Misses | Wrong jersey | False alarms | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original | 34 | 22 | 0 | 4 | 89.47% | 60.71% | 72.34% |
| New detector alone with jersey classifier | 24 | 32 | 0 | 1 | 96.00% | 42.86% | 59.26% |
| Combined v2 | 38 | 18 | 0 | 2 | 95.00% | 67.86% | 79.17% |

The 167 test frames include 111 without labeled aim. The combined tracker correctly withheld a call on 109 of those. Review the disagreements before drawing conclusions about shot events. For example, at 43:26 and 49:56 the model flagged Lime where there was no aiming label. The comparison retains all original labels.

We used the original 1920 × 1080 match and the same visual labels as v1. Each sample ends on a reviewed frame and includes the five preceding frames at a ten-frame stride. We reset tracking for every window. A correct call must match the labeled jersey. Calling the wrong person costs both precision and recall. An abstention on a labeled aiming frame counts as a miss.

The labels come from reviewing detections sampled every six seconds. Only frames with at least one retained annotation are in this comparison. Ambiguous proposals were omitted. An unmarked player may still be visible. The later interval has been used to report earlier trials, so a different match is needed for an independent assessment.

## Training and verification

The posture detector learns idle player, aiming player and other person from boxes in the training interval. The crop network learns posture and kit jointly. We retain the original jersey head for inference. We select the posture blend and thresholds on the 83 validation frames. The saved JSON includes each validation trial and all later disagreements with timestamps.

The detector completed 24 epochs, resuming after epoch 7. The crop network completed 45 epochs with lowest validation loss at epoch 21. Training used 560 boxes from 273 frames before 27:26. Validation used 177 boxes before 35:44. The winning combination made 25 correct calls in 27 labeled validation poses. It keeps the original person boxes, matches detections one to one at an intersection over union of at least 0.35, averages the two jersey distributions and gives the new detector 75% of the posture weight on matched boxes. Unmatched boxes keep their original estimates. The crop network received zero weight and is skipped during v2 replay. Its checkpoint is included for reproducibility.

Use the original 191,777-frame file and fresh output paths. Run from the project root with the environment activated. The first command extracts training and validation images to a new cache and trains on a CUDA GPU. The second uses the same cache. The bundled base model and jersey head are required.

```powershell
python scripts/train_stance.py --video videos/sharks-arena.mp4 --cache runs/new-cache --out runs/new-stance
python scripts/train_crops.py --cache runs/new-cache --out runs/new-crops
python scripts/sample_players.py videos/sharks-arena.mp4 runs/new-windows.jsonl --stance-model runs/new-stance/detector/weights/best.pt --crop-model runs/new-crops/best.pt
python scripts/sample_players.py videos/sharks-arena.mp4 runs/original-windows.jsonl
python scripts/calibrate_stance.py runs/new-windows.jsonl runs/new-policy.json --original runs/original-windows.jsonl
python scripts/replay_players.py videos/sharks-arena.mp4 --policy runs/new-policy.json --stance-model runs/new-stance/detector/weights/best.pt --crop-model runs/new-crops/best.pt --start 2490 --seconds 60 --out runs/new-preview
```
