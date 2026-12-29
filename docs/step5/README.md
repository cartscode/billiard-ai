# Step 5: retrain, critique and fix

29 December 2026. Built on `9bf812b`. Local work: no live system, camera or OBS was used. Every older model file is unchanged.

**What this does not prove: accuracy in a real match.** There is one labelled overhead match. The other light is simulated on its pictures, and the shots are simulated. A real figure needs a new overhead match with a score sheet.

## The new ball model

`models/9ball-light.pt` with its own 1-or-9 check, `models/yellow-light.pt`. It is the new default for new matches. The older models can still be chosen, and saved settings keep theirs.

Both older models failed in other light, mostly by naming balls wrongly. The new one learned from the same 253 pictures with the light changed at random each time. It was chosen on 47 validation pictures, then scored once on 110 test pictures it had never seen (781 balls in play). Those test pictures come from a later part of the same match, and earlier models had been scored on them before.

Balls found with the right number:

| Light | New | Current default | Rack model |
|---|---:|---:|---:|
| normal | 99.9% | 98.5% | 99.5% |
| dim | 100.0% | 85.8% | 87.8% |
| bright | 99.6% | 98.6% | 99.6% |
| warm | 98.3% | 60.2% | 61.1% |
| cool | 99.5% | 69.3% | 87.6% |
| blurred | 96.7% | 94.5% | 95.5% |
| noisy | 99.2% | 97.7% | 99.0% |
| green lamps * | 88.2% | 76.8% | 88.5% |
| one lamp * | 99.4% | 86.3% | 77.5% |
| dark camera * | 99.5% | 94.6% | 95.9% |
| grey * | 92.8% | 95.3% | 95.8% |
| compressed * | 96.8% | 93.6% | 96.0% |

\* Not used in training or in choosing the model. Full counts: [exam.json](exam.json). Repeat with `scripts/score_light.py`.

- **Weak spots:** green lamps, and washed-out colour, where the older models are 3 points better.
- **Picture size:** 960 and 1280 found 99.7% and 100% in normal light on the validation pictures. At 640 the new model found only 81.6%, so the desk refuses that pair.
- **1 or 9 in poor light is still a question.** The light warning was left as it is until a real dim or warm room has been tried.

## The shot logic

1,500 simulated shots per run with known answers, made with a set not used while fixing. Raw output: [shot-trial.txt](shot-trial.txt). Repeat with `qa/shot_trial.py`.

| At 10 looks a second | Before | After |
|---|---:|---:|
| Shots missed | 2.5% | 0.1% |
| Wrong first ball | 2.7% | 0.7% |
| Wrong pots | 0.3% | 0.1% |
| Pots asked about | 0.6% | 1.2% |

At 5 looks a second, missed shots fell from 3.9% to 0.6% and wrong pots from 2.3% to 0.3%. The rail check still asks about 10% of the time.

## Faults found by an independent review, all fixed

Each has a test in `test_review_faults.py`.

| Fault | Now |
|---|---|
| Undo after editing or removing an old shot deleted the newest shot | Takes back that change only |
| After a tap on a running call, later pots and questions were hidden | They appear, and the operator's own taps stay |
| Placing the cue ball for the break was offered as a missed break | Not a shot |
| A call where nothing moved was offered as a miss | Dropped |
| A named live camera warned that a new shot was already decided | Only recordings can repeat |
| Rejecting a false call cancelled a declared push-out | The push-out waits for the real shot |
| After a camera cut, a legal shot could be called "No rail" | The score decides whether it is the break |
| A hidden target ball gave a false "Wrong first ball" | The first ball stays open |
| One false box could name the wrong first ball | Ignored |
| Break-and-run went to a player who did not break | Belongs to the breaker only |

The review also found a crash in this step's own new code, fixed before the first commit.

## Files that are only in OneDrive

Many library files on the development laptop exist only in the cloud. The desk then starts slowly, and without internet it may not start. It now warns at the start. Fix: right-click the project folder in Explorer and choose **Always keep on this device**.

## Go back

Choose `9ball-full60.pt` under the detection settings to use the old model. `git switch --detach 9bf812b` returns to the version before this step.
