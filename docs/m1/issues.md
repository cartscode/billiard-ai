# Issue to test map

No row has a time in recordings A, B or C, because those files are missing. "Input" says what was used instead.

| # | Issue | Input | What the operator saw | First part that failed | Change | Test | Pass when | Fallback |
|---|---|---|---|---|---|---|---|---|
| 1 | Uncertain 9 wins a rack | Synthetic event (audit probe P1, P2) | Score jumps to 1–0 | `camera_event` | Calls wait in a queue | `test_safe_scoring.py` | 0–0 until decided | Add shot by hand |
| 2 | Three guessed fouls lose a rack | Synthetic (P3) | Rack awarded | `camera_event` | Each guess needs Foul or No foul | same | 0–0 | Same |
| 3 | 13 uncertain nines end the match | Synthetic (P4) | 13–0, capture stops | `camera_event` | Same as 1 | same | Match stays open | Same |
| 4 | Hanging ball is potted | Real label positions, Hadley stills 194579 and 196735, with simulated box movement | Ball disappears from the table list | `_inside_pocket`, one look | Several looks, deeper limit | `test_pot_rule.py` | 0 pots at 2 px | Reject |
| 5 | Ball rattles and comes out | Synthetic (T6) | Pot called | `_capture_entries` | Entry is withdrawn | `test_pot_rule.py` | 0 pots | Reject |
| 6 | Wrong pot hides itself | Code reading | No warning | `active_detections` | Warning when still visible | `test_capture_loop.py` | One warning | Edit shot |
| 7 | Camera cuts look like shots | Synthetic (T4 and cut test) | False shots | Fixed-view default for files | View check on by default | `test_capture_loop.py` | 0 false shots | Reject |
| 8 | Second click or old tab changes the wrong shot | New in this brief | Double undo, wrong edit | `/desk/action` | Revision check | `test_first_path.py` | Second action refused | Refresh |
| 9 | Same recording played twice scores twice | New in this brief | Repeated calls | No source memory | "Already decided" warning | `test_first_path.py` | Flagged, not public | Reject |

Highest impact, done first: 1 to 4.
