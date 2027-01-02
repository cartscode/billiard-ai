# 9-ball AI on Windows

**Combined version** · The [camera check of the shot logger](docs/shotlog/detection-first.md) together with the [retrained models](docs/step6/README.md).
The retrained models are the default. The older ones can still be chosen.

**Shot logger:** a small program of its own that recognises the player by shirt and keeps an editable shot log. See [docs/shotlog/README.md](docs/shotlog/README.md).

## Sharks Arena player review v3

The [v3 setup and evaluation guide](results/arena-paired.md) covers the separate replay tool for lime and yellow jerseys in the angled arena recording. It flags possible aiming poses for manual review and leaves scores and the dashboard detector unchanged. Keep the YOLO26n base identified in [the crop metrics](results/arena-crops.json) at the project root.

## Rack and break trial

[Read the trial results and limitations](results/racks.md). The new detector is opt-in. For a single image or a replay, activate the project environment first and use the commands below. Add `--cpu` for a CPU-only check. In the standalone ZIP the rack checkpoint is already selected.

```powershell
python predict.py frame.jpg --weights models/9ball-racks.pt
python scripts/replay_active.py match.mp4 --weights models/9ball-racks.pt --out runs/replay --start 2700 --frames 3600 --stride 4
```

The replay filters balls centered inside predicted pocket ellipses. It writes detections and provisional shot events. The tracker now reserves non-yellow ball identities during crossings. Check the pot log against the video before using it for scoring.

[Training notes](results/video-training.md) cover the two additional fine-tuning stages.

## Dashboard model

This branch is based on Carter’s commit `978def8`. The dashboard and webcam use epoch 28 of the completed 60-epoch run in `models/9ball-full60.pt` and the stripe classifier in `models/yellow.pt`. The earlier detector remains in `models/9ball-reviewed.pt` and Carter’s original in `models/9ball.pt`. See [results and limitations](results/README.md) for the comparison. The operator desk uses the newer `models/9ball-hall.pt` with `models/yellow-hall.pt`, see [step 6](docs/step6/README.md).

## Start here

Open [the label viewer](dataset/review.html) in a browser. It works offline without Python packages. Use the drop-down to see all 351 images or one split. The yellow-ball review list is specific to this export. It contains 47 possible striped balls labeled as solid and one possible pair of reversed labels. The viewer displays annotations, so changing thresholds will have no effect on these boxes.

The original export lives one directory above this project. The separate, ignored `dataset` folder holds 194 training, 47 validation and 110 test images. For the exact audited copy of validation frame 163856, the preparation script kept lines 2–16, removing 16 redundant annotations. All other labels were preserved. Review class 0 (1-ball) and class 8 (9-ball) before training. Keep the test split out of training and model selection.

## Setup

Run the following commands in PowerShell from the repository folder. The setup script uses uv, Python 3.12 and the CUDA 12.8 build of PyTorch. It checks the GPU and does not run training. If an installation is already active, wait for it to finish before retrying.

```powershell
.\setup.cmd
.\.venv\Scripts\python.exe local.py check
```

For a fresh checkout with the export elsewhere, run `python local.py prepare --source "C:\path\to\export"` before setup. Preparation refuses to overwrite an existing dataset. After editing labels in the local copy, refresh the viewer with `python scripts\review.py`. If the project moves, update the absolute dataset path in `dataset\data.yaml`.

## Reproduce the reviewed run

The training copy in `dataset/reviewed` is separate from both the label viewer and the original export. It contains 49 corrected class IDs across 48 images. The two yellow balls had reversed labels in frame 134211. The other 47 changes were striped 9-balls labeled as solid 1-balls. The obscured ball in frame 064680 was left unchanged. The file `dataset/reviewed/changes.csv` records each edit. Only the 194 training images contribute gradient updates.

For a fresh checkout of the same export, run `python scripts/prepare_reviewed.py` once after setup. The script will stop if a reviewed copy is already present.

First measure the original detector on validation images. Reuse the same reviewed validation labels, image size and threshold when comparing checkpoints. The two per-class lines use counts from the confusion matrix at confidence 0.35. A run at this threshold does not produce a full precision-recall curve.

```powershell
.\.venv\Scripts\python.exe local.py validate --reviewed --batch 4 --name baseline_val
.\.venv\Scripts\python.exe local.py train --reviewed --batch 4 --epochs 60 --name rafael_960
```

Fine-tuning starts with Carter’s YOLO26s weights, freezes the first ten layers and uses AdamW at a starting learning rate of 0.0003. The script keeps hue fixed, reduces saturation and brightness changes, and disables mosaic to preserve small ball details. Training uses a batch of four at 960 pixels and stops after 15 epochs without a validation mAP50–95 improvement, up to 60 epochs. The original weights stay unchanged.

After selecting the checkpoint on validation, compare both models on the same reviewed validation and test frames. The evaluation uses the standard low confidence cutoff for mAP and separate single-frame predictions for counts at 0.35. The report script reads the first run named `rafael_960` and the `comparison` output directory. Use a fresh run directory for a separate experiment.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_reviewed.py runs\rafael_960\weights\best.pt
.\.venv\Scripts\python.exe scripts\training_report.py
```

Open [the model comparison](runs/comparison/index.html) to review performance on each class and links to the individual errors.

### Run the full 60 epochs

Use a new output folder to keep the early-stopped run intact. Setting patience to zero disables early stopping. The optional RAM cache speeds up image loading and can introduce small differences between runs.

```powershell
.\.venv\Scripts\python.exe local.py train --reviewed --batch 4 --epochs 60 --patience 0 --cache-ram --name rafael_full60
foreach ($checkpoint in 'best', 'last') {
    .\.venv\Scripts\python.exe scripts/evaluate_reviewed.py "runs/rafael_full60/weights/$checkpoint.pt" --refined --split val --out "runs/rafael_full60/$checkpoint"
}
```

Compare both checkpoints with the current dashboard on validation first. Check yellow-ball swaps, ball F1 and per-class counts. Use `--split test` on the selected checkpoint for a final measurement. Evaluation leaves the dashboard weights unchanged.

## Train and evaluate the yellow-ball classifier

Run these commands from the repository root. The first trains a new classifier in `runs`. The second evaluates the shipped pair of weights and writes separate JSON metrics and error lists for validation and test in `runs/comparison/refined_*`.

```powershell
.\.venv\Scripts\python.exe scripts/train_yellow.py
.\.venv\Scripts\python.exe scripts/evaluate_reviewed.py --refined
.\.venv\Scripts\python.exe -m unittest -v test_local test_detector
```

To evaluate another YOLO checkpoint with the bundled classifier, pass its path with `--refined` and a separate `--out` folder. To try a new stripe classifier, use a separate checkout and place the classifier at `models/yellow.pt`. In the dashboard, set `$env:BILLIARD_WEIGHTS = "models/9ball-reviewed.pt"` for the earlier model with stripe correction. Other paths, including `models/9ball.pt`, select single-scale inference without stripe correction. Run `Remove-Item Env:BILLIARD_WEIGHTS` to restore the default in that PowerShell session.

## Video dashboard

Put a match video in `videos` and launch `dashboard.cmd`. Open [the dashboard](http://127.0.0.1:5000), select the video and press Start. Use Ctrl+C in the server window to stop. Each new video resets the current session files. To try a different detector, set `$env:BILLIARD_WEIGHTS` to the path of its trusted local checkpoint before launching.

The local launcher disables Gemini, including when an API key is present. No key is needed. The optional upstream integration sends before/after shot images and telemetry to Google for shot analysis. It does not retrain YOLO or relabel detections. No credentials belong in this repository.

## Carter’s original checkpoint

The checkpoint records Ultralytics 8.4.253, YOLO26s, 960 px, batch 8, a 100-epoch limit and patience 20. Stored aggregate metrics are precision 95.96%, recall 95.10%, mAP50 96.16% and mAP50–95 77.60%. These are historical results measured on Carter’s data. We have no confirmed confidence threshold for his Messenger plots. They show 9 of 34 objects labeled as 1-balls predicted as 9-balls, and 1 of 43 in the reverse direction. Check contradictory labels first.

The tracker samples about 10 frames per second. This branch matches yellow balls to nearby existing tracks before collapsing repeated labels. This can preserve two previously identified stationary balls during a temporary label mix-up. It cannot reconstruct an unobserved ball or establish the identity of two newly appearing balls with the same predicted label. Check real match video before relying on scoring.

Run `python -m unittest -v test_local` for the standard-library regression tests.

## Sharks match desk

Start it with `python run_desk.py`, or `python run_desk.py --simulation` to practise with made-up sources. It opens on `http://127.0.0.1:5020/`, on this computer only, and keeps simulated records apart from real ones. See [the Milestone 1 handoff](docs/m1/README.md).

Run `python -m flask --app App run --port 5015` from the project directory. Open [the desk](http://127.0.0.1:5015/) in one operator tab. Additional displays should use the broadcast links. The original dashboard is at /legacy. A running process must load the new backend before it can show the wizard. Keep different server instances on separate data stores.

### Match setup

1. Choose the venue, table, recording, camera, manual scoring or VDO.Ninja viewer link. For VDO.Ninja, connect and keep the tab open.
2. Test the connection and camera angles. The 100-frame diagnostic reports view and detection coverage.
3. Use six stable overhead pocket positions or leave automatic calibration enabled. Check again after changing the zoom or table framing.
4. Choose a ball model, target FPS, device, inference size, motion and pocket thresholds, camera switching, shirt and aiming thresholds and local clips. The device and source determine the achieved frame rate.
5. Show both players from the side and detect jerseys. If the angle is unclear, turn off automatic assignment and select players manually.
6. Check names, player IDs, shirts, portraits and sides. Save new profiles if desired.
7. Confirm and lock the lineup. Returning to profile editing requires another confirmation.
8. Review Sharks race-to-13 rules and select the opening shot. Choose In progress for mid-rack footage.
9. Configure labels, clean output, broadcast accent and rotation. Open /desk/broadcast?mode=auto for live play and automatic breaks or /desk/broadcast?mode=rotate for a continuous commercial.
10. Check the lineup, camera status, calibration, opening and model settings.
11. Arm the match before the lift. Use Start now if a lift was missed. With triangle start disabled, start scoring immediately.
12. Score on Live match. Everything is on one screen: the score, the table picture, the camera call or the scoring pad, and the last shots. Match details has the full shot log, statistics and rack history. Use Arrange layout there to move panels, then Done arranging. The layout saves locally.

### If something goes wrong

- **Camera lost:** the desk keeps trying to reach it and continues by itself when the same table is visible again. Score by hand meanwhile, and add any shot it missed. If the view changed, run the setup check and continue the match.
- **Damaged match file:** open Reports and choose Restore from the copy. The desk keeps one copy per match per day in `backups`, beside the records. Use `python run_desk.py --backup E:\sharks` to keep the copies on another drive. Copies are never deleted. Sign-in data is not copied.

### Review and records

Every camera shot waits in the Camera call panel and changes nothing public until you decide it, oldest first. Press Enter to confirm, 1 to 9 to change the potted balls, E to correct other details, X to reject and R to replay. When the camera can only guess a foul, answer F (foul) or N (no foul). Calls are never accepted by waiting. Corrections, rejections and edits stay in the correction log. To fix an earlier shot, open it in the shot log and choose Edit; later scores are worked out again. A warning appears if a ball that was called potted is still visible on the table. Manual shots without enough information are flagged for review. Open the row and choose Accept call or Mark safety for a non-break miss. Both misses and safeties stay in history. A safety never increases the miss count. An interrupted shot stays in the panel until you correct or reject it. Add shot records a missed detection. Check the score and remaining balls after corrections.

Camera shots can include a local screenshot, timed JPEG replay (up to 180 frames), motion paths, estimated contact, shot duration and mean detected-ball confidence. This confidence measures object detections, not the probability that the referee decision is correct. Manually entered shots have no camera replay. The referee inventory suppresses pocketed balls until an undo, respot or next rack.

Reports opens saved matches and six-sheet Excel exports. The Players page manages profiles and career records. Settings saves venue and table presets in this browser and supports JSON import and export. Exports omit viewer links, credentials, matches and portraits. The source link stays local. Clip recording is off by default. If you switch it on in detection settings, delete old clips by hand.

Training uses the local GPU. ChatGPT and Claude may assist with settings through the prompt handoff or separately configured API access. Experimental model runs stay under runs. See the [wizard evaluation](results/wizard-evaluation.md) and [earlier configuration audit](results/desk-configuration.md).
