# SBA 1.2 singles preview

> Written before the trial merge. What changed since: [docs/merge-trial](../docs/merge-trial/README.md).

The working baseline is commit 1787737. The local branch backup/sba-before-v1.2 also points there. Existing match files and deployed weights were left in place. The preview uses separate match storage in .local/sba12-preview. Videos and the SBA frame review library remain shared. Start from the repository root in PowerShell.

    $env:SBA_PREVIEW="1"
    .\.venv\Scripts\python.exe -c "from App import app; app.run(port=5020)"

Open http://127.0.0.1:5020/ for the guided desk. Select singles and confirm both profiles. At the rules step the optional lowest-ball-first procedure enables automatic pots only when the vision checks pass. Leave it off to require contact review. This setting is a local convention pending an official rulebook. Existing recorded matches and doubles retain the previous scoring profile.

For pending shots, select the review count and open the earliest unresolved shot. Play the evidence, confirm the shooter and object balls, then choose a ruling. Legal confirms a clean pot. No attempt records a no-pot turn without a miss. A safety is excluded from the pot percentage. A 9 with a foul needs an explicit referee decision. Respot is available only as an operator decision. Leave other disputed dispositions pending. Later shots queue behind unresolved evidence. The shot log and workbook preserve event details and original calls.

## Verification

Each of three runs passed 87 tests, including Flask action and export tests for the eight requested scenarios, and packaged inference on two recorded sources using a different player checkpoint in each run. These tests use synthetic referee decisions and real video inference separately. No live match or physical camera was used. HTTP smoke checks returned 200 on the desk, state, settings, broadcast, review library and guide script. Browser interaction was not manually verified.

The 59.94 FPS overhead recording was replayed from 224 seconds for 11 seconds at 20 samples per video second. Each run detected one completed shot with ball 3 in the top middle pocket at 226.20 s. Replaying each event stream into an isolated match produced one pending call, zero misses and retained the pocket. Shooter and contact required review. The second video is for workload testing only. Its content is not established to be the same match, so timestamp skew is not evidence of camera alignment.

| Checkpoint | Inputs | Last rolling tracking FPS |
| --- | --- | ---: |
| 9ball-racks | Overhead | 13.9 |
| 9ball-full60 | Two recordings | 11.1 |
| 9ball-reviewed | Overhead | 13.7 |

Detector-only throughput ranged from 19.79 to 21.14 FPS on the RTX 4060 Laptop GPU across nine 30-frame runs. 60 FPS is a configurable target. File processing preserves sampled frames and may lag real time. Camera fallback preserves the overhead feed on secondary loss. Loss of the primary source stops analysis. VDO.Ninja supports a single viewer link with changing angles. Local recordings and webcams support two sources.

## Training and release decision

    .\.venv\Scripts\python.exe scripts/train_cycles.py --cache runs/arena_ft/frames --out runs/sba12-players
    .\.venv\Scripts\python.exe scripts/sba_validate_players.py
    .\.venv\Scripts\python.exe -m scripts.sba_benchmark

Training requires a fresh output folder. The three cumulative jersey and aiming classifier cycles used 560 reviewed crops and 30 epochs per cycle. Local candidates are kept under runs/sba12-players. These holdouts are intervals from the original corpus, not independent match-level evaluations.

| Head | Validation kit / 177 | Test kit / 334 | Test aim / 334 | Staff called player |
| --- | ---: | ---: | ---: | ---: |
| Original | 169 | 306 | 301 | 4 |
| Cycle 1 | 168 | 307 | 305 | 5 |
| Cycle 2 | 165 | 305 | 307 | 5 |
| Cycle 3 | 165 | 299 | 305 | 5 |

Keep the existing player baseline. The detector has 360 unreviewed frame proposals and no independent reviewed validation or test match. No detector retraining was performed. See sba-v1.1.md for annotation and split requirements. Source recordings, match records, clips, cached frames and candidate checkpoints are excluded from the push. See sba12-qa.json for raw metrics.

The rack trigger uses existing visual rack geometry. Cue-tip impact, referee identity and safety intent lack validated standalone models. Direct contact is a conservative trajectory heuristic. Suspected fouls, ambiguous shots and no-pot outcomes need human adjudication. Do not treat the preview as a validated autonomous referee.
