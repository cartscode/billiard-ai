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

Enter the primary jersey color and optional secondary color (trim or sleeves). Use **Setup → Shirts**
to select the mode. The selection persists in the current data folder.

- **Manual** lets you choose who to teach. Uniform-based referee filtering is off.
- **Semi-automatic** is the default. Select each player's box and name once, then keep the shirt visible
  until 24 usable samples are collected. Select again if the person leaves before training finishes.
- **Fully automatic** collects up to 24 samples per player after repeated clear, unambiguous color matches.
  It skips overlapping people. Check the results before relying on them.

Both automatic modes look for a dark torso with a compact white patch near the edge of the person box
across several images. Purple means excluded as a possible official. This is a visual clue and may miss
hidden gloves or mistake white trim for gloves. Override a box in preview. Percentages are evidence scores.
For eligible player corrections, learning is selected by default in these modes. Choose **Save only**
or clear the learning checkbox if the sample is wrong. Undoing a shot edit does not undo shirt training.

The local **jerseys.json** file holds color measurements by player ID (or name), uniform and camera layout.
Keep these fields consistent to reuse samples. **Forget** clears the corresponding saved uniform for that
layout. Identical grouped uniforms are not stored as individual profiles. Each data folder is independent.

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

## Conflicting shirts and pocket falls

The overhead tracker merges substantially overlapping boxes and looks for a broad patch of the registered
jersey color away from the extended arm. In singles, the expected player stays active even after
the tracking box disappears. A single aiming person can receive a **[turn order]** label.
If no turn is known, a recent locked aiming player can be remembered for up to ten seconds.
Correcting an earlier result recalculates later unconfirmed turn guesses. Verify the replay
before using **Save and learn this shirt**.

**Auto-decide** also awards clear 9-ball wins while this tab is open for the current match,
including pending wins in confirmation mode. An unresolved foul, unclear 9, or unknown winner
still needs review. **Undo last change** returns an automatically awarded point to manual review.
Turning Auto-decide off leaves the match's original rack confirmation setting in effect.

Under **Setup → Shirts → Samples**, the bars show the main colors in each stored measurement.
**Isolate** removes a sample from recognition without deleting it. **Restore** returns it.
On loading a profile the logger also isolates a limited number of strong outliers that match another
uniform, keeping at least five active samples. The stored samples are color measurements, not photos.

**Pocket watch** follows balls that moved and stopped within 1.5 ball diameters of a pocket.
Playback continues while the five-second clock runs from the end of motion. A close ball missing for
five consecutive clear frames, starting within the window, updates the original shot. The player is
preserved. A delayed cue ball is a scratch and a delayed 9 follows the usual rack confirmation setting.
Late falls or uncertain visibility require **Count pot**, **Count scratch** or **Keep result** in
**To check**, even with Auto-decide enabled. Monitoring stops at the next stroke or source change.
As with other camera decisions, a prolonged detection error can resemble a fall. Use **Undo last change**
or **Correct** if required.

## Safety play and shooting lines

**Auto safety** starts on. **Shooting lines** starts off. Both controls are above Live view.
Lines appear after every measured shot and disappear when the next shot starts. Green shows a clear
center line, orange a long shot, red a blocked path, yellow the lowest remaining ball and red rings
the blockers. Blue lines show possible direct pots. White dashed circles show where the center of
the cue ball would need to be at contact. These are geometric estimates without spin or banks.
The analysis requires six calibrated pockets, the cue ball and the remaining object balls in view.

The calculation assumes a 2:1 pool table and 2.25 inch balls on a 100 inch playing length.
Distance is a percentage of table length. Full obstruction adds 60 points, partial obstruction 30,
opposite short rails 25, distance of at least 70% adds 20, no direct pot adds 20, and cue ball near
a rail adds 10. An easy pot subtracts 40. The score describes difficulty, not a probability of intent.

On non-scoring shots other than breaks, fouls or suspected no-contact strokes, 60 or more is a safety,
35–59 goes to **To check**, and lower scores are misses. **Auto-decide** uses 45 as the threshold in
the review range. **Mark safety** and **Mark miss** adjust future scores for matching combinations of
features across matches in the same database. Automatic decisions do not train the model.
**Undo last change** also reverses the example. Old recordings without saved analysis are not rescored.

Safety success uses the proportion of measured attempts scoring at least 60. Escapes count opposing
replies without fouls or outstanding checks. Re-safeties are escapes with another safety. Forced fouls
count an opponent foul on the next shot of the same rack. These are outcome measures, not proof of intent.

## During the match

In **Live view**, **Auto** checks the cue path, shooting posture, possible pickup and rack geometry.
After a foul it expects ball placement. A skipped placement leaves the score, turn and shot count alone.
Even without a recorded foul, disappearance near a player and reappearance elsewhere can indicate pickup.
The tracker checks for skin or white-glove colors close to the cue ball and a narrow line approaching it.
These are visual clues, not a hand or cue identification model. Very soft shots and quick adjustments can look alike.

- **Ball in hand** and **Racking** pause scoring until **Auto** or **Ready to shoot** is selected.
  Video continues. Switching modes discards the movement in progress, so resume before the strike.
- **Ready to shoot** accepts the next detected shot without the placement check, then returns to Auto.
- **To check** holds uncertain movements outside the score, shot count, turn and statistics. Use **Replay**,
  then **Ball placement** to dismiss a movement or **Valid shot** to insert it at its original time.
  Check possible no-contact fouls separately. Placement does not declare a foul.
- **False shot** removes an already logged camera event. Both placement decisions and false shots supply
  examples for similar short, unaimed movements across matches in the same data folder. The logger compares
  the latest 200 decisions. **Undo last change** reverses a decision. **Reset placement examples** in
  Shot log stops using prior examples without deleting match history. Use **Add a shot** for a missed stroke.

- Each finished shot appears in the log with player, balls, pockets, foul, time and how sure the camera was.
- **To check** holds only what needs a person: an unclear player, somebody out of turn, a ball at the pocket edge, a possible
  wrong first ball. **Likely** shows a provisional shooter and the reason. Confirm the name to count the shot in player statistics.
  In singles a legal pot, including on the break, keeps the same player. A dry break, miss, safety or foul passes the turn.
  Correcting an earlier shot recalculates later estimates. Doubles follows the selected rotation.
- **Correct** changes any shot. Score, racks, turns and statistics are worked out again from the log. **Undo last change** steps back.
- Under **Show** choose this rack, the previous one, any other, or all. Save as Excel, CSV or JSON.
- **Recognition details** (under Sections) shows every step from the camera to a name, and switches the layers on the picture.
- When a usable shirt sample exists, tick **Learn this shirt when I choose a player** before confirming, or select
  **Correct → Save and learn this shirt**. Only do this if the pictured shirt belongs to that player.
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

Three consecutive clear shirt readings of at least 90% lock the name on a tracked person.
The lock resets when the turn or rack changes or tracking is interrupted.
In singles the expected player keeps the turn even when only the opponent appears on
camera. The shot log labels inferred assignments **Turn order**. A legal pot keeps the
same shooter. A miss, safety or foul passes play to the opponent. Rack completion
uses the match break rule. No jersey score overrides a known turn. A manual shot
correction recalculates later turns until the next manually confirmed shooter.
Auto-decide reviews remain adjustable. Turn-order guesses never train shirts.
When there is no expected shooter and the camera cannot decide, check the shot manually.

In the overhead view, the logger looks for a dark uniform, white gloves and movement
over a tight group of balls during rack preparation. It remembers referee shirt samples
in memory for this match session. Aiming and clear player jerseys protect against mistaken
referee labels. Use **Not a player** to correct an ambiguous track. The referee can
provide pickup evidence for a no-contact foul without being credited with a shot.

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

## No-contact fouls

After a clear stroke with only cue-ball movement, the logger watches for a pickup
for up to 30 seconds or until the next stroke. A hand or a person must cover the
cue ball as it disappears. It must then reappear elsewhere or stay missing for
at least 1.2 seconds with the area clear. The logger changes the original shot
to **No ball hit** and keeps its shooter, whoever retrieved the ball. Check any
uncertain shooter in **To check**. Use **Undo last change** or **Correct** if
the camera missed a thin contact. Previously reviewed shots stay unchanged.

## Tests

    python -m pytest test_shotlog_players.py test_shotlog_book.py test_shotlog_server.py test_shotlog_recognition.py test_shotlog_racks.py test_shotlog_pickup.py
    node qa/shotlog_screens.mjs
    node qa/shotlog_overhead.mjs
    python qa/shotlog_shooter.py
