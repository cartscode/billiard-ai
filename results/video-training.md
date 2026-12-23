# Video fine-tuning

Use the same 1920 × 1080, 59.94 fps match and the reviewed dataset described in the repository README. The original recording, extracted frames, temporary annotations and local training checkpoints stay out of Git. Run from the repository root in the project environment. These preparation steps stop if the output directories already exist.

## Training images

The base split has 194 frames. The first step restores 75 stationary visible balls in 49 training frames by comparing patches with neighboring reviewed frames. The next step proposes additional layouts from the training interval. Compare the table and crop sheets under `runs/video_review` before accepting any IDs. The original review accepted 41 of 51 proposals. Candidate order can vary with the inference environment, so use IDs from your own reviewed sheets.

```powershell
python scripts/prepare_pockets.py
python scripts/video_candidates.py match.mp4 --limit 135000
python scripts/review_video.py
python scripts/review_video.py --accept "0,1,2,3,6,7,8,9,10,11,12,14,15,16,17,18,19,20,21,22,23,24,25,26,29,30,31,32,33,38,39,40,41,43,44,45,46,47,48,49,50"
python scripts/prepare_racks.py match.mp4
```

Review `dataset/racks/review.jpg` against the video. The last step transfers the identity layout from six nearby stationary racks to 18 frames during setup. It estimates the offset of the rack by template matching and searches for the cue ball separately. The crop and search coordinates are specific to this fixed camera. No frame beyond training frame 142835 contributes to the 253 training images.

## Checkpoints

```powershell
python scripts/continue_training.py --name expanded_1280 --data dataset/expanded/data.yaml
python scripts/evaluate_continuation.py runs/expanded_1280
python scripts/continue_training.py --name rack_video --data dataset/racks/data.yaml --weights runs/expanded_1280/weights/best.pt
python scripts/evaluate_continuation.py runs/rack_video
python scripts/evaluate_reviewed.py models/9ball-racks.pt --refined --active --out runs/active_check
```

Each stage runs ten epochs at 1280 pixels. The first starts from the full60 validation winner. The second starts from the first stage's best weights. Evaluation compares best and last using the reviewed validation images and tests the selected endpoint. The exported detector retains the selected tensors with local path metadata removed. The stripe classifier stays unchanged. The active-ball comparison is a separate metric and does not change the original labels.

The optional `scripts/in_play.py` experiment creates a separate copy of the 235-frame training set excluding centers inside pocket ellipses. That experiment lost recall on the original validation labels. Its checkpoint is excluded from this release.

## Comparison with the dashboard

The final epoch was selected over the epoch 4 checkpoint on validation ball F1. The two interruptions after epochs 6 and 9 reset the elapsed time column in `racks.csv`. Each of the ten epochs appears once.

| Test metric | Dashboard | Rack trial |
|---|---:|---:|
| Full-label ball F1 | 97.33% | 97.13% |
| Full-label ball recall | 784/821 | 812/821 |
| Ball labels matched within 50 pixels of a pocket center | 17/44 | 37/44 |
| In-play matches | 769/781 | 777/781 |
| In-play false positives | 0 | 0 |

The dashboard keeps its original detector because it scored higher on full-label validation F1. The rack trial missed the 6-ball in frames 194579, 196735 and 224763 and the 1-ball in frame 224763 under the in-play rule. Verify the trial on a new camera and a separate match before using it to score games.
