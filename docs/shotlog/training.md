# Train a better player model

**No training was run for this project's overhead camera.** There are no reviewed pictures from it yet. The model in use is the
original `models/arena-stance.pt`. Side and corner cameras use `models/arena-stance-side.pt`, see [step 6](../step6/README.md). This tool
starts from the original. A promoted model is then used for every camera place, so it is compared with both. This page explains how to find out if training is needed, and how to do it.

The tool is `python -m playertrain COMMAND`. On Windows, use the files in `playertrain\windows`.

## First: is training the right answer?

Measure one match before you train anything:

1. Log a recorded match with the shot logger. Save its export: `http://127.0.0.1:5030/api/v1/matches/ID/export.json`.
2. Watch the same recording and write a truth sheet, a CSV file like this:

   ```
   time,player,observable,rack
   0:12.5,Ana,yes,1
   0:41,Ben,no,1
   ```

   `time` is when the cue ball starts to move (seconds, `3:05` or `1:02:03`). `observable` says if a person can see in the
   picture who plays. Write down every shot, also the ones the camera cannot see. `rack` may be empty for all shots.
3. Compare: `python -m playertrain score --log export.json --truth truth.csv`

| What the result says | What to do |
|---|---|
| Unknown because of the shirt, or two players at once | Teach the shirts again (`calibrate_players.bat`). Do not train. |
| Recognition did not run, or no pictures were checked | Check the source and "What the cameras show" in Setup. Do not train. |
| Most shots are "cannot be seen" | Move the camera or add a player camera. No model can name a person who is not in the picture. |
| Two players in the same shirt | Use different shirts. Training does not help. |
| "Nobody was visible" or "nobody aiming" on many shots where the player is easy to see | **Training is justified.** |

The score judges the camera's first answer, not the operator's corrections. Shots added by hand do not count for it. Two more lines
stand apart from that, and never count as an answer of the camera:

- **Predictions**, right/total for each source (`motion`, `shirt history`, `combined`, `rules only`). These are guesses for shots that
  the camera did not name. The prediction before the operator's answer is judged. An older export does not have it.
- **After the operator**: the log as corrected. This is assisted by a person. It says how good the log is, not how good the camera is.

New racks are judged as they stand in the log. If the clocks differ, use `--offset`. If two real shots are close together, use a smaller `--tolerance`.

### Measure one step at a time

Change one thing, log the same recording again, and run `score` again. Keep every report. Never change two things at once.

| Order | What changes |
|---|---|
| 1. Unchanged baseline | Nothing. This is the number to beat |
| 2. Calibration | Only the shirts are taught again |
| 3. Evidence over time | Also `motion` and `shirt history`: look at their own prediction lines |
| 4. Turn order | Also `rules only` and `combined`: look at their own prediction lines |
| 5. A trained candidate | Only the model changes, with the settings of the best step before |

**So far no training was run and no candidate was compared, because no reviewed pictures exist.**

## What to record

These amounts are a sensible start. They were not measured.

| | Aim for |
|---|---|
| Camera | The real overhead camera, in its real place, with its real settings |
| Matches | At least 6: 4 to train, 1 to choose the best round (val), 1 or more to test. 3 is the minimum the tool accepts |
| People | At least 8 players: tall and short, left- and right-handed, long hair, caps, different builds |
| Shirts | Every colour you use, also colours close to the cloth, and dark shirts |
| Places | Players on all four sides and at every corner, half outside the picture, and leaning over the table |
| Other people | Referee, staff racking the balls, spectators at the edge |
| Light | Every light setting used in the hall |
| Pictures | 150 to 300 per match, spread over the match: people walking, waiting, aiming, shooting, racking |
| Hard moments | A waiting player next to the table, two people close together, someone picking up a ball, an empty table |

Ask the people in the recording, and the owner, for permission. Their approval is stored with `--approved-by`.

One match goes into one split only. Different recordings of the same match have the same people and light, so give them the same
`--match`, also when they come from different cameras. The tool cannot see that a copy with another quality is the same match: that is
up to you. A mirrored or turned copy is not another camera: do not import it as one.

### Views

`import --view` says where the camera is. Without it, and for recordings imported earlier, the view is `overhead`.

| Record this | `--view` |
|---|---|
| Overhead, the original place | `overhead` |
| Overhead from the opposite end | `opposite` |
| From the left side of the table | `side-left` |
| From the right side | `side-right` |
| One program that changes views | `switched` |

Record these moments from every view you want to use. A view that is trained must also be in a test match.

| Moment | What to catch | Tag in the review |
|---|---|---|
| Partial shirts | Only a sleeve, shoulder or back is visible | partial shirt |
| White gloves | A player with a glove, near the cue and near the cue ball | white glove |
| Black shirts | A player in black, and a referee in black in the same picture | black shirt player |
| LED figures | People on LED walls, monitors and posters, and in mirrors | screen figure |
| In front of a screen | A real player walks past the LED wall | player crosses screen |
| Lagging | Both players shoot at once, before the match | lag |
| Active strokes | From getting down to the shot until the ball moves | active stroke |
| Wrong predictions | Moments where the shot logger named or guessed the wrong player | wrong prediction |
| Nothing happening | An empty table, people waiting, breaks | nothing happens |

## Step by step

`setup_training.bat` checks the computer. It shows the install commands and runs them only after a Y.

| Step | Command |
|---|---|
| 1. Register | `prepare_dataset.bat import "D:\Rec\final.mp4" --match final --split train --view overhead --approved-by "Name"` |
| 2. Take pictures | `prepare_dataset.bat extract --match final --every 20` (also `--from 5:00 --to 1:10:00`) |
| 3. First boxes | `prepare_dataset.bat candidates --match final` |
| 4. Check them | `prepare_dataset.bat review`, then open http://127.0.0.1:5035 |
| 4b. Is it enough? | `prepare_dataset.bat inventory` |
| 5. Freeze | `prepare_dataset.bat version v1` |
| 6. See the plan | `train_player_model.bat --data v1` |
| 7. Train | `train_player_model.bat --data v1 --approve --name first` |
| 8. Test | `evaluate_model.bat --model first --data v1` |
| 9. Use | `python -m playertrain promote --model first --approved-by "Name"`, then restart the shot logger |
| 10. Prove | Log the test match again and run `score` again. Only this shows if more shooters are named right |

**Checking boxes.** Box every person you can see. `person`: a player. `partial`: a player who is partly hidden or outside.
`nonplayer`: referee, staff, spectators. `screen`: a figure on an LED wall, monitor or poster, or in a mirror. It is not a person: it
gets no letter, and it is left out of the training labels, so the model learns that it is background. The letters A to D are the players of the match. If you cannot tell whether somebody is
aiming, choose `unclear`: that picture is then not used to train, but still counts in the test. "Verify" needs your name.
Boxes from the models are never used until a person verified them.

**Tags** say what a picture shows. Tick all that fit. The version counts them, so you can see what is still missing. A picture without
any people is useful too: verify it with no boxes and the tag "nothing happens". It teaches the model not to see people there.

**Is it enough?** `inventory` shows the views of every match, how many pictures are verified, and in which split. It says "Ready" when
every split has a match with verified pictures, there are at least 3 such matches and 100 verified pictures to train, and every trained
view is also tested. Otherwise it lists what is missing, and the exit code is 1. These limits are a sensible start. They were not measured.

The letters, the shooter, the tags and the events (break, rack formed and so on) are stored in the version for later use. Training does not
use them: the model learns only *idle*, *aiming* and *staff*. Shirts are taught in the shot logger.

**Training.** It starts from the original model, with a fixed seed, and stops when it no longer improves (at most 60 rounds). An
NVIDIA card with 8 GB uses 8 pictures at once, one with 4 GB uses 4. Without such a card everything works, but training is
very slow. Stop the shot logger while training. If training is interrupted, start again with a new `--name`.

**Test.** The report shows right/total for the original, the model for side cameras and the new model on the same pictures, for all matches, for each one and
for each view. "Screen called player" counts figures on a screen that were taken for a player. It counts people and poses in single pictures. It is **not** the accuracy of naming the shooter. Speeds change with whatever else
the computer is doing. Do not train again and again against the same test match: after a few rounds it is no longer a fair test.

**Use.** `promote` refuses a model that was not tested, that changed after the test, or that finds fewer people or is less often
right about aiming than either model it replaces. If it finds fewer aiming players, more shots can stay unknown, so it asks for
`--accept-fewer-aiming`. It does not compare with an earlier candidate. A test made before the model for side cameras existed has to be repeated.

## Learn from corrections in the shot logger

An operator's correction shows where the camera was wrong. Only corrections that were **approved** in the shot logger are taken, and only
from a recording: a live camera leaves no picture to go back to.

1. Import the recordings of the match, as above. The file name must be the same as in the shot logger.
2. `import_corrections.bat --log "D:\Sharks\shotlog" --match final`. The folder is the one that holds `shotlog.db`. Add
   `--shotlog-match ID` if the shot logger used the same file name for several matches.
3. Check the new pictures with `prepare_dataset.bat review`, then freeze a version.

Each correction gives one picture, 0.3 seconds before the stroke, and the event "cue-ball onset". It gives no box and nothing is verified:
a person still has to look. Running it again adds nothing twice. What was skipped is listed with the reason.

The shot logger is told how far each correction came: "in dataset", "trained" (only if its picture was used in training, so not for a
test match) and "in use". `rollback` does not change that history.

**If a correction is taken back** in the shot logger, `corrections`, `version`, `train --approve` and `promote` notice it. The picture
must then be verified again (its boxes stay), and every version and candidate that contains it is listed. If it had already been in a
dataset, the shot logger shows "check again". `promote` refuses a candidate from such a version, unless you add `--accept-withdrawn`.

If the shot log was moved or cannot be opened, there is a warning and the work goes on: the training files decide. Run
`import_corrections.bat` with the new folder to connect them again.

## Go back

`rollback_model.bat` puts back the model before this one, and the original one after the last. Restart the shot logger. The files in
`models` are never changed. The choice is stored in `.local/shotlog/player_model.json`, with the earlier ones in `history`.

## Where everything is

All in `.local/playertrain`, or the folder given with `--work`. Git ignores it, and the tool refuses a folder that git keeps. Choose a
folder that OneDrive does not sync. Do not send it to anybody: it shows people.

| Path | Content |
|---|---|
| `manifest.json` | The registered recordings |
| `frames`, `labels`, `events.json` | Pictures (the file name ends with the time in milliseconds), boxes, events |
| `corrections.json` | Which correction of the shot logger belongs to which picture. It holds player names |
| `versions/NAME` | Frozen pictures and labels with the hash of every file. A changed file makes the version unusable |
| `candidates/NAME` | Trained weights, and `candidate.json` with settings, data hash, seed and program versions |
| `evaluations`, `scores` | Reports as text and JSON |

One entry of `manifest.json`:

```json
{
 "path": "D:\\Rec\\final.mp4", "sha256": "9f2c...", "fps": 59.94, "width": 1920, "height": 1080, "duration": 5231.4,
 "match": "final", "split": "train", "view": "overhead", "approved_by": "Name", "approved_at": "2027-01-05T10:12:00"
}
```

The video stays where it is. If it moves or changes, `extract` stops.

## Tests

`run_qa.bat`, or `python -m pytest test_playertrain.py`. They use small made-up videos and no neural network.
