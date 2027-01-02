# Sharks AI Player Recognition and Shot Logger

See the [arena checklist](detection-first.md) before a trial, and [step 6](../step6/README.md) for the current models. In Score, the numbered balls follow the log. Camera shows the raw count including the cue ball and the visible pockets. Check a difference against the video before editing. Statistics and Recognition details open under Sections.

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
   - **One camera from the side or a corner.** The same, for a camera that does not look straight down. All six pockets must be
     in view. Only drawn pictures were tested.
   - **Table camera and a second player camera.**
   - **One program that switches between views.** People are looked for only while the players are shown.
3. **Shirts.** Press Show the picture. Choose a person, then say who it is. Each shirt needs 24 pictures, about five seconds
   in view. Do it again when the player stands somewhere else, up to four places. No box around a player? Drag over the shirt.
   Do the same for the referee and staff with **Not a player**; without it they can be taken for a player. The line below the
   shirts says if they can be told apart. You can log without it and choose the players yourself.
   Somebody with dark clothes or white gloves who also handles the balls between two racks is proposed as the referee. One click
   confirms it. If there is no referee, tick **No referee is in view**.
4. **Screens and posters.** People on an LED wall are not real. Mark every screen, poster and mirror: drag a rectangle or click the
   corners, then save. Likely ones are proposed with a dashed line. The areas are kept for this camera and this view. A real player
   who walks in front of a screen is kept. If the camera moved, a warning asks you to check them, and no shirt is learned by itself.
5. **Log: Start logging.** The picture simply goes on: nothing is stopped, opened again or wound back. The next new stroke is the
   first shot. A stroke that was already running is not lost: it waits under **To check**. Pressing twice does nothing more.
   To log a recording from its beginning, press Stop first and then Start logging.

The line under the title shows where the match is: Setup, Check the picture, Lag, Who breaks?, Racking, Ready for the break, Playing,
Who won the rack?, Match complete.

### Start with a lag

Choose **The match opens with: A lag for the break**. The two lag balls are watched and compared, but never logged. The logger only suggests a
winner. You say who won the lag, and then who breaks. **Lag again** and **No lag** are there too. The first break afterwards is rack 1,
shot 01. There is no lag between racks.

## During the match

- Each finished shot appears in the log with player, balls, pockets, foul, time and how sure the camera was.
- **To check** holds only what needs a person: an unclear player, somebody out of turn, a ball at the pocket edge, a possible
  wrong first ball, and strokes that were not logged.
- The player column says how the name is known. A plain name was seen by the camera or confirmed by you. *Predicted: name* was not
  seen: it comes from the turn order, from the shirt that person showed a few seconds earlier, or from where they stood. A
  prediction is never a statistic, never wins a rack, never leads to the next prediction and is never used for training. Confirm it
  with one click. **Unknown** always has a reason.
- **Pause logging** stops the log, not the picture. **Hold the video** stops a recording at this picture.
- **Correct** changes any shot. Score, racks, turns and statistics are worked out again from the log. **Undo last change** steps back.
- Under **Show** choose this rack, the previous one, any other, or all. Save as Excel, CSV or JSON.
- **Recognition details** (under Sections) shows every step from the camera to a name, and switches the layers on the picture.
- When you correct a player, the shirt in that shot is learned at once, but only if the picture really shows that player. The page says
  what was learned, or why not. If the camera looked at the wrong person, use **Mark the shirt in the replay**.
- Other shots with the same shirt are listed after a correction. You choose if they get the same player. One undo takes all back.
- **Correction log** shows every change: what the camera saw, what was predicted, who changed it and why. You can search and filter it, and
  approve or reject each shirt picture for training. Undo also takes the picture out of the training.
- **Check a part again** looks at a part of a recording once more and lists the differences. Nothing changes until you choose it, and
  shots that you corrected yourself stay as they are.
- In the next match the old shirt of a player is offered only if the colour, the camera view and somebody in the picture fit.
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
pictures. If posture and stroke point to different players, the shot stays open. Turn order is never used as evidence. Every open shot
keeps its reason. The evidence score is not a probability. A player who is outside the picture cannot be named.

A sleeve or a shoulder can be enough: small squares of the shirt are compared one by one, and the cloth, marked screens and the part that is
covered by another person are left out. A person who is hidden for up to 4 seconds can still be predicted. After two people crossed,
nothing from before is used. Somebody marked as **Not a player** is followed and left out. If that person wears the colour of a player and
is lost from view, that colour names nobody until you mark the person again.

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

The second version changed how a match is started, difficult pictures and corrections. Compared with the first version on the same drawn input:

| Drawn test | First version | Now |
|---|---|---|
| Start logging after 11.0 s of preview | the film went back to 0.5 s | goes on at 11.6 s, same session |
| Difficult match, 8 shots: a player and the referee in black, a fan in a player's blue marked as not a player, a screen with both players (`test_shotlog_cycles.py`) | 3 named, 0 wrong | 7 named, 0 wrong, the last one predicted right |
| The same, but the referee is lost from view for four seconds | not measured apart | 5 named, 0 wrong |
| Shirt half covered by the table / 80 % / 90 % (`qa/shotlog_partial.py`, one picture) | 33 % / 0 % / 0 % right | 100 % / 100 % / 95 % right, 0 % wrong |
| Shirt covered 65 % or more by the other player | always the wrong name | 92 to 100 % right, 0 % wrong |
| Shirt covered 65 % by a bare arm | always wrong | right. At 80 % a third is right and the rest open |
| 2,700 random strokes, seed 11 | 1,609 of 1,865 right, 9 of 1,785 wrong | the same. Of 915 open shots 51 got a prediction, all right |

The third version names more of the shooters who are in view. On 8,100 other drawn strokes it is right for 94.4 % (before: 86.8 %), with 0.9 %
wrong as before. The difficult match gives the same result. See [step 6](../step6/README.md).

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
4. Teach both shirts in two places or more, and the referee and every fan in a player's colour. Mark every screen. Wait for "Ready".
   Repeat this for each camera position: shirts and areas of another view are not used.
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
| `POST /capture/log` · `/capture/pause` · `/capture/freeze` | Log the running picture (`{}`) · pause the log, hold a recording (`{"on": true}`) |
| `POST /lag` | `{"winner": 0, "breaker": 0}` or `{"again": true}` |
| `POST /areas` · `POST /referee` · `GET /table.jpg` | Areas that do not count · `{"alone": true}`: no referee · the table picture |
| `POST /recheck` | `{"start": 60, "end": 90}`, then `{"keys": [...]}`, or `{"close": true}` |
| `POST /matches/ID/left-out` | `{"id": ID, "log": true}`: log a stroke that was left out |
| `POST /shots/ID/similar` · `/shots/ID/learn/region` · `POST /jerseys` | Same player for more shots · a shirt marked in the replay · use an earlier shirt |
| `GET /corrections?match=ID` | The correction log. Filters: `text`, `rack`, `player`, `reason`, `camera`, `training` |
| `POST /samples/UID` | `{"state": "approved"}`, `rejected` or `waiting` |
| `GET /matches/ID/changes` | Every correction |
| `GET /shots/ID` | What the camera measured, with ball paths |
| `POST /matches/ID/shots` · `PATCH /shots/ID` · `POST /matches/ID/undo` | Add, correct, undo |
| `POST /matches` · `POST /capture` · `POST /capture/stop` | Start a match, start or stop a source |

`POST /capture` takes `"layout"`: `overhead`, `angled`, `two` or `switched`. While something runs it goes on with the same source; another
source needs `"switch": true`, and only the changed camera is opened. A change that moves later shots to another rack is refused with 409
and a `review`; send it again with `"sure": true`. All earlier fields are still there. New per shot: `rack_shot`, `match_shot`,
`expected`, `seen` (by the camera), `confirmed`, `who` (the evidence) and `ends_rack`. New per match: `racks` and `stage`.
The second version adds `status`, `predicted` and `predicted_first` per shot, and `opening`, `left_out`, `next_sure` and `next_why` per match.
CSV and Excel have five more columns at the end: Player status, Seen by camera, Expected by rules, Predicted, Predicted from.
The header `X-Operator` (percent-encoded) and the field `reason` go into the correction log.

### Updating and going back

Matches from the first version open as before and keep their score. The first start of this version adds the new tables to the log and
keeps a copy of the old one next to it: `shotlog.version-1.db`. To go back:

1. Close the logger.
2. Check out the earlier version, for example `git switch --detach 07dcb08`.
3. In the data folder, move `shotlog.db` and any `shotlog.db-wal` and `shotlog.db-shm` to another place. Do not delete them: they hold
   everything logged since the update.
4. Copy `shotlog.version-1.db` to `shotlog.db`, then start.

`zones.json` (areas) and `jerseys.json` (earlier shirts) are new files. The earlier version ignores them. No model was changed.

The logger never writes to the desk's records.

## Limits

- 9-ball only. The camera reports scratches; other fouls and safeties are set by the operator.
- A shot that is running when the camera fails or cuts away waits under **To check**. If too little was seen of it, add it by hand.
- Two people in the same colour cannot be told apart by the shirt, for example a player and a referee in black.
- Signs of a referee are only a proposal. Unmarked staff or fans in a player's colour can still be taken for that player.
- Shirts under real coloured or changing light, real LED walls and a real corner camera were not measured.
- Cameras are chosen by number (USB, capture card or OBS virtual camera). Network streams are not supported.
- Replay pictures are kept until you delete the `replays` folder.

## Tests

    python -m pytest test_shotlog_players.py test_shotlog_book.py test_shotlog_server.py test_shotlog_recognition.py test_shotlog_racks.py
    python -m pytest test_shotlog_continuity.py test_shotlog_hard.py test_shotlog_learn.py test_shotlog_cycles.py
    node qa/shotlog_screens.mjs
    node qa/shotlog_overhead.mjs
    node qa/shotlog_continue.mjs
    python qa/shotlog_shooter.py
    python qa/shotlog_partial.py

`test_shotlog_cycles.py` plays three whole matches: a normal one with a lag, a difficult one, and one with a camera failure, a restart between
two racks and another angle. With `-rP` it prints what the camera did alone, apart from what the operator added.
