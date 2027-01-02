# Step 6: retrain everything that can be trained, and name more shooters

2 January 2027. Built on `49bbc32`. No live system, camera or OBS was used. Every older model file is unchanged and can still be chosen.

**This is not the accuracy of a real match, and 100 % was not reached.** All labelled pictures come from two recorded matches: one from
above for the balls, one from the side for the players. The other light is simulated on them. The strokes are drawn. A real figure needs
a new recorded match with a score sheet.

Every model was chosen on validation pictures. The chosen one was then scored once on test pictures it had never seen. Those
come from a later part of the same match, and earlier models had been scored on them before.

## Balls: `9ball-hall.pt` with `yellow-hall.pt`, the new default

Trained on the same 253 pictures, now also with green and pink lamps, washed-out colour, haze and compression. 110 test pictures, 781
balls in play in each light:

| Light | Right before | Right now | Wrong number before | Wrong number now |
|---|---:|---:|---:|---:|
| normal | 99.9% | 99.7% | 0 | 0 |
| dim | 100.0% | 99.7% | 0 | 0 |
| bright | 99.6% | 99.5% | 0 | 1 |
| warm | 98.3% | 99.4% | 8 | 0 |
| cool | 99.5% | 99.2% | 0 | 2 |
| blurred | 96.7% | 99.6% | 21 | 0 |
| noisy | 99.2% | 99.5% | 1 | 0 |
| green lamps | 88.2% | 98.3% | 33 | 4 |
| one lamp | 99.4% | 99.6% | 0 | 0 |
| dark camera | 99.5% | 99.4% | 0 | 0 |
| washed-out colour | 92.8% | 99.5% | 22 | 1 |
| compressed | 96.8% | 98.8% | 8 | 5 |
| haze | 91.7% | 99.7% | 0 | 0 |
| lamp mirrored on the cloth * | 97.6% | 98.5% | 2 | 3 |
| moving camera * | 99.6% | 99.7% | 2 | 0 |
| half the resolution * | 99.9% | 99.7% | 0 | 0 |
| **All** | **97.4%** | **99.4%** | **97** | **16** |

\* Never used in training. Full counts: [exam.json](exam.json). Repeat with `scripts/score_light.py`.

- Where the earlier model was already good (normal, dim, bright, cool, dark camera, half the resolution) it is not better: 1 to 2 balls of
  781 worse, which is within chance.
- The boxes counted as "extra" in normal light are real 6-balls at the edge of a pocket, where the label lies a hair inside it.
- When both yellow balls got the same number, one of them used to vanish. Now they are compared with each other, and the operator is
  asked as for any doubtful 1 or 9.

## Players from the side: `arena-stance-side.pt`

167 test pictures, 311 players, 56 of them aiming, at the certainty the program uses (0.5):

| | Before | Now |
|---|---:|---:|
| Players found | 293 | 299 |
| Aiming players found | 45 | 49 |
| False "aiming" | 7 | 7 |

**From above it is not used.** There are no labelled people from above. On 112 overhead stills it agreed with the general person model
on 35 of 63 people, the earlier model on 39. One camera above the table therefore keeps `arena-stance.pt`.

## Lime and yellow shirts: `jerseys-hall.npz`

The same 560 reviewed people, each in 16 kinds of light. 334 test people: normal 310 → 311, dim 255 → 315, warm 252 → 307, cool 293 → 304
right. The shot logger uses it only for a lime and a yellow player seen from the side, until the operator has taught the shirts.

## Who took the shot (no training, `shotlog/shooter.py`)

Most open shots were not the fault of a model. The pictures were clear, and the decision threw them away. Now:

- a shirt that single pictures show clearly is used, even if the average is unclear. At least 3 clear pictures must agree, make up half of
  all readable ones and lie 0.3 seconds apart, so that a few misread pictures of a stranger name nobody;
- somebody who left the cue ball no longer holds back the player who took the place. Only the stroke line shows this, not a pose
  that was lost. Somebody in the same colour counts as the same person only if they appear soon after and within walking distance;
- two people who were followed as one are taken apart when the shirt changes for good;
- a bystander behind the player does not count while the player is missed for 0.3 seconds or less.

| `qa/shotlog_shooter.py`, 8,100 drawn strokes not used while fixing (seeds 501 to 503) | Before | Now |
|---|---:|---:|
| Right, of 5,593 with the shooter in view | 4,852 (86.8 %) | 5,279 (94.4 %) |
| Wrong among all named | 51 of 5,372 (0.9 %) | 51 of 5,811 (0.9 %) |

A first version reached 95.4 %. A second review then built cases that the drawn strokes do not contain, and it gave wrong names there:
strangers misread in a few pictures, a lost pose, somebody passing the cue ball, a word of the operator overruled. Each is now a test in
`test_shotlog_attribution.py`. That cost one point, and those shots stay open.

Most of the rest stepped in too late to be seen clearly. Those shots stay open on purpose, because a guess would bring wrong names.

## Not retrained

`arena-crops.pt`, `arena-players.pt`, `arena-joint.pt` and `arena-shirts.npz` belong to older review tools. The match desk and the shot
logger do not use them.

## Three full test rounds

Each round ran every test file, four browser checks (202 points), the 31 audit checks, 20 forced shutdowns, 1,500 simulated shots, 2,700 drawn
strokes and the real stills in changed light. Round 1 ran before the second review, round 2 after its fixes, round 3 on a fresh copy of the code.

| | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| Automated tests passed / failed | 873 / 0 | 924 / 0 | 924 / 0 |
| Confirmed shots lost in forced shutdowns | 0 of 95 | 0 of 104 | 0 of 79 |
| Simulated shots: first ball hit right / wrong | 90.3 % / 9.3 % | 90.9 % / 8.5 % | 90.0 % / 9.4 % |
| Drawn strokes: shooter in view named right | 1,809 of 1,882 | 1,775 of 1,864 | 1,797 of 1,882 |
| Drawn strokes: wrong among named | 14 of 1,983 | 19 of 1,958 | 18 of 1,973 |

Six tests in `test_arena_e2e.py` were skipped in every round. They need the two original match videos, which are not on this computer.
The first ball hit is the weakest automatic answer, and this step did not change it. The operator confirms every shot before it counts.

## Repeat or go back

`python scripts/train_light.py balls | yellow | people | shirts`, see the top of the file. The ball model took two rounds: 24 epochs from
`9ball-light.pt` at rate 0.0002 before haze was added, then 20 from its last state at 0.00015, and the best of those on validation.

To go back to the earlier ball model, choose `9ball-light.pt` in the detection settings. `git switch --detach 49bbc32` returns to the
version before this step.
