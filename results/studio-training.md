# Sharks studio training and QA

Keep models/arena-stance.pt in production. Cycle 3 led on validation but missed 12 of 56 aiming instances on the held-out recordings. The original missed eight. None of the candidates improved held-out aiming F1.

| Stance model | Validation F1 | Test F1 | True positives | False positives | Misses |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 86.21% | 86.49% | 48 | 7 | 8 |
| Cycle 1 | 84.75% | 85.45% | 47 | 7 | 9 |
| Cycle 2 | 91.23% | 81.82% | 45 | 9 | 11 |
| Cycle 3 | 94.55% | 80.00% | 44 | 10 | 12 |

The split contains 273 training, 83 validation and 167 test frames. Each stance run used 30 epochs. The evaluation uses confidence 0.25 and IoU 0.5. The counts cover the test split only. Candidate checkpoints remain local under runs/broadcast30. The player classifiers also ran three 30-epoch cycles under runs/studio-players. The ball detector stayed fixed.

## Replay results

All three stance checkpoints passed the same match desk replay with both camera recordings. Each detected lime and yellow, transitioned through waiting and preparation, started at 25.9 seconds and recorded the 1 ball at 199.7 seconds. The test then submitted a scratch and legal 9 through the operator API to verify ball in hand, respotting, the rack score, the commercial phase, career records and six Excel sheets. These last events test rules and reporting. They do not measure automatic foul recognition.

The separate packaged player checks passed six tests per cycle using rack, break and later-shot clips respectively. The final repository suite passed 62 tests with cycle 3 enabled. Repeat runs use isolated temporary output folders.

Run python -m scripts.studio_qa N for each local cycle number from 1 to 3 with the original recordings and checkpoints present. See [camera checks](angle-reassessment.md) for live coverage and framing limitations. The same clips were reused across candidates. A new full match with independently scored shots, fouls and multiple rack lifts is needed to estimate live referee accuracy.
