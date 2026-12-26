# Stance fine-tuning and dashboard QA

Run from the repository root with the CUDA environment active and a fresh runs/arena_ft directory. The two local match recordings are required.

```powershell
python scripts/stance_ft/train.py --video "videos/2026-12-23 20-50-30.mp4"
foreach ($i in 1,2,3) {
    python scripts/stance_ft/cycle.py $i
    python scripts/stance_ft/qa.py $i
    python scripts/stance_ft/qa.py $i --arena
}
python scripts/stance_ft/measure.py
```

The pilot prepares 273 training, 83 validation and 167 test frames from one recording. Each five-epoch cycle starts independently from arena-stance.pt. Use the validation split for selection. The test interval has been reviewed before and cannot establish generalization to other matches.

See results/stance-ft.json. At confidence 0.25 and IoU 0.5 the original model achieved 86.49% aiming F1, compared with 85.45%, 81.82% and 80.00%. Keep the original weights.

Flask test-client checks run the tracker in isolated folders. The overhead clip from 20260708 Hadley vs Dennis.mp4 tests manual P2 selection and a single pot. The angled arena clip checks preview and player state only. All three overlays showed idle on the foreground player labeled aiming at frame 132600. Stance predictions do not assign turns.
