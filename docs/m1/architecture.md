# Architecture

```mermaid
flowchart LR
  S[Camera, recording or simulation] --> C[arena_capture.py<br>one capture loop]
  C --> D[Ball detector or simulated boxes] --> T[shot_tracker.py<br>shots and pots]
  T --> Q[(Waiting calls)]
  C --> W[Warnings: still visible, view cut]
  Q --> O{Operator<br>confirm, correct, reject}
  M[Manual shot] --> L
  O -->|revision checked| L[(Match ledger, one JSON file)]
  L --> R[referee.py<br>replays the ledger]
  R --> K[Operator desk<br>/desk/state]
  R --> P[Public score<br>/desk/public]
  P --> B[Broadcast page in OBS]
  R --> X[Excel export]
```

One process and one lock own the match file. The camera can only add waiting calls. `referee.py` works out the whole score from the ledger each time, so a correction updates everything after it.

## Data contracts

| Item | Fields that matter |
|---|---|
| Position | Fraction of the frame, 0–1, from the top left |
| Time | Seconds from the start of the recording. For live input, seconds since capture started |
| Detection | `class`, `conf`, `bbox`. `conf` is the network's own score, not the chance that a ruling is right |
| Waiting call | `capture_id`, `time`, `pots`, `first`, `rails`, `scratch`, `player`, `origin`, `model` |
| Decided shot | The above, plus `event_id`, `decision` (action, time, revision) and `call` (what the camera first said) |
| Match revision | Grows with every operator change. An action carrying an older revision gets 409 |
| Missing data | `null`. It is shown as something to check, never filled in |

States: *waiting* and *unfinished* (private); *confirmed*, *corrected*, *edited*, *manual* (public); *rejected*, *removed*, *undone* (correction log only).

## Live desk layout

```
+--------------------------------------------------------------+
| SIMULATION banner (only when simulated)                      |
| Match desk                              ● camera status      |
| +----------------------------------------------------------+ |
| | Camera call 1 of 2      NOT PUBLIC YET · time · source   | |
| | Player · result · balls       Score becomes 1–0          | |
| | Why to check it                                          | |
| | Potted (1)(2)(3)...(9)   Shooter [A] [B]                 | |
| | [ Confirm  Enter ]            [ Correct E ] [ Reject X ] | |
| +----------------------------------------------------------+ |
| Balls on the table                                           |
| Score and players      | Shot log            [Undo] [Add]    |
+--------------------------------------------------------------+
```

At phone width the columns stack. The public page has no operator controls.
