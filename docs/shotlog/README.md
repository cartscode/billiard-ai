# Sharks AI Player Recognition and Shot Logger

A small program of its own. It recognises who takes each shot by shirt, and writes a shot log that can be corrected.
It uses the ball detector, tracker, person and posture models of this project, but runs without the desk.

## Start

Set up Python as in the main README, then:

    python run_shotlog.py --practice     a drawn practice table, no camera needed
    python run_shotlog.py                recordings and cameras

Open http://127.0.0.1:5030. Only this computer can reach it.

| Option | Use |
|---|---|
| `--data FOLDER` | Where the log is kept. Choose a folder that OneDrive does not sync. |
| `--videos FOLDER` | Where the recordings are. Default: `videos`. |
| `--players SOURCE` | Registered players: a `profiles.json`, or the running desk such as `http://127.0.0.1:5020`. Read only. |
| `--port NUMBER` | Default 5030. |

## Prepare a match (Setup)

1. **Players.** Two, or four for doubles. A registered name fills in its usual shirt.
2. **Source.** One camera above the table and one that shows the players. One recording that switches views also works.
3. **Shirts.** Press Show the picture. Choose a person, then say who it is. Each shirt needs 24 pictures, about five seconds
   in view. Do the same for the referee and staff with **Not a player**; without it they can be taken for a player.
4. **Start logging.** On a live table, start when the balls are racked.

## During the match

- Each finished shot appears in the log with player, balls, pockets, foul, time and how sure the camera was.
- **To check** holds only what needs a person: an unclear player, somebody out of turn, a ball at the pocket edge, a possible
  wrong first ball. The player suggested "by turn order" is a hint and is never filled in by itself.
- **Correct** changes any shot. Score, racks, turns and statistics are worked out again from the log. **Undo last change** steps back.
- After a rack, logging waits until the camera sees all nine balls again, or you press **Balls are racked**.
- Drag a section by its dots, resize it at its corner, or use the arrow keys (with Shift to resize) on the dots.

## How the player is decided

`shotlog/shirts.py` compares a shirt with the taught pictures. `shotlog/shooter.py` looks at the last 1.6 seconds before the
cue ball moves and names a player only if that shirt has at least 75 % of the aiming evidence in two or more pictures. If not,
the player stays unknown, with the reason. The camera score is not a probability.

Partners in the same shirt cannot be told apart. The log then shows the team and asks for the player.

## What was measured

`python qa/shotlog_shirts.py` uses 560 shirt measurements stored in this repository (`docs/shotlog/shirts.json` has all results):

| Taught | Pictures per answer | Right | Wrong | Left open | Referee taken for a player |
|---|---|---|---|---|---|
| 5 pictures per shirt, referee not taught | 1 | 83.9 % | 1.6 % | 14.5 % | 22.4 % |
| 5 pictures per shirt, referee not taught | 4 | 87.9 % | 0.0 % | 12.1 % | 17.5 % |
| 5 pictures per shirt, referee taught | 1 | 67.4 % | 0.7 % | 31.9 % | 0.0 % |
| 5 pictures per shirt, referee taught | 4 | 62.7 % | 0.0 % | 37.3 % | 0.0 % |
| 24 pictures per shirt, referee not taught | 1 | 95.2 % | 3.1 % | 1.7 % | 98.2 % |
| 24 pictures per shirt, referee not taught | 4 | 99.2 % | 0.0 % | 0.8 % | 100.0 % |
| 24 pictures per shirt, referee taught | 1 | 85.9 % | 1.0 % | 13.1 % | 1.8 % |
| 24 pictures per shirt, referee taught | 4 | 91.0 % | 0.0 % | 9.0 % | 0.0 % |

These are lime and yellow shirts from one recorded match, and only the hue part of the comparison. It is **not** the accuracy of
naming the shooter. That also depends on the posture model, and `results/arena-paired.md` reports it found 41 of 56 aiming
players there, none wrong. Other shirts, other matches, real cameras and doubles have not been measured.

Before relying on it, log one recorded match with a known score sheet and compare.

## For other programs

JSON under `http://127.0.0.1:5030/api/v1`. Changes need the header `X-Shotlog: 1` and a JSON body.

| Request | Answer |
|---|---|
| `GET /matches` · `GET /matches/ID` | All matches · one match with shots, score and statistics |
| `GET /matches/ID/shots?after=REVISION` | `{"changed": false}` until something changed, then all shots |
| `GET /matches/ID/shots.csv` | The log as a table |
| `GET /matches/ID/changes` | Every correction |
| `GET /shots/ID` | What the camera measured, with ball paths |
| `POST /matches/ID/shots` · `PATCH /shots/ID` · `POST /matches/ID/undo` | Add, correct, undo |
| `POST /matches` · `POST /capture` · `POST /capture/stop` | Start a match, start or stop a source |

The logger never writes to the desk's records.

## Limits

- 9-ball only. The camera reports scratches; other fouls and safeties are set by the operator.
- A shot that is running when the camera fails or cuts away is not logged. Add it by hand.
- Cameras are chosen by number (USB, capture card or OBS virtual camera). Network streams are not supported.
- Replay pictures are kept until you delete the `replays` folder.

## Tests

    python -m pytest test_shotlog_players.py test_shotlog_book.py test_shotlog_server.py
    node qa/shotlog_screens.mjs
