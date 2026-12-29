# Step 2: close the known gaps

Approved 29 December 2026 as step 2 of audit SHK-AUD-20261229-ab7c199-R2. Built on `ab7c199`.
No training, no model file changed, no live or network change.

**Status: ready for offline review.** Not tested on real play, a real camera or a real dim room.

## What changed

| Gap | Before | Now |
|---|---|---|
| Ball on the pocket lip | Called potted with the rack model | Called potted only when clearly down. If it stops at the edge, the desk asks "Is it down?" |
| 1 or 9 in poor light | Most 9-balls were named 1, with no warning | The desk checks the light around the ball and asks "Was it the 1 or the 9?" |
| Slow computer | Shots were missed with no warning | Camera calls pause and a notice says to score by hand |
| Shirt colours | A yellow shirt the camera sees as orange never matched its player | Setup ties each shirt to the colour the camera sees |

Also fixed: changing the balls on a call with a guessed foul used to drop the foul silently. Foul or No foul must now still be answered.

## Checks with the real models

Raw output: [real-stills.txt](real-stills.txt). Repeat with `qa/real_stills.py`. All stills come from one match, and the light changes are simulated.

| Check | Result |
|---|---|
| 6-ball on the lip, 2 stills, all 3 models and 4 sizes | 0 false pots in 24. The old rule made them |
| All other balls in play, 157 stills, default and rack model | 0 false pots |
| Normal light and 80%, 69 yellow balls in play | 0 questions, 0 wrong. One 1-ball not seen at 80% |
| 70%, 60%, 40% and warm light | **0 yellow balls named wrongly without a warning** |
| Normal light, ball counts on 157 stills | Identical to before |
| One real break and follow-up shot, 5 to 15 looks a second | Both found every time, as before |

## Good to know

- **More questions, on purpose.** A potted ball that stays visible near the edge of the pocket is now a question. No depth limit separates it from a ball on the lip: potted balls measured 0.08–0.95 and the lip ball 0.55–1.12.
- **In dim or warm light every 1 or 9 pot is a question** while both are on the table. Once the score shows only one of them left, the desk knows which it is and does not ask.
- **The light limits come from the training match.** A different cloth colour can also trigger the question.
- **The pause starts below 4.5 looks a second**, measured over 3 seconds. A camera set to 5 delivers slightly less than 5, and 3.75 still found both real shots.
- **Normal light can still raise a doubt.** The stripe was unclear on 3 of the 110 test stills. The desk asks only if that lasts for 3 of the last 10 looks.
- **The first 3 seconds are not judged for speed.**
- Do not run a bare `pytest`: it loads `scripts/test_model.py`, an old demo that downloads a sample picture. Run the `test_*.py` files in this folder instead.
- **The shirt colour is a suggestion to check.** It applies to this match only and is not saved to the profile. The setup screen was tested with made-up colours, not a real camera.

## Try it

Start the practice desk and pick `SIMULATED 4 - dim light and a ball on the edge` or `SIMULATED 5 - computer too slow`.

## Go back

`git switch --detach ab7c199` returns to Milestone 1. Match files work in both versions.
