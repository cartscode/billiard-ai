# Sharks · Repository evidence map

Use with [the repository-only prompt](03-SBA-v1.1-Update.md). All links below stay inside this repository. This snapshot covers [fbc8f1f](https://github.com/cartscode/billiard-ai/commit/fbc8f1ff6af15caff7a78bfeeb95f752a71be4f0) on `rafael/local-training`. Verify the current revision before relying on these observations.

## What is available

| Question | Where to look | What to verify |
|---|---|---|
| Which ball model is used? | [Application checks](../../App.py), [detector](../../scripts/detector.py), [stripe classifier](../../scripts/yellow.py), [weights](../../models/) | Check `BILLIARD_WEIGHTS`, path-dependent stripe activation and the actual caller. The default detector is `models/9ball-full60.pt` paired with `models/yellow.pt`. |
| When does a pocket entry become a pot? | [Tracker](../../scripts/shot_tracker.py), [capture](../../arena_capture.py), [desk](../../matchdesk.py), [rules](../../referee.py) | Trace `_capture_entries`, fallback disappearance logic, shot completion and operator correction. Check for one event per ball and a single final shot per capture. |
| What protects the broadcast? | [Operator](../../arena.html), [broadcast](../../broadcast.html), [desk settings](../../desk_config.py), [view gate](../../scripts/view_check.py) | Check uncertain events, manual confirmation, replay suppression and disconnect behavior in each mode. |
| What can be evaluated? | [Training notes](../../results/video-training.md), [example annotations](../../scripts/arena_labels.csv), [evaluation](../../scripts/evaluate_reviewed.py), [replay QA](../../scripts/studio_qa.py) | Read input requirements before invoking a script. A label manifest alone does not supply source images. |

## Evidence boundaries

The audited tree contains no `SBA_Billiard_ML_Spec_v1.1.pdf` or verified transcription. No claims below describe that specification. If the owner makes a shareable reference available later, preserve its version and page numbering and link it here. A private original should stay out of a public repository.

The tracked source includes model artifacts and evaluation reports. The [ignore rules](../../.gitignore) exclude `dataset/`, `videos/` and `runs/`. No files in those three directories were tracked at the audited commit. Binary weights may be unreadable in a text-only connector. Avoid assuming a complete training environment, venue footage or a live feed.

## Previously reported results

- [Ball evaluation](../../results/README.md) reports 97.33% ball F1 at IoU 0.50 on 110 frames from one match. There were zero matched 1/9 swaps but five missed 1-balls. The pocket-inclusive and in-play results use different denominators. [Rack trial](../../results/racks.md) covers the optional candidate.
- [Stance experiments](../../results/studio-training.md) report 86.49% aiming F1 for the original and 85.45%, 81.82% and 80.00% for the three later candidates. Cycle 3 reached 94.55% validation F1. The original performed better on the reviewed test frames. [Paired tracking results](../../results/arena-cycles.md) measure another pipeline.
- [Camera reassessment](../../results/angle-reassessment.md) describes cuts producing false events, a stability safeguard and recordings of different matches. That composite cannot establish synchronized multi-camera accuracy.
- [Desk evaluation](../../results/wizard-evaluation.md) reports operator-injected scratch and legal 9 events. It also describes a 10 FPS recording-based default. Neither automatic foul detection nor live end-to-end stream throughput follows from those checks.

## Reproducible software check

Use an isolated checkout with compatible Python, pytest, PyTorch and the relevant [project dependencies](../../requirements.txt). Include the tracked `models/yellow.pt`. Run from the repository root.

```sh
python -m pytest -q test_detector.py test_local.py test_referee.py test_studio.py --disable-warnings --tb=short
```

At the audited revision, an isolated export using Python 3.12.10 without the stripe weight produced 37 passes and one missing-file failure. Including the tracked stripe weight gave **38 passed** without private recordings. This is a selected software regression check. It does not rerun the training or validate live accuracy. In particular, see [pocket entry and near-miss tests](../../test_studio.py), [referee and camera tests](../../test_referee.py), [detector tests](../../test_detector.py) and [identity tracking tests](../../test_local.py).
