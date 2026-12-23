# 9-ball detection results

The dashboard uses epoch 28 from the completed 60-epoch run. It made zero 1↔9 swaps on this split. It missed five 1-balls and produced one extra detection of each yellow identity. All images come from one Hadley vs Dennis match. Performance on other tables, cameras and lighting remains unknown.

## Test set

110 frames with 821 labeled balls including the cue ball, plus 657 pockets. Ball scores exclude pockets. Each detection is matched against the reviewed labels at IoU 0.50. Swaps count matched boxes with the wrong yellow identity. Misses and false positives also affect F1.

| Pipeline | Precision | Recall | F1 | 1-ball correct | 9-ball correct | Swaps |
|---|---:|---:|---:|---:|---:|---:|
| Original, 960 | 92.22% | 89.52% | 90.85% | 35/42 | 69/106 | 37 |
| Fine-tuned, 960 | 95.45% | 94.64% | 95.05% | 30/42 | 102/106 | 9 |
| Earlier run, epoch 14 with stripe classifier | 98.14% | 96.59% | 97.36% | 35/42 | 106/106 | 0 |
| Full run, epoch 28 with stripe classifier | 99.24% | 95.49% | 97.33% | 37/42 | 106/106 | 0 |

The first two rows use a 0.35 confidence cutoff. Both stripe pipelines use 960 and 1280 pixels at 0.45 confidence. The full run produced 784 correct ball detections out of 790 predictions. It reduced incorrect ball predictions from 15 to 6 while finding nine fewer correct balls overall. With pockets included, it detected 1,439 of 1,478 labels correctly, with 1,445 predictions and 98.46% F1.

## Training and validation

Both YOLO26s runs started from Carter’s weights with 194 training images. The first stopped after 29 epochs, with the best checkpoint at epoch 14. The second ran all 60 epochs in 12.4 minutes with early stopping disabled. Detector validation mAP50–95 peaked at 79.43% at epoch 28 and finished at 77.68%. See [all 60 epochs](full60.csv).

On the 47 validation frames, all three candidates made zero yellow swaps. Epoch 28 had higher ball F1 (99.56%, 343 correct of 343 predictions) than epoch 60 (99.13%, 342 of 344) and the earlier model (99.42%, 343 of 344). All three used the same 346 labeled balls. The default was selected on validation before testing. The earlier model remains available for its higher test recall.

The separate classifier used 72 solid and 188 striped training crops, with class balancing and random rotation, scale, translation and brightness changes. It correctly classified all 76 validation crops when given the labeled locations.

For the overhead 16:9 camera, the crop is 40 pixels square at 1920 pixels wide. The classifier only revisits yellow candidates. The pipeline chooses the highest-scoring box for each identity after relabeling, suppresses coincident detections and keeps at most six pockets. The displayed confidence is the YOLO score before stripe correction. Two detector passes require more computation than one.

## Limits and follow-up

The dataset review corrected inconsistent yellow labels across splits. The test split was already evaluated for the earlier detectors. It is useful for comparison but cannot establish accuracy on an independent match. No test images contributed gradients. A sampled-frame clip exercised video decoding, inference, overlays and event file writing only. To assess tracking and scoring, use continuous footage from another match, annotate actual shots and pockets, and compare those events against the tracker.

Each JSON file contains per-class scores, the confusion matrix and weight hashes. Rows are predictions and columns are labels. The raw fine-tuned checkpoint and the bundled copy differ in stored path metadata. The full60 validation and test files identify the dashboard weights. The refined files describe the earlier model. The two-scale pipeline is evaluated at a fixed operating point only.
