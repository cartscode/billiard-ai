# Retest against the audit's 31 checks

29 December 2026. Audit SHK-AUD-20261229-23d442f, desk `57e30d6` plus this change. Simulated camera events only: no real footage, camera, GPU or OBS.

| | GitHub `23d442f` | Before this change | Now |
|---|---:|---:|---:|
| Checks passed, of 31 | 22 | 28 | **31** |

Results: [before](before.csv), [after](after.csv). Run them again: `python -B qa/audit_checks.py`

## Failed checks, now fixed

| Check | Change |
|---|---|
| Race length (QA2-10) | "Race to" in setup step 8, from 1 to 25 racks. 13 unless changed |
| Reopen a match (QA3-08) | Reports page: **Continue this match** |
| Damaged old file (QA3-09) | The desk keeps working, names the file and never changes it |

## Wrong suggestions, now fixed

None of these changed the public score, because an operator has to confirm. But pressing Enter would have accepted them.

| Situation | Before | Now |
|---|---|---|
| Shirt misread | The other player was suggested | Turn order decides, the shirt gives a warning |
| Resting ball hidden near a pocket | "Potted" | "The camera lost sight of the 9 near a pocket. Is it down?" |
| Cue ball placed by hand after a foul | "Miss" | No call. The decision record notes it |

Who breaks first can still come from the shirt, if the opening shot is set to Auto.

## Still open

- A moving ball that gets hidden just before a pocket is still suggested as a pot.
- If a player misses every ball straight after a foul, the desk takes it for placing the cue ball. Add that shot by hand.
- A lost USB camera still ends tracking. Connect it again by hand.
- Winner breaks only. No alternate break.
- `dashboard.cmd` still turns Gemini on for the old tracker.
- No automatic backup of match files.
- The first screen after a start reads every saved match once: about 6 seconds with 50 large matches. After that, 0.02 seconds.
