# Guided match desk evaluation

The rebuilt operator workflow was tested in a separate match store. All three stance candidates completed 30 epochs on the local GPU. Each started from models/arena-stance.pt using the existing dataset. These are repeat runs on the same camera data, and do not provide an independent estimate of live referee accuracy.

## Aiming detection

| Checkpoint | Validation F1 | Test F1 | Test hits | False positives | Missed aims |
| --- | ---: | ---: | ---: | ---: | ---: |
| current | 86.21% | 86.49% | 48 | 7 | 8 |
| cycle1 | 84.75% | 85.45% | 47 | 7 | 9 |
| cycle2 | 91.23% | 81.82% | 45 | 9 | 11 |
| cycle3 | 94.55% | 80.00% | 44 | 10 | 12 |

Keep the original checkpoint. It had the highest test F1 at confidence 0.25 and IoU 0.5. The original split contains 273 training, 83 validation and 167 test frames. Local checkpoints and training logs are under runs/wizard30. The ball detector was unchanged.

## Detection benchmark

| Requested FPS | Source-limited target | Measured FPS | Median frame interval (ms) | 95th percentile (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 5 | 5 | 5.00 | 200.5 | 228.0 |
| 10 | 10 | 10.01 | 99.3 | 123.2 |
| 15 | 15 | 14.72 | 67.2 | 83.2 |
| 20 | 20 | 15.63 | 64.0 | 83.5 |
| 30 | 30 | 19.22 | 51.6 | 62.5 |
| 60 | 59.94 | 19.21 | 51.5 | 63.5 |

The benchmark used an RTX 4060 Laptop GPU, a 1920 × 1080 recording at 59.94 FPS, dual 960 and 1280 inference, stance processing every other frame, no clip writes and the original model. Each rate used 60 frame intervals after 10 warm-up frames starting at 197 seconds. This measures the capture worker's publish rate. It excludes browser transport and is not a live VDO.Ninja throughput test. Different targets sample different lengths of the recording. Use 10 FPS as the tested default and verify higher settings at the venue.

## Workflow QA

| Cycle | Jerseys | Lift (s) | Pot (s) | Replay frames | Commercial phase | Excel sheets |
| ---: | --- | ---: | ---: | ---: | --- | ---: |
| 1 | lime, yellow | 25.9 | 199.7 | 25 | break | 6 |
| 2 | lime, yellow | 25.9 | 199.7 | 25 | break | 6 |
| 3 | lime, yellow | 25.9 | 199.7 | 25 | break | 6 |

Each isolated replay exercised side-view shirts, registration, photo retrieval, overhead lift, automatic 1-ball pot, shot paths, local replay and screenshot, commercial transition, career records and six-sheet export. Operator-submitted scratch and legal 9 events verified ball in hand, respotting and scoring. These events do not establish automatic foul detection accuracy.

The repository suite passed 66 tests. A separate browser walkthrough covered the 12-step setup, all eight pages, a 100-frame camera diagnostic, pocket calibration, player confirmation, live overlay controls, a timed replay, accepting estimated contact, safety correction and preset reload. The diagnostic classified 100 overhead frames, with a cue ball on 98 frames and six pockets on 98 frames. These counts are coverage. A safety remained in the log and was excluded from misses. The preview had isolated profiles and history.

## Repeat locally

Run scripts/stance_ft/cycle.py with the cycle number, a fresh output directory and 30 epochs. Set STANCE_ROOT to that directory and run python -m scripts.studio_qa with each cycle number. Run scripts/stance_ft/measure.py twice, first with STANCE_SPLIT set to val and then test. Run python -m scripts.desk_benchmark after training has stopped. The original recordings, local dataset and model weights are required.
