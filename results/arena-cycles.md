# Sharks training and end-to-end QA

The current paired tracker with updated timing remains the default. It led on the 83 validation windows, with 161 of 162 correct player labels and 26 of 27 correct aiming calls. Each candidate scored lower on both measures. Selection used validation data only. Results on the later 167 windows are diagnostic because the same match has been reviewed in previous development.

| Model | Validation jerseys / 162 | Test jerseys / 311 | Other called player / 23 | Correct aim / 56 | False alarms | Aim F1 |
|---|---:|---:|---:|---:|---:|---:|
| Current | 161 | 296 | 0 | 43 | 2 | 85.15% |
| Cycle 1 | 158 | 301 | 1 | 43 | 2 | 85.15% |
| Cycle 2 | 159 | 300 | 1 | 42 | 2 | 84.00% |
| Cycle 3 | 158 | 299 | 1 | 42 | 2 | 84.00% |

The three 30-epoch cycles continued the jersey and aiming heads from their previous weights. All used the same 560 labeled training crops. Each cycle added a view of each crop, first darkening, then mirroring, then partial shadows. The final cycle had 2,240 examples. The YOLO feature extractor, proposals, overhead ball model, thresholds and timing rule stayed fixed. The cached proposals were rescored from original pixels. The comparison reproduced the published baseline.

## Three pytest runs

Each session packaged its own checkpoint, checked the archive, extracted it to a fresh directory and launched the actual two-camera command as a subprocess. Each passed six checks covering duplicate inputs, invalid frame rate, inference, source timing, preview decoding and disabled scoring. The independent regression suite passed all 32 tests.

| Checkpoint | Overhead start | Angle start | Paired detections | Six pockets | Median inference |
|---|---:|---:|---:|---:|---:|
| 1 · rack | 45 s | 2791 s | 12/12 | 12/12 | 500 ms |
| 2 · break | 56 s | 2505 s | 12/12 | 12/12 | 476 ms |
| 3 · later shot | 83 s | 2529 s | 12/12 | 12/12 | 484 ms |

These are two-second offline samples at six pairs per second of source time. Each pair had at least one detected ball and one labeled player. Presence checks cannot establish event accuracy. Different matches were used for the two inputs, so these tests do not measure synchronized live capture, cue contact or scoring. Timings vary with load and were slower than the target frame interval.

## Reproduction

Run from the project root in the existing environment with pytest installed. Supply the same original recordings. If needed, generate the two cached proposal files using the commands in [the stance guide](arena-stance.md). Use fresh output directories.

```powershell
python scripts/train_cycles.py --video videos/sharks-arena.mp4 --out runs/next-three
python scripts/evaluate_cycles.py --run runs/next-three --original runs/original-windows.jsonl --stance runs/new-windows.jsonl
python scripts/qa_cycles.py --run-dir runs/next-three --out runs/next-qa --overhead overhead.mp4 --angle videos/sharks-arena.mp4
python -m pytest -q test_arena_live.py test_arena_players.py test_detector.py test_local.py
```

The [metrics file](arena-cycles.json) contains the checkpoint hashes, training losses, split metrics and run summaries.
