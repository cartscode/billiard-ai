# Trial merge of redevelopment-m1 and sba/v1.2

Branch `sba-merge-trial`, 29 December 2026. A trial: not approved for a live match.

## How the two designs meet

Both branches changed who decides a camera call. This merge keeps one way: a call waits outside the match until
the operator decides, in every match and under both sets of rules. The rules are a choice at setup.

| Part of sba/v1.2 | In this merge |
|---|---|
| SBA 1.2 rules for singles | A choice on the rules page of the setup. Starts off. Refused for doubles. |
| Miss, No attempt, 9 goes back on a foul | Buttons on the call and on the pad, only with SBA rules |
| Event timeline in the log and Excel | Kept, for SBA matches |
| Goes on with the table camera when the player camera fails | Kept, also for recordings. The desk keeps trying the player camera, and the call says so. |
| Replays with both angles | Kept |
| Adding a recording on the page | Kept. Desk computer only, not on the practice desk. |
| Speeds of camera, detection and tracking, and time between angles | Kept |
| `/sba` label review and training export | Kept unchanged. Desk computer only. |
| `SBA_PREVIEW=1` | Kept, also for `run_desk.py` |
| Matches saved by that desk | Open with the same score. Calls it held stay held, and are decided with Edit. |

## Left out on purpose

- **Automatic scoring of verified pots** (`lowest_first`). Nobody has approved a score without an operator.
- **The shirt decides the shooter.** Turn order does, and a different shirt gives a warning.
- **60 looks a second as the default.** It stays at 10. 60 can still be chosen.
- **Rebound flag and the strict tracker mode.** Our tracker already cancels a pot when the ball rolls back out,
  and asks about balls it lost.

`results/sba12.md` describes the desk before this merge, so its text on automatic pots does not apply here.

## Open questions

1. Are three fouls and push-outs really out under SBA rules? `configs/sba_v1_1.json` says UNAPPROVED and TBD.
2. May the desk ever score without the operator?
3. Which pot percentage should viewers see: pots of all shots, or pots of pots and declared misses?
4. A break where nothing goes down: is it a miss, no attempt, or something else?

## Checked

- 518 tests passed, 6 skipped. 31 of 31 audit checks. 133 of 133 browser checks, 36 of them for SBA.
- 20 forced kills during scoring: 87 confirmed shots, none lost.
- One SBA rack played on the practice desk with simulated pictures.
- A match made by the sba/v1.2 code opened with the same score and the same held calls.

Speed of the whole camera loop on one laptop (NVIDIA RTX 500 Ada, 4 GB), blank Full HD video, about 6 s each.
There were no players in the picture, and players make it slower. It says nothing about accuracy or about long matches.

| Setting | Looks per second |
|---|---:|
| Best, 1 camera | 18.3 |
| Best, 2 cameras | 14.8 |
| Balanced, 2 cameras | 20.9 |
| Light, 1 camera | 38.9 |
| Light, no graphics card | 5.7 |

Not checked: real cameras, a real match, two real recordings of one match, OBS, and the venue network with this branch.
