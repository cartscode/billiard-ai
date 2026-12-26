# Sharks Arena camera and model reassessment

Keep the deployed full60 ball detector, stripe classifier and original stance model. The view check uses the fixed framing of these two Sharks cameras. It is a brightness and geometry heuristic. Recheck it if zoom, lighting or table orientation changes.

## Live VDO.Ninja checks

Two 100-frame tests used the same link, at different times. Both showed only the overhead view. No match was started or saved. The first run took 36.2 seconds, analyzed 33 frames and detected six pockets and the cue on all 33. After changing frame request timing, the second run averaged 7.5 fps. It classified all 100 as top, analyzed 96, found the cue on 96 and found six pockets on 92. Two shot events were observed without referee labels. These figures measure detection coverage, not accuracy. A ball being absent or obscured can change the counts.

## Replay

The two recordings depict different matches. The edited sequence is a stress test and does not represent a synchronized match.

- The [view audit](view-recheck.json) classified 108 of 108 sampled overhead frames as top, 166 of 167 side frames as side and one as unknown. On 20 overhead frames each of four ball detectors returned the cue and six pockets every time. None returned six pockets on any of 20 side frames.
- In the [frozen-frame control](cut-recheck.json), four cuts produced four false shots and one false pot for full60. Resetting ball tracks on a cut and requiring three stable overhead frames eliminated those events. The real 1-ball pot at about 199.7 seconds was still counted. A separate 100-frame integrated replay with 88 overhead frames and 12 side frames recorded one shot in diagnostic mode. No match files were written.
- The switch check applies to VDO.Ninja and diagnostic mode. It pauses ball tracking on side or unknown frames and resets on gaps over 0.55 seconds. An interrupted shot may be lost and needs review. The match ledger persists. The six original dashboard replay checks are separate from this test.

## Player evaluation

The 167 labeled frames are from the later portion of the same Sharks recording, with 56 positive aiming labels. At confidence 0.25 and IoU 0.5, the original stance detector had 48 hits, 7 false positives and 8 misses. Aiming F1 was 86.49%, compared with 85.45%, 81.82% and 80.00% for the three stance cycles. The original and pilot test mAP50–95 were 72.35% and 71.99%. The frame-presence counts in the cut report omit IoU and answer a different question.

The trained jersey classifier matched 286/311 labeled player crops and 307/334 including others. Three regenerated 30-epoch player heads matched 289, 287 and 281 of the 311. Pure shirt color matched just 80/311 using the exact lime/yellow labels. It is a suggestion for live registration. Check names and jersey assignments. Similar shirts, visitors and different lighting remain risks. No weights were promoted.

## Reproduction

From the repository root with the local CUDA environment, recordings and prepared stance training directories, run the following commands. The player head output folder must be fresh.

```powershell
python scripts/stance_ft/measure.py
python scripts/train_cycles.py --cache runs/arena_ft/frames --out runs/retest-players
python -m scripts.recheck_views
python -m scripts.recheck_cuts
```

The root test suite passed 50 checks. Six environment-dependent tests were run separately for each regenerated head, passing 18/18. All three stance cycles also passed both legacy dashboard replay checks. No full referee-labeled match or original ball training dataset was available. First contact, rail fouls, scratches and match winners have no measured live accuracy here.
