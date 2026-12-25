# Repeated Sharks player training

The aim of this run was to get closer to identifying every labeled player and every aiming moment while avoiding calls on staff and idle frames. These are match-specific measurements. The separate overhead ball detector and scoring logic were unchanged.

## Classifiers

Six rounds each fitted a jersey classifier and an aiming classifier with regularized logistic regression. The 560 labeled training crops came from 273 frames. The additional views used blur, tighter cropping and increased exposure. Each refit used only the training interval. Selection required a strict improvement without reducing correct player counts, aiming precision or aiming F1, or increasing incorrect identities or staff false positives.

The best of these jersey trials reached 159/162 correct on the validation segment. The best aiming trial reached 92.59% F1. The shipped heads scored 161/162 and 94.55% respectively. No head was replaced. The run stopped at six consecutive rounds without improvement.

## Posture detector

A second experiment continued the shipped three-class detector. Validation mAP50-95 peaked at 73.77% at epoch 9, up from 70.38% in the earlier detector training log. Six further epochs did not exceed that peak. The following comparison uses the full jersey and posture decision on the same 83 validation windows, with the same tracking and confidence settings. Each window contains six frames and ends on the reviewed frame.

| Detector | Correct IDs | Correct aim | False alarms | Missed aim | Aim F1 |
|---|---:|---:|---:|---:|---:|
| Shipped | 161/162 | 26/27 | 2 | 1 | 94.55% |
| Continued | 161/162 | 23/27 | 1 | 4 | 90.20% |

The continued detector missed three more aiming moments. It failed the validation gate, so the later segment was not used to reconsider it. The current weights remain in place.

## Later segment and review

The retained system reproduced 296 of 311 player IDs and 43 of 56 aiming calls on 167 later windows, with two false alarms and 85.15% aim F1. Each labeled player had at least one original proposal with overlap of at least 0.5 IoU. This does not guarantee a one-to-one match after tracking. Nine of the 13 aiming misses concerned the yellow jersey.

The [measurement file](arena-repeat.json) lists disagreements in seconds from the start of the recording. Verify ambiguous labels before reusing them. The later segment has been reviewed in earlier experiments and is from the same match. For a new assessment, keep a separate match out of both training and selection. New reviewed examples of yellow jerseys in aiming and idle poses would be useful.

## Reproduction

Use the project environment, the original Sharks recording, the cached review frames and both proposal files from [the earlier run](arena-cycles.md). Choose fresh output paths. The classifier command can also extract training images directly if the cache option is omitted. The detector command requires the frame cache. GPU training can vary between runs.

```powershell
python scripts/repeat_players.py --out runs/new-repeat --cache runs/player_review/frames
python scripts/continue_stance.py --out runs/new-repeat/posture
python scripts/compare_stance.py --weights runs/new-repeat/posture/detector/weights/best.pt --out runs/new-repeat/posture/assessment.json
python -m pytest -q test_repeat_players.py test_arena_live.py test_arena_players.py test_detector.py test_local.py
```

The regression suite passed 37 checks. These checks do not establish live accuracy. The previous two-camera end-to-end suite was not rerun for the rejected checkpoint.
