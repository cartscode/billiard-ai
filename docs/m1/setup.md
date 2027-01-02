# Setup

Run from the `sharks-desk` folder. These commands use the Python environment that already exists in `billiard-ai`.

**Practice with simulated matches**

```powershell
& "..\..\..\billiard-ai\.venv\Scripts\python.exe" run_desk.py --simulation
```

**Real records** (use a folder that OneDrive does not sync)

```powershell
& "..\..\..\billiard-ai\.venv\Scripts\python.exe" run_desk.py --data "$env:USERPROFILE\sharks-matches"
```

Open `http://127.0.0.1:5020/`. The public score is `http://127.0.0.1:5020/desk/broadcast?mode=rotate`.

- **Stop:** press Ctrl+C in that window. **Restart:** run the same command. The match and waiting calls return.
- Ports 5000 and 5015 are refused, because the current desk uses them.
- A second desk on the same record folder is refused.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--port` | 5020 | Local port |
| `--simulation` | off | Simulated sources only, in a separate `simulation` folder |
| `--data` | `.local` here | Folder for match records |

Venue presets are saved in the browser. Viewer links and passwords are never exported.
Clip recording: Match setup, Detection settings, **Local shot clips**. It is off by default. Delete clips by hand.

## Versions found on this laptop

Python 3.12.10, Flask 3.1.3, NumPy 2.5.5, opencv-python 4.13.0.92, Pillow 13.0.0, ultralytics 8.4.253, torch 2.9.1+cu128 (blocked by Windows policy). `openpyxl` is not installed. Tests used pytest 9.2 from a temporary folder.

## Model files (unchanged in Milestone 1)

Later defaults: `9ball-light.pt` with `yellow-light.pt`, see [step 5](../step5/README.md), then `9ball-hall.pt` with `yellow-hall.pt`, see
[step 6](../step6/README.md).

| File | SHA-256 starts | Used for |
|---|---|---|
| `9ball-full60.pt` | `60badfd3599d908c` | Balls, cue ball, pockets (default) |
| `yellow.pt` | `04c4ef6619e94c5c` | 1 or 9 check |
| `arena-stance.pt` | `9fda1edf2c7242c3` | Aiming pose hint |
| `arena-players.pt`, `arena-shirts.npz`, `jerseys.npz` | `e55732274ca6a1cc` (first file) | Player hints |
| `9ball.pt`, `9ball-racks.pt`, `9ball-reviewed.pt`, `arena-crops.pt`, `arena-joint.pt` | Kept | Older or optional. Not used by default |

## Tests

```powershell
python -m pytest (Get-ChildItem test_*.py).Name
```

This needs pytest, openpyxl and a working PyTorch. `test_detector.py` and `test_repeat_players.py` load real networks.
`qa/compare.py`, `qa/slow_input.py` and `qa/http_check.py` need none.
