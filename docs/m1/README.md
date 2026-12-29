# Milestone 1 handoff: safe scoring

> Later work: [step 2, close the known gaps](../step2/README.md). It resolves gaps 1 and 4 below. Then [step 3, choose the right source](../step3/README.md), and [step 4, use a second device](../step4/README.md), which resolves gap 6.

Status: **ready for offline review**. Not ready for a venue pilot or wider use.
Audit SHK-AUD-20261229-fbc8f1f, built from `fbc8f1f` on local branch `redevelopment-m1`. Nothing was pushed.

| Read this | For |
|---|---|
| [setup.md](setup.md) | Start, stop, versions, settings, model files |
| [operator.md](operator.md) | One-page guide for match night |
| [architecture.md](architecture.md) | Data flow, data contracts, screens |
| [deployment.md](deployment.md) | OBS view, venue network design, recovery, migration, rollback |
| [acceptance.md](acceptance.md) | Acceptance matrix, three QA cycles, capability matrix, measurements |
| [venue-checklist.md](venue-checklist.md) | What to record and check before a pilot |
| [decision-record.md](decision-record.md), [issues.md](issues.md) | Why each part was kept or changed |

## What changed since the audited version

- Camera calls wait for the operator. Only Confirm, Correct or a manual shot changes the score.
- A ball resting on the pocket lip is no longer called potted.
- The 9 rolling through the spot the 1 just left no longer swaps the two balls.
- Undo gives a confirmed, corrected or rejected camera call back to the operator.
- A click from an outdated screen is refused, so a double click counts once.
- The broadcast page uses its own endpoint, which contains no waiting calls, sources, settings or private profile data. Its layout buttons no longer appear when the page loads.
- Every shot keeps its source, model fingerprint, event ID, decision and the revision that made it public.
- Replaying the same recording marks repeated shots.
- Other websites open in the same browser cannot read or change the desk.
- Clip recording is off until switched on.
- `run_desk.py` starts one desk per record folder, on this computer only. `--simulation` uses made-up sources and a separate folder.

## Known gaps

1. **Ball detection is unverified in this build.** Windows policy blocks PyTorch here, so no network ran.
2. **No arena footage was tested.** Recordings A, B and C are missing and no development interval is approved.
3. No real camera, OBS or two-camera test. Skew between feeds is not measured.
4. Below 3 analysed frames per second the simulated winning 9 was missed. The desk shows the rate but does not yet switch suggestions off.
5. Undo returns a rejected call only when the reject was the latest action. Older rejects stay in the correction log.
6. No login, so the desk must stay on this computer.
7. Clips have no automatic deletion.
8. Excel export needs `openpyxl`. It is in `requirements.txt` but not installed in the `billiard-ai` environment.
9. Single-screen design. If the operator closes the browser, calls keep waiting, but nobody is alerted.

## Next work, in order

1. Offline review with the simulation, by the person who will operate the desk.
2. Run the detector tests and an approved recording interval on a computer where PyTorch works.
3. Get one clean overhead recording and complete the venue checklist.
4. Warn and pause suggestions when analysis is too slow.
5. Two feeds with measured skew, then login and venue network access. Each needs its own approval.

Money costs are unknown. Section 6 of the audit lists the quantities. This milestone needs no paid service.
