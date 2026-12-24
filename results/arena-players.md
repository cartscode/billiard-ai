# Sharks Arena player trial

The model identifies two jerseys in one fixed-camera match. Lime and Yellow refer to the clothes in the recording. Other includes people helping at the table and some background detections. Unknown means the system withheld a jersey assignment. An aiming prediction suggests posture only. It cannot establish contact with the cue ball, a legal shot, the shooter of record or a point. Scorekeeping and the dashboard ball model are unchanged.

## Replay on Windows

Use Python 3.12. In the standalone package, extract the archive and open PowerShell from the extracted directory. For the repository, use the existing project environment and skip the first two commands.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/replay_players.py videos/sharks-arena.mp4 --start 2490 --seconds 60 --out runs/player-clip
```

Supply your own path to the original video. The package includes no recording. Add `--cpu` for CPU inference and `--single` for the conservative baseline. Use a fresh output directory for each run. The default stride of 10 samples six frames per second on this 60 fps source. The preview has no audio. The JSON lines file lists each sampled frame, pixel boxes, color probabilities, aiming estimates and any suggestion. Track numbers associate nearby detections only and may change after occlusion.

## What was measured

The 53 minute 16 second arena file contains 191,777 frames at 1920 × 1080. Both the arena file and the 262,313-frame earlier match decoded through their last frame. The new footage is angled and the camera sees chairs, spectators and color-changing displays. The prior ball detector was trained on overhead footage. Its accuracy on this camera is unverified.

We sampled a frame every six seconds from 00:02. The annotations come from visual review of detections from the frozen YOLO26n person model. Ambiguous proposals were omitted. These are proxy labels from this one recording. They do not provide an independent census of people or confirmation of shot events. Additional unseen matches and camera angles are needed to measure generalization.

| Crop split | Interval | Reviewed crops |
|---|---|---:|
| Training | Before 27:26 | 560 |
| Validation | 27:26 to before 35:44 | 177 |
| Test | From 35:44 | 334 |

The two classifiers use YOLO features, jersey colors, body proportions or table-relative position. Model settings were selected on validation. Earlier trial results on the same test interval informed later development. The arena model correctly classified 313 of 334 test crops across lime, yellow and other before the confidence filter. The independent stance classifier identified 46 of 56 labeled aiming crops with 23 false positives at the default highest-class decision.

## Aiming suggestions on the original frames

| Method | Correct player | Missed aims | False alarms | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Single frame | 29 | 27 | 1 | 96.7% | 51.8% |
| Six-frame tracking | 34 | 22 | 4 | 89.5% | 60.7% |

Both methods ran on the same 167 sampled test frames with at least one retained label, including 56 labeled aiming poses. Neither assigned the wrong jersey on those 56 frames. A false alarm is a suggestion on a frame without a labeled aim. Misses include uncertain predictions. Tracking uses only the current and preceding frames, merges nested same-kit boxes and allows one assignment per jersey. The validation thresholds were 0.60 for jersey and 0.65 for posture. For the 41:30–42:30 preview, duplicate jersey labels fell from 57 of 360 frames to zero by construction. This alone does not establish identity accuracy.

## Reproduce locally

Keep the bundled `yolo26n.pt` at the project root. The classifier verifies its hash. Each command below is run after environment activation. Use the same original recording and fresh output paths.

```powershell
python scripts/train_arena.py --video videos/sharks-arena.mp4 --out runs/new-players
python scripts/evaluate_players.py videos/sharks-arena.mp4 --weights runs/new-players/arena-players.pt --out runs/new-single
python scripts/sample_players.py videos/sharks-arena.mp4 runs/new-windows.jsonl --weights runs/new-players/arena-players.pt
python scripts/calibrate_players.py runs/new-windows.jsonl runs/new-policy.json
python scripts/replay_players.py videos/sharks-arena.mp4 --weights runs/new-players/arena-players.pt --policy runs/new-policy.json --start 2490 --seconds 60 --out runs/new-preview
```

For deployment, collect timestamped cue contact, turn changes, pots, scratches and fouls. Reserve an entire new match with different shirts for independent evaluation. Keep operator confirmation for uncertain events.
