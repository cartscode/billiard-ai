# Sharks two-camera test

Use two fixed camera sources. The overhead image goes on the left for balls and pockets. The angled image goes on the right for player jerseys and possible aiming posture. This trial does not score, record statistics, call cloud services or detect replays. It cannot confirm cue contact, a legal shot or a turn change. Keep the OBS program feed with replays, camera cuts and audience shots out of both inputs.

## Setup on Windows

Extract the package and open PowerShell there. The project environment can skip installation. Use Python 3.12 and a CUDA-capable PyTorch installation for GPU testing. The following standard installation also supports CPU testing.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/arena_live.py --overhead 0 --angle 1
```

1. Connect both HDMI capture devices. For NDI, expose each isolated camera as a separate Windows virtual camera first. The script opens Windows camera devices and local files. It cannot discover network NDI streams itself.
2. Replace 0 and 1 with the actual device indexes. The laptop webcam may occupy index 0. Verify both pictures and their orientation before starting play. Try `--backend msmf` if the default DirectShow backend cannot open a device.
3. Check the overhead image for the full table, all six pockets and ten balls before the break. Check both jersey labels on the angled image with a player aiming and while staff are near the table. The model learned lime and yellow in one match. Different jerseys require fresh validation.
4. Check that both images continue updating. Host arrival times must be within 120 ms by default. This cannot measure camera or HDMI pipeline delay. Verify both feeds with a visible timing cue before using them for event alignment. The monitor drops old frames and stops on a lost input or a prolonged wait for a fresh pair.
5. Press Q or Escape to exit. Recording is off by default. With permission, add `--out runs/arena-test --seconds 60` to write a silent preview and local JSON lines to a fresh folder. The preview uses the requested sample rate and may play faster than real time under load. Use the timestamps in the JSON for timing.

The default player mode uses the paired v3 tracker with updated aiming timing. Add `--original-timing` for the earlier v3 behavior or `--joint models/arena-joint.pt` for the experimental single-pass player detector. Add `--cpu` to force CPU inference. The default target of six pairs per second is a cap.

## Updated aiming timing

The new setting blends 80% of the current aiming estimate with 20% of the most recent three-frame mean, which includes the current frame. It uses only observations of the same track. Calibration compared five chronological validation blocks with a one-sample gap on either side of each block. The setting was fixed before scoring the 167 later samples in this run. These samples have been reviewed during earlier work and are from the same match.

It correctly identified the aiming player in 43 of 56 labeled poses, up from 41. The two false alarms remained. Precision was 95.56%, recall 76.79% and F1 85.15%. Jersey assignments stayed at 296 of 311. See `results/arena-timing.json`. The two-view timing measurements below were collected before this change.

Two random forests trained on the 560 training crops also ran to completion. Neither improved the selected player mode. Their predictions are excluded from this package.

## Results and limits

The new detector was fine-tuned from the stance model for 20 epochs using 560 reviewed person boxes in 273 training images. Its five classes combine jersey and stance plus an other class. The selected checkpoint reached 0.906 mAP50 across 83 validation images. The later 167 frames from the same recording have been used in earlier trials. Results are diagnostic.

| Measure | Original paired v3 | Single pass |
|---|---:|---:|
| Correct jerseys of 311 reviewed player appearances | 296 | 246 |
| Incorrect jerseys | 1 | 6 |
| Missed or uncertain | 14 | 59 |
| Other labeled as player, out of 23 | 0 | 2 |
| Correct aiming calls of 56 | 41 | 36 |
| False aiming calls | 2 | 3 |
| Aiming F1 | 82.83% | 75.79% |
| Median inference time for both views | 485 ms | 297 ms |

On the RTX 4060 laptop, both modes returned at least one ball and one labeled player in all 72 pairs. All six pockets were detected in each pair. Presence alone does not establish correctness. These 12-second clips came from different matches and were processed offline. Neither mode sustained six pairs per second in this run. HDMI, virtual camera capture, synchronization and live accuracy still need an arena test.

## Reproduce with recordings

Supply the overhead and angled recordings separately. For the same input intervals, use the Hadley vs Dennis overhead recording and the Sharks angled video.

```powershell
.\.venv\Scripts\python.exe scripts/arena_live.py --overhead overhead.mp4 --angle sharks-arena.mp4 --starts 45 2786 --seconds 12 --headless --out runs/check
```

For model development in the repository with an activated environment, run the following with fresh output directories. Use the original 191,777-frame Sharks recording.

```powershell
python scripts/train_live.py --video videos/sharks-arena.mp4 --cache runs/new-live-frames --out runs/new-live
python scripts/evaluate_live.py --video videos/sharks-arena.mp4 --weights runs/new-live/detector/weights/best.pt --out runs/new-live/evaluation
```
