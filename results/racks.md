# 9-ball rack and break trial

This experimental detector uses 253 training frames. The last 18 show balls in the triangle in six setups. The original dashboard still uses the full60 detector.

## Quick start on Windows

Extract the ZIP and open PowerShell in that folder. With Python 3.12 installed, run the following commands. Replace frame.jpg and match.mp4 with your own files. Use a new output path on each run.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe predict.py frame.jpg --cpu
.\.venv\Scripts\python.exe scripts/replay_active.py match.mp4 --cpu --start 2700 --frames 3600 --stride 4 --out replay
```

The image command writes prediction.jpg with all visible detections. The replay command samples every fourth frame and writes frames.jsonl, events.json and state.json. Use --start 0 and a shorter --frames value for a short clip. Remove --cpu to use a CUDA-enabled PyTorch installation. CPU inference can be slow. Keep the detector and yellow.pt together.

## Evaluation

The checkpoint was selected from two endpoints on validation, with stripe correction enabled at 960 and 1280 pixels. Scores use confidence 0.45 and IoU 0.50 for ten ball classes including the cue ball.

| Split | Scope | Matched / labeled | Predicted | Precision | Recall | F1 | 1 ↔ 9 swaps |
|---|---|---:|---:|---:|---:|---:|---:|
| val | All ball labels | 344 / 346 | 349 | 98.57% | 99.42% | 98.99% | 0 |
| val | In play | 337 / 337 | 337 | 100.00% | 100.00% | 100.00% | 0 |
| test | All ball labels | 812 / 821 | 851 | 95.42% | 98.90% | 97.13% | 0 |
| test | In play | 777 / 781 | 777 | 100.00% | 99.49% | 99.74% | 0 |

The in-play rule excludes centers inside an ellipse inscribed in each pocket box. Prediction filtering uses predicted pockets only. The same rule is independently applied to labels. The original labels vary for balls visible inside pockets. The rule is a geometric estimate, so review balls at the jaws.

All splits come from the same match. The 47 validation frames and 110 test frames are later than all training frames. Earlier models were evaluated on the same test set and error analysis informed the rack experiment. A new arena match is needed to estimate generalization.

The replay check sampled 900 frames over about 60 seconds from the training interval. It reported 2 completed shots, 0 pot events and 0 lost-ball alerts. Player names are placeholders. Confirm scoring, scratches and player turns manually. This is a pipeline check, with no independent scoring labels.
