# Deployment, recovery and rollback

## Add the public score to the existing stream

Nothing in OBS was changed. When you approve it, on the streaming PC:

1. Run the desk on the same PC as OBS.
2. Add a **Browser** source with `http://127.0.0.1:5020/desk/broadcast?mode=rotate`, 1920 × 1080. Use `mode=auto`, `compare` or `solo` for other layouts.
3. Keep the current score display in its own scene until the new one has been used in a rehearsal.
4. Never choose OBS's own output as the desk's camera.

If the desk stops, only this browser source is affected. How it looks inside OBS is untested.

## Venue network

Closed by default. See [step 4](../step4/README.md) for how to open it, the security checklist and what still needs the venue computer.

## Recovery

| Event | What happens |
|---|---|
| Browser refreshed or closed | Match and waiting calls return |
| Desk stopped or PC restarted | Start it again. Decisions are saved before the page shows them |
| Shot cut off by a stop | Stays as "unfinished" until corrected or rejected |
| Match file briefly locked | The save is tried again, then an error is shown |
| Camera lost | Status shows the error. Decide waiting calls, then score by hand or resume |

**Back up:** stop the desk and copy the record folder. **Restore:** stop the desk and copy it back.

## Move to this version

1. Finish the current match in the old desk.
2. Copy the old `.local\matches` folder. Do not move it.
3. Start this version with `--data` pointing at the folder that holds the copied `matches`.
4. Open an old match and compare the score. Open calls from the old desk stay off the broadcast.

## Go back

The old desk was not changed. Stop this one and start the old one with its own records. Matches made here are not guaranteed to open there, so keep both folders.
