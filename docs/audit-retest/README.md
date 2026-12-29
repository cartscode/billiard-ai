# Retest against the audit's 31 checks

29 December 2026. Audit SHK-AUD-20261229-23d442f, desk `29ee4ea` plus this change. Simulated camera events only: no real footage, camera, GPU or OBS.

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

## Added afterwards: end of Milestone 1

| Item | How it works | Checked |
|---|---|---|
| Lost camera (G21) | The desk tries again every 2 seconds and says so on screen. It continues only when at least 4 pockets are where they were, and stops if the view is different. The open shot is left for the operator | Pretend camera, away for 10 s: tracking resumed by itself 0.9 s after it was back |
| Backups (G31) | Every decision is also written to `backups/<store>/<date>/`. A damaged match can be restored on the Reports page. The damaged file is kept | Restored a match with its score. `python -B qa/kill_check.py`: 20 forced kills, 86 confirmed shots, 0 lost |
| Gemini (G23) | `dashboard.cmd` sets it to 0 | Test reads the launcher |

## Milestone 2: one-screen live desk (G30)

`node qa/screens.mjs` drives the real pages in Microsoft Edge with Playwright. The camera is scripted.

| Finish line | Result |
|---|---|
| No scrolling at 1920 × 1080 | Met in 11 situations. Also at 1920 × 940, 1366 × 768 and 1180 × 820 |
| Every live control at least 44 px | Met at the same sizes |
| Confirm a normal shot in 1 tap | 1 tap |
| Correct a shot in 4 taps or fewer | 2 or 3 for one mistake, 4 for a wrong ball and a wrong player |
| Playwright covers the three QA cycles | 31 of 31, by clicking. Resuming the feed after a restart is sent to the desk directly |

- The right side shows either the oldest camera call or the pad for a shot by hand, never both.
- A call that arrives while a shot is being entered waits. Taps in the first half second after the panel changes are ignored, so a double tap cannot decide the next call.
- A shot entered by hand is stored as the operator's decision. It is no longer flagged for checking.
- A ball, player and foul type that are all wrong need 6 taps. Rejecting the call and entering the shot is not shorter.
- Upright tablets and phones scroll down, with the camera call first.
- Not tried on a real tablet, with a real camera picture, or by an operator during a match.

## Still open

- A moving ball that gets hidden just before a pocket is still suggested as a pot.
- If a player misses every ball straight after a foul, the desk takes it for placing the cue ball. Add that shot by hand.
- Winner breaks only. No alternate break.
- Reconnecting has not been tried with a real camera.
- With two cameras, only the overhead one is checked for the same view after a reconnect.
- Copies are never deleted. They are on the same drive unless the desk is started with `--backup`.
- Camera calls that nobody decided yet are copied with the next decision, not before.
- A power cut was not tested, only ending the program.
- The first screen after a start reads every saved match once: about 6 seconds with 50 large matches. After that, 0.02 seconds.
