# 9-ball detection results

The refined pipeline eliminated observed 1↔9 swaps on this split. It still missed seven 1-balls and produced one extra 9-ball detection. All images come from one Hadley vs Dennis match. Performance on other tables, cameras and lighting remains unknown.

## Test set

110 frames with 821 labeled balls including the cue ball, plus 657 pockets. Ball scores exclude pockets. Each detection is matched against the reviewed labels at IoU 0.50. Swaps count matched boxes with the wrong yellow identity. Misses and false positives also affect F1.

| Pipeline | Precision | Recall | F1 | 1-ball correct | 9-ball correct | Swaps |
|---|---:|---:|---:|---:|---:|---:|
| Original, 960 | 92.22% | 89.52% | 90.85% | 35/42 | 69/106 | 37 |
| Fine-tuned, 960 | 95.45% | 94.64% | 95.05% | 30/42 | 102/106 | 9 |
| Fine-tuned, 960 + 1280 with stripe classifier | 98.14% | 96.59% | 97.36% | 35/42 | 106/106 | 0 |

The first two rows use a 0.35 confidence cutoff. The last uses 0.45, selected on validation. These are operating points for complete pipelines. Several changes contribute to the improvement. The final detector returned 808 ball predictions, of which 793 were correct. With pockets included, 1,448 of 1,478 labels were correctly detected, with 1,465 predictions and 98.40% F1.

## Training and validation

The YOLO26s run used 194 training images and stopped after 29 epochs, with the best checkpoint at epoch 14. The separate classifier used 72 solid and 188 striped training crops, with class balancing and random rotation, scale, translation and brightness changes. It correctly classified all 76 validation crops when given the labeled locations. The complete detector found 343 of 346 validation balls correctly in 47 frames, with 344 predictions, 99.42% F1 and zero swaps.

For the overhead 16:9 camera, the crop is 40 pixels square at 1920 pixels wide. The classifier only revisits yellow candidates. The pipeline chooses the highest-scoring box for each identity after relabeling, suppresses coincident detections and keeps at most six pockets. The displayed confidence is the YOLO score before stripe correction. Two detector passes require more computation than one.

## Limits and follow-up

The dataset review corrected inconsistent yellow labels across splits. The test split was already evaluated for the earlier detectors. It is useful for comparison but cannot establish accuracy on an independent match. No test images contributed gradients. A sampled-frame clip exercised video decoding, inference, overlays and event file writing only. To assess tracking and scoring, use continuous footage from another match, annotate actual shots and pockets, and compare those events against the tracker.

Each JSON file contains per-class scores, the confusion matrix and weight hashes. Rows of the matrix are predictions, columns are labels. The raw fine-tuned checkpoint and the bundled copy differ in stored path metadata. The refined JSON files identify the shipped weights. The refined pipeline is evaluated at a fixed operating point only.
