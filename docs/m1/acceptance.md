# Acceptance and test evidence

29 December 2026, on Rafael's Windows 11 laptop. This is not Carter's machine.
**Everything here is simulated or synthetic, except row 7, which uses real label positions.** It shows how the software behaves, not how well a camera sees balls.

## Acceptance matrix (criteria from the audit)

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | 1,000 random camera events change nothing public | Pass | `test_safe_scoring.py` |
| 2 | Confirm, Correct, Reject take at most two actions | Pass | Browser |
| 3 | Any past shot can be corrected and later scores recompute | Pass | `test_safe_scoring.py` |
| 4 | No broadcast mode shows an unconfirmed result | Pass | `test_first_path.py`, four modes in the browser |
| 5 | Stopping the camera does not affect manual scoring | Pass | `test_safe_scoring.py` |
| 6 | Existing rule tests pass | Pass | `test_referee.py`, `test_studio.py` |
| 7 | A ball on the lip is never proposed as a pot | Default model only. The rack model failed until [step 2](../step2/README.md) | Table below |

## Old and new version, same input, nobody deciding

`qa/compare.py`, default settings except clip recording off in both.

| Input | Audited version, public | This version, public |
|---|---|---|
| SIMULATED 1 - break and a clean 9 | 1-0, 2 shots | 0-0, 2 waiting |
| SIMULATED 2 - disputed shots | 0-1, 4 shots | 0-0, 4 waiting |
| SIMULATED 3 - camera cut, replay and unplugged feed | 0-0, 4 shots | 0-0, 3 waiting |
| Audit probe P1: uncertain 9 | 1-0, 1 shots | 0-0, 1 waiting |
| Audit probe P3: three guessed fouls | 0-1, 3 shots | 0-0, 3 waiting |
| Audit probe P4: thirteen uncertain nines | 13-0, 13 shots | 0-0, 13 waiting |

| Tracker check, 200 runs each | Audited version | This version |
|---|---|---|
| 6-ball resting on the lip, frame 194579, 2 px movement | 99 false pots | 0 |
| 6-ball resting on the lip, frame 196735, 2 px movement | 198 false pots | 0 |
| 9 rolls through the 1's old spot, 1 px movement | 109 wrong results | 0 |

## QA cycles

Build: branch `redevelopment-m1`. Model: `simulated`. Browser: the Claude desktop browser pane at 1024 × 768 and 375 × 812.

| Cycle | Checked | Result |
|---|---|---|
| 1. Normal | 12 setup steps, preview (6 pockets), break pot, winning 9, Enter twice, four broadcast modes, Excel | Pass. Queue, ledger and public score agree at 1–0 |
| 2. Disputed | Wrong foul guess answered No foul, ball on the lip, scratch, rattled 9, hidden ball, fouled 9, legal 9, safety, undo, stale screen | Pass after fixes 2, 3 and 4 |
| 3. Failures | Camera cut, replay, unplugged camera, same recording twice, refresh, restart, second desk, ten identical clicks, slow analysis, other-website requests | Pass, with the slow-analysis limit below |

**Faults these runs found, all fixed**

1. The 1 and 9 swapped when their paths crossed after the break.
2. Undo after Confirm lost the camera call. It now comes back.
3. Undo after Reject removed a different shot.
4. A manual Safety was flagged for review and left out of the public footer.
5. Broadcast layout buttons showed for 2.5 seconds on every page load.
6. Simulation waited 23 seconds for the blocked network library.
7. Excel export gave a bare server error when `openpyxl` was missing.

**Skipped**

| Item | Why |
|---|---|
| `test_detector.py`, `test_repeat_players.py`, 6 end-to-end tests | Need PyTorch, blocked by Windows policy |
| Rack lift from a picture, player lineup | Need the networks. The simulation starts with the rack in place |
| Physical camera swap, two-camera skew, OBS impact, GPU | No camera, clean footage or permission |
| Screen reader | Not tested |

## Measurements

Desk on this laptop, simulation mode, up to 201 shots in the match, 200 requests each.

| Action | p50 ms | p95 ms | Worst ms |
|---|---|---|---|
| Save one shot | 22.3 | 39.8 | 94.4 |
| Operator refresh | 38.4 | 47.5 | 54.3 |
| Public score | 17.3 | 30.1 | 48.4 |

Key press to updated operator page: 28–38 ms in 8 presses. The public page asks for the score every 750 ms.
Memory: about 61 MB without the networks. Ten identical clicks at once: 1 accepted, 9 refused.
Capture-to-call time with a real camera: not measured.

| Analysed frames | Pots proposed, clean scene (correct: 1, 9) | Pots proposed, disputed scene (correct: 1) |
|---|---|---|
| 10 frames/s | [1, 9] | [1] |
| 5 frames/s | [1, 9] | [1] |
| 3 frames/s | [1, 9] | [1] |
| 2 frames/s | [1] | [1] |
| 1 frames/s | none | none |

**Minimum tested hardware for camera scoring with this build: none.** The audit's earlier project figure (RTX 4060 laptop, one 1080p file, 10 frames per second, no streaming) was not repeated.

## Capability matrix

| Capability | State |
|---|---|
| Manual scoring, rules, correction, undo, records | Works, tested |
| Review queue and public score | Works, tested |
| Pot suggestions | Logic tested in simulation. Accuracy unverified |
| Scratch suggestion | Logic tested in simulation. Accuracy unverified |
| First contact and wrong-ball foul | Guess only. Operator must answer |
| Rails, illegal break, push-out, intent | Operator decides |
| 1 or 9 identity | Improved after crossings. Accuracy unverified |
| Shooter | Turn order. Jersey hint unverified here |
| Camera cuts and replay | Cuts and repeated recordings tested in simulation. A replay inside a live feed gives a warning, not proof |
| Two cameras, skew | Not built |
| Login, venue network | Built in [step 4](../step4/README.md). Not tested at a venue |
| Cue direction, shot difficulty, win probability | Not built, no evidence |
