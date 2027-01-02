# Detection-first shot logger

**Combined with [step 6](../step6/README.md).** The checklist and the changes below apply. The measurements and the training trial further down
were made with the earlier models (`9ball-light.pt`, `yellow-light.pt`, `arena-stance.pt`). Together with the models now in use:

| Measure, test pictures | Earlier models | Models in use |
|---|---:|---:|
| Balls in play right / wrong / missed / extra, of 781 | 780 / 0 / 1 / 0 | 779 / 0 / 2 / 3 |
| Pictures with every ball right, of 110 | 109 | 105 |
| Pockets matched, of 657 | 655 | 655 |
| Players from the side kept, of 311 | 298 | 301 |
| Staff still taken for a player, of 23 (without the new rule: 20) | 2 | 2 |

In normal light the earlier ball model is slightly better here. In other light the new one is clearly better, see step 6. The "extra" balls are
real balls in the mouth of a pocket, so **Seen outside log** may name one that was just potted. Staff boxes are matched with the same pictures
and the same rule as below; the players kept do not change with the rule.

Full test round of the combined version: 937 tests passed, 0 failed, 6 skipped (they need two match videos that are not on this computer);
205 browser points, 31 audit checks, and 20 forced shutdowns without a lost shot. 1,500 simulated shots and 2,700 drawn strokes give exactly
the same results as before the two were combined: 1,772 of 1,847 shooters in view named right, 15 of 1,950 named wrong. The staff rule and
the camera count are not part of those drawn strokes. No real match was measured.

Branch `shot-logger-detection-first` starts at `49bbc32` on `shot-logger-recognition`.
**Partially validated.** The next decision is whether the system records a complete rack correctly. Keep the official score independently during trials.

[Operator setup](README.md) · [Aggregate evaluation and model checksums](detection-results.json) · [Player training and correction review](training.md)

## Arena checklist

1. Install the [project environment](../../README.md). Run `python run_shotlog.py --practice` for the drawn practice table or `python run_shotlog.py --videos "D:\Arena\Recordings" --data "D:\Arena\Logs"` for recordings. Open http://127.0.0.1:5030 on the operator PC. Keep logs outside synced folders.
2. Pick the two players, camera layout, source and opening mode. Use operator confirmation for wins. If a rack is underway, enter the remaining balls. For a fresh match, keep the lag separate and confirm who breaks.
3. Show the picture. Teach each jersey at several positions. Mark the referee and staff as **Not a player**. Mark LED walls and posters for that view. Repeat after moving the camera. Check partial sleeves and people crossing in front of the screen. Verify that a black-shirt player remains eligible.
4. Before the break compare **Camera** with the video. Look for ten balls including the cue ball and six pockets when fully visible. The numbered row shows the log. A triangle or hand can lower the visible count. Check 1 and 9 separately under glare.
5. Start logging at the current frame. Check the next stroke, pause and continue without reopening the stream. The break is shot 01. Review predictions separately from camera-confirmed names. Use **Correct** and **Correction log**. Only verified, approved samples belong in training. Undo a bad correction. Statistics and Recognition details are optional under **Sections**.
6. Compare each stroke with an independent timestamped record of shooter, balls, pockets, balls remaining, scratch, foul, turn and winner. Confirm the next rack starts at 01 and the previous rack remains searchable. Save the uncorrected and corrected exports. Preserve each camera's original recording privately.
7. Repeat on separate racks and unseen matches. Record source FPS, resolution, angle, lighting, misses and false positives. Include opposite-side views, side cuts, staff handling balls, similar shirts and LED replays. Keep all angles of one match in one split.

## System audit and changes

| Component | Findings | Change |
|---|---|---|
| Table and balls | `arena_capture.py` and `scripts/detector.py` use an 11-class YOLO detector, confidence 0.45 and 960/1280 dual inference on Best. A CNN classifies 40×40 yellow crops. | Filter marked areas before deduplication in the paired detector. A high-confidence screen copy could previously suppress the actual ball before masking. |
| Inventory | `scripts/shot_tracker.py` clusters pocket centers, tracks motion and checks entries. The numbered row follows the ledger even when a ball is invisible. | `shotlog/inventory.py` checks at least three observations spanning 0.4 seconds in a 0.8-second window, six pockets and no active shot. It resets on gaps, cuts, movement or ledger changes. Doubt about 1/9 suppresses conflicting identity alerts. It never writes a pot or score. |
| People | `shotlog/shooter.py` combines a stance network, general person boxes, track history, shirt votes and stroke geometry. The general network could reintroduce a box rejected as staff. | Exclude a fallback box matching a staff box at IoU ≥0.60 when staff confidence ≥0.65. Keep adjacent players and uncertain staff candidates eligible for further checks. |
| Logs | `shotlog/book.py`, `learning.py`, `lag.py`, `rack.py` and `live.py` already separate suggestions, operator corrections, learned profiles, lag and rack transitions. | Record the camera layout, ball model, size and threshold in shot provenance. Preserve prior records and in-place logging. |
| Operator | `shotlog/static/app.js` and `server.py` use a local web UI and API. | Simplify the default layout, guard Setup during Stop and show camera counts and review prompts separately from scoring. |

The camera count includes detected identities. Balls visible inside pocket mouths can still appear. The offline active-ball metric filters pocket interiors. Camera-specific manual homography and automatic replay detection remain unverified. A predicted shooter cannot establish a foul or legal win.

## Evaluation and release decision

These repeat evaluations use intervals of individual recordings. They cannot establish performance on new venues. The ranges are descriptive 95% Wilson intervals. Nearby frames are correlated.

| Measure | Result | 95% interval |
|---|---:|---:|
| In-play recall with identity on 110 test frames | 780/781 (99.87%) | 99.28–99.98% |
| In-play precision with identity | 780/780 | 99.51–100% |
| Exact count and all in-play identities correct | 109/110 | 95.03–99.84% |
| Pocket boxes matched | 655/657 | 98.90–99.92% |
| Six matched pockets per picture | 105/110 | 89.80–98.04% |
| Side-view test player boxes retained | 298/311 | 92.98–97.54% |

Ball and pocket comparisons use one-to-one IoU ≥0.5 and the existing `scripts/in_play.py` rule. The single missed active ball was at sorted test index 21. Pocket misses were at 51 and 82. Some frames have fewer than six annotated pockets. No extra active balls or misnamed matches were counted.

**People.** On the Sharks validation interval (83 frames), matched non-player boxes entering the next stage fell from 8/15 to 2/15. Player matches stayed at 158/162. On the test interval (167 frames), non-player matches fell from 20/23 to 2/23 with the same 298 player matches. Unmatched proposals stayed at 5 and 20 respectively. The before calculation restores only the newly excluded boxes in the same network output. The labels group staff and other people together. These measurements do not establish shooter accuracy or coverage.

**Training trial.** Three cumulative CUDA cycles fine-tuned `yellow-light.pt` on 260 labeled yellow crops from 194 training frames. Validation used 76 crops from 47 different frames. The loader checks exact decoded duplicates, pairing, ranges and repeated boxes across train and validation. It cannot detect near duplicates or guarantee match independence. The existing split comes from Hadley vs Dennis. Reserve new matches for independent tests.

| Model | Normal crop errors | Blurred crop errors | Noisy crop errors | Complete blurred frames correct |
|---|---:|---:|---:|---:|
| Existing | 0 | 7 | 10 | 45/47 |
| Cycle 1, relighting | 0 | 7 | 2 | 42/47 |
| Cycle 2, plus blur | 1 | 1 | 25 | Not run |
| Cycle 3, plus JPEG | 0 | 1 | 15 | 46/47 |

Cycle 1 led the crop ranking but introduced three wrong names in the full detector under blur. Cycle 2 regressed on clean crops. Cycle 3 improved blurred frames, regressed on noisy crops and tied the original on the 110 test frames. All three evaluated full pipelines had one wrong name and one miss under simulated cool light. Crop perturbations differ from perturbing the entire image.

**Keep the existing weights.** Trial checkpoints stay local. Use the commands below to generate them. No ball YOLO or player network was retrained. Supervised player training requires reviewed labels from distinct matches, especially overhead and opposite views. Follow the [training procedure](training.md) to import approved corrections, review, split by match, train, evaluate and roll back.

## Reproduce locally

Run in the project environment with a fresh output directory. Adjust the two paths. Keep footage, frames and private corrections outside Git.

```powershell
$data = "D:\Arena\dataset\reviewed"
$video = "D:\Arena\videos\sharks-arena.mp4"
python -m scripts.stripe_trial $data runs/stripe-trial
python scripts/score_light.py "$data\valid" models/9ball-light.pt --out runs/base.json
python scripts/score_light.py "$data\valid" models/9ball-light.pt --stripe runs/stripe-trial/cycle-3.pt --out runs/trial.json
python -m qa.shotlog_balls "$data\test" --weights models/9ball-light.pt
python -m qa.shotlog_balls "$data\test" --weights models/9ball-light.pt --stripe runs/stripe-trial/cycle-3.pt
python -m qa.shotlog_people $video --weights models/arena-stance.pt
python -m qa.shotlog_people $video --weights models/arena-stance.pt --split test
python predict.py frame.jpg --weights models/9ball-light.pt --stripe runs/stripe-trial/cycle-3.pt --out trial.jpg
python -m playertrain score --log export.json --truth truth.csv
```

The people benchmark expects the labeled 1920×1080, 60 fps, 191777-frame recording and `scripts/arena_labels.csv`. For another source, create a truth sheet as described in the training guide. Omit `--stripe` to restore the paired default, and `--weights` to measure the models in use. For application rollback, launch the original recognition branch in a separate checkout with a backup of operator data.

## Software QA and remaining gates

Install pytest in the development environment. Browser scenarios require Node, Playwright and Edge. Set PYTHON to the environment's interpreter and PLAYWRIGHT to the installed module path if outside the project.

```powershell
python -m pytest -q test_detector.py test_yellow_doubt.py test_capture_loop.py test_playertrain.py test_stripe_trial.py (Get-ChildItem test_shotlog*.py -Name)
node qa/shotlog_screens.mjs
node qa/shotlog_continue.mjs
node qa/shotlog_overhead.mjs
```

Local development runs passed 375 regression tests and 5 additional training checks. Final Edge runs passed 38 practice, 24 continuity and 10 overhead checks. A first practice run raced Stop and Start. The test now waits for the control to reflect the stop. The browser tests use simulated scenes. Real livestream recovery, sustained operation, scoring and per-shot player identity remain unverified.

The RTX 4060 Laptop GPU with 8 GB VRAM ran CUDA inference and training. Median warm dual-scale ball inference including postprocessing was 81.2 ms for the default pair. This excludes decoding, player inference, UI and recording. The default 10 Hz analysis target allows 100 ms per processed frame. Measure full-loop rate, queue lag, dropped shots, memory and temperature for a complete match before setting a minimum PC specification. CPU fallback has no measured real-time guarantee.

For an arena pilot, evaluate unseen matches by angle and visibility with separate automatic, predicted and corrected reports. Target at least 99% ball precision, recall, identity, count, pocket localization, shot precision and recall and rack transitions. Target 98% shooter accuracy at 95% coverage and 98% pocket event accuracy. Require duplicate shots, referee assignments and LED false positives below 1% each. Report denominators and uncertainty. Keep the operator in control until full-match results support automation.
