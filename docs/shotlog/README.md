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
   Choose who confirms the end of a rack: **Ask me who won** (default) or **Count clear racks by itself**. If the rack has
   already begun, write which balls are on the table. No break is then made up.
2. **Source.** Say what the camera shows:
   - **One camera above the table** (default). People and balls are looked for in the same picture. The camera is opened once.
   - **Table camera and a second player camera.**
   - **One program that switches between views.** People are looked for only while the players are shown.
3. **Shirts.** Press Show the picture. Choose a person, then say who it is. Each shirt needs 24 pictures, about five seconds
   in view. Do it again when the player stands somewhere else, up to four places. No box around a player? Drag over the shirt.
   Do the same for the referee and staff with **Not a player**; without it they can be taken for a player. The line below the
   shirts says if they can be told apart. You can log without it and choose the players yourself.
4. **Start logging.** On a live table, start when the balls are racked. Between two racks, start at least 5 seconds before the
   break, or press **Balls are racked**.

## During the match

- Each finished shot appears in the log with player, balls, pockets, foul, time and how sure the camera was.
- **To check** holds only what needs a person: an unclear player, somebody out of turn, a ball at the pocket edge, a possible
  wrong first ball. The player suggested "by turn order" is a hint and is never filled in by itself.
- **Correct** changes any shot. Score, racks, turns and statistics are worked out again from the log. **Undo last change** steps back.
- Under **Show** choose this rack, the previous one, any other, or all. Save as Excel, CSV or JSON.
- **Recognition details** (under Sections) shows every step from the camera to a name, and switches the layers on the picture.
- If the operator named a shot and the camera had a clear picture, **Learn this shirt** adds it. Nothing is learned by itself.
- Drag a section by its dots, resize it at its corner, or use the arrow keys (with Shift to resize) on the dots.

## Racks

| Stage | What happens |
|---|---|
| Playing | Shots are logged. An empty table alone only asks a question. |
| Did the rack end? | The 9 went down without a foul. Choose who won, say the 9 is not down, or correct the shot. No point is given before that. |
| Waiting for the balls to be racked | Nothing is logged. Balls lying around, even nine of them, do not start a rack. |
| Ready for the break | Nine balls (or eight, one hidden) stood still in a diamond for 3 seconds, or the frame was lifted, or you pressed **Balls are racked**. **Not racked yet** takes it back. |
| Playing | The break is shot 01 of the new rack. Moving only the cue ball before it is not logged. |

- The log shows the new rack from shot 01. Everything before it is kept: shots, score, statistics, shirts and changes.
- If the end was missed and the balls are racked again, the old rack is closed with an open winner, and you are asked. The next
  break is not lost. If the camera missed that too, correct the last shot of the rack: **This shot ended the rack**.
- A correction that moves later shots to another rack shows what will change first.
- A shot number has three forms: in the rack (01), in the match (8) and a fixed ID.
- The break speed is not given. It needs a measured table.

## How the player is decided

`shotlog/shooter.py` looks at the last 3 seconds before the cue ball moves, and the first 0.3 seconds of the stroke. Newer pictures
count more. Two things are evidence:

- **Stroke** (one camera above the table): the person was behind the cue ball, on the line of the stroke. The nearest one counts.
- **Posture**: the trained model saw the person aiming. It was trained on a side camera, so from above it helps little.

The shirt (`shotlog/shirts.py`) then gives the name. A player is named only with at least 75 % of the evidence in two or more
pictures. If posture and stroke point to different players, the shot stays open. Turn order is never used. Every open shot keeps
its reason. The evidence score is not a probability. A player who is outside the picture cannot be named.

Partners in the same shirt cannot be told apart. The log then shows the team and asks for the player.

## What was measured

**From one camera above the table, only drawn pictures were measured. There is no result on a real match yet.**

| Drawn test | Before | Now |
|---|---|---|
| Film with two racks, 8 shots (`qa/shotlog_film.py`) | 0 named, and setting up the balls was logged as the break | 8 named right, right racks |
| 2,700 random strokes, players in view (`qa/shotlog_shooter.py`, 3 seeds) | 0 named | 1,620 of 1,870 right (87 %) |
| Wrong names among all named strokes | none named | 16 of 1,800 (0.9 %) |

"Before" for the strokes was measured on the first 900. The strokes are hard on purpose: missed boxes, people half outside the
picture, bystanders, hidden shooters. They say nothing about how well the person model sees real people from above.

### Shirts from the side camera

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

Before relying on it, log one recorded match with a known score sheet and compare. [Training](training.md) has the tool for it,
and explains when a new model is worth it.

## Checklist for the hall

1. Fix the camera above the table. All six pockets and at least a metre of floor around the table should be in view.
2. Setup, One camera above the table, Show the picture. Is there a box around each player, on all four sides of the table?
3. If not: open Recognition details. It names the first step that fails.
4. Teach both shirts in two places or more, and the referee. Wait for "Ready".
5. Play five test shots from different sides. Compare the names with who really played.
6. Pot a 9, confirm it, rack the balls. "Ready for the break" should appear before the break.
7. Many shots open because nobody was visible? Move the camera higher or add a player camera. A second angle shows players who
   stand outside the picture. It is not required.

## For other programs

JSON under `http://127.0.0.1:5030/api/v1`. Changes need the header `X-Shotlog: 1` and a JSON body.

| Request | Answer |
|---|---|
| `GET /matches` · `GET /matches/ID` | All matches · one match with shots, score and statistics |
| `GET /matches/ID/shots?after=REVISION` | `{"changed": false}` until something changed, then all shots |
| `GET /matches/ID/shots.csv` · `shots.xlsx` · `export.json` | The log as a table, as Excel, or everything as JSON |
| `POST /matches/ID/rack` | `{"action": "close", "winner": 0, "shot": ID}` or `{"action": "reject", "shot": ID}`. Winner is team 0, 1 or `null` |
| `POST /rack` | `{"action": "ready"}`, `not_ready` or `dismiss` |
| `POST /teach/region` · `POST /shots/ID/learn` · `POST /overlays` | Mark a shirt, learn it from a checked shot, switch layers |
| `GET /matches/ID/changes` | Every correction |
| `GET /shots/ID` | What the camera measured, with ball paths |
| `POST /matches/ID/shots` · `PATCH /shots/ID` · `POST /matches/ID/undo` | Add, correct, undo |
| `POST /matches` · `POST /capture` · `POST /capture/stop` | Start a match, start or stop a source |

`POST /capture` takes `"layout"`: `overhead`, `two` or `switched`. A change that moves later shots to another rack is refused with 409
and a `review`; send it again with `"sure": true`. All earlier fields are still there. New per shot: `rack_shot`, `match_shot`,
`expected`, `seen` (by the camera), `confirmed`, `who` (the evidence) and `ends_rack`. New per match: `racks` and `stage`.

Matches from the first version open as before and keep their score. An older version of the program does not understand racks
confirmed here, so keep a copy of the `.db` file if you want to go back.

The logger never writes to the desk's records.

## Limits

- 9-ball only. The camera reports scratches; other fouls and safeties are set by the operator.
- A shot that is running when the camera fails or cuts away is not logged. Add it by hand.
- Cameras are chosen by number (USB, capture card or OBS virtual camera). Network streams are not supported.
- Replay pictures are kept until you delete the `replays` folder.

## Tests

    python -m pytest test_shotlog_players.py test_shotlog_book.py test_shotlog_server.py test_shotlog_recognition.py test_shotlog_racks.py
    node qa/shotlog_screens.mjs
    node qa/shotlog_overhead.mjs
    python qa/shotlog_shooter.py
