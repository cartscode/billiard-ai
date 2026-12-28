# Milestone 1 decision record

Approved: Milestone 1 (Safe scoring) of audit SHK-AUD-20261229-fbc8f1f, from revision `fbc8f1f`.
Not approved, so not built: venue tests, event labelling, model training, two-feed capture, login, LAN access, live or OBS changes, publishing.

## Is the audit still valid?

| Check | Result |
|---|---|
| Base revision | Unchanged, `fbc8f1f` |
| Model files | Byte-identical to `fbc8f1f` (`9ball-full60.pt` starts `60badfd3`, `yellow.pt` starts `04c4ef66`) |
| Recordings A, B, C | Still not on this machine. Their role, overlap and quality are unknown |
| Hadley vs Dennis recording | Found after the audit, in the OneDrive folder. All ball training images come from it and no development interval is approved, so it was not opened |
| Ball detector on this machine | Still blocked by Windows policy |

## Approach

| Option | Decision | Why |
|---|---|---|
| Keep the backend, replace only the page | No | The unsafe step was in the backend |
| Redesign into modules | Later | Useful, but slower to make scoring safe |
| Rebuild | No | Throws away tested rules and tracking |
| **Improve in place** | **Yes** | The audit scored it 86 of 100. Fewest moving parts |

## Component choices

| Component | Choice | Audit evidence | Contract | Benefit | Cost | Regression test |
|---|---|---|---|---|---|---|
| `referee.py` rules | Keep | Rules replay correctly | Ledger in, score and rows out | Tested house rules kept | None | `test_referee.py` |
| `scripts/shot_tracker.py` | Refactor pot rule only | Hanging 6-ball potted in 198 of 200 runs | Detections in, shot events out | A ball on the lip is not a pot | Small | `test_pot_rule.py` |
| `scripts/detector.py`, `yellow.pt`, stance and jersey models | Keep, unchanged | No approved experiment | Frame in, boxes out | No model risk | None | `test_detector.py` (needs PyTorch) |
| `arena_capture.py` | Refactor lightly | Slider dead zone, files assumed fixed view | One loop for live, recorded and simulated input | Same decision code for every source | Small | `test_capture_loop.py` |
| `matchdesk.py` event handling | Refactor | Camera calls scored at once | Camera writes proposals. Only operator actions write the ledger | No unconfirmed public score | Medium | `test_safe_scoring.py` |
| `arena.html`, `static/` | Refactor | No reject, no edit | Desk API | Decisions in one or two actions | Medium | Browser QA |
| `broadcast.html` | Refactor | Showed unconfirmed calls | Reads `/desk/public` only | Cannot receive waiting calls or private data | Small | `test_first_path.py`, browser QA |
| JSON match store | Keep, add a one-desk lock | Two desks could write one store | One launcher owns one store | No duplicate writers | Small | `test_first_path.py` |
| SQLite, login, separate capture process, live jersey matcher | Defer | Milestones 5 and 6 | – | – | – | – |
