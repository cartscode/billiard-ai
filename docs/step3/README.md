# Step 3: choose the right source

Approved 29 December 2026 as step 3 of audit SHK-AUD-20261229-ab7c199-R2. Built on `bc87fa7`.
No training, no model file changed, no live or network change.

**Status: ready for offline review.** Not tested with a real camera, OBS or a graphics card.

## What changed

| Before | Now |
|---|---|
| Cameras were typed as numbers 0 to 32 | **Find cameras** shows a picture of each one. The operator gives it a name and a job |
| The received picture was never checked | A setup check of about 10 seconds gives green, amber or red lines, each with what to do |
| Speed settings had technical names | **Best, Balanced, Light, Manual** |
| Changing the camera meant going back to setup | **Change source** on the live page. Score and waiting calls stay |

## Rules the server enforces

- A live camera needs a passed check before every start, also after a dropout. The check must be for the same camera and the same speed settings.
- A red source can only be scored by hand.
- During a match only the speed settings can change. How shots are judged stays the same.
- A new source never inherits the old pocket map.
- Recordings may be started without a check. A recording waits for a slow computer, so no shot is lost.

## The limits and where they come from

| Line | Amber | Red | Basis |
|---|---|---|---|
| Overhead view | Seen less than 90% of the time | Never seen | The view check from the first version |
| Table and pockets | Six pockets in 30 to 80% of looks, crooked, or narrower than 55% of the picture | Below 30%, or turned | Table size measured, see below. Percentages chosen |
| Picture size | Narrower than 960 | Not widescreen | Measured, see below |
| Pictures a second | Below 9 | Below 4.5 | Shot test from step 2 |
| Light | Outside the range the 1-or-9 check learned | – | Step 2 |
| Speed | Below 6.25 looks a second | Below 4.5, live only | Shot test from step 2 |

Ten validation stills at size 960, processor only, made smaller on purpose:

| Change | Balls right | Stills with a 1-or-9 doubt |
|---|---:|---:|
| Full size | 69 of 71 | 0 |
| 1280 or 960 wide | 69 of 71 | 0 |
| 640 wide | 69 of 71 | 3 |
| Table at 85% | 68 of 71 | 0 |
| Table at 70% | 69 of 71 | 2, and the view check rejects it |
| Table at 55% | 59 of 71 | 9, and the view check rejects it |

A shrunk still is sharper than a real small camera, so treat these as best cases.

## The settings on this laptop's processor

Real models on one still, repeated with `qa/check_real_still.py`:

| Setting | What it does | Looks a second | Result |
|---|---|---:|---|
| Best | Two ball passes, players | 2.2 | Red, offers Balanced |
| Balanced | One pass at 1280, players | 3.0 | Red, offers Light |
| Light | One pass at 960, no players | 6.4 | Green |

Light leaves players out because their models would take it below 5 looks a second here (estimate from the audit's timings). The shooter then follows turn order. **Detect players** in setup still works.

## Known limits

- **The desk cannot recognise OBS's own output by itself.** The page tells the operator not to choose a picture that already shows score graphics.
- A camera held by another program may not answer, or may not be listed.
- Camera numbers can change after replugging. Check the picture each time.
- Names and venue presets are kept in this browser only.
- The version before this one can show matches made here, but cannot attach a camera to them.
