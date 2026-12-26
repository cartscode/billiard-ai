# Sharks match desk configuration audit

Snapshot on 26 December 2026 around 23:04–23:06 local time. Read-only checks of the two running desks, project source, recording metadata and GPU. No feed, match or setting was changed. Values below distinguish measured output from code defaults. No viewer credentials are included.

## Changes staged after the measurement

The separate test desk on port 5016 uses a pre-match jersey scan, explicit player review and operator confirmation. The confirmed roster stays locked. Jersey detection can still suggest the current shooter. The referee's remaining-ball list filters future ball observations, trajectories and labels. Shot details now include player ID, jersey, side, score after the shot, next player and ball in hand. The measured rates below belong to port 5015 before this update.

## What was running during the measurement

| Item | Observed |
| --- | --- |
| Current desk | Port 5015, tracking, playing, two players, race to 13 |
| Match source | 20260708 Hadley vs Dennis.mp4, single recording, 1920 × 1080, 59.940 FPS |
| Recorded match settings | Triangle start enabled, auto assignment on, automatic opener on, break start enabled |
| Live overlay state | Balls, players and pockets on. Clean mode, confidence and paths off |
| Training worker | Idle |
| GPU | NVIDIA GeForce RTX 4060 Laptop, 8188 MiB total, 3552 MiB used, 56% device utilization at one sample |
| Other desk | Port 5013, old server still tracking. Both Python processes appeared on the GPU. Both desks use the same match storage |

The current desk delivered 202 distinct frame publications over 20.049 seconds from first to last frame, or 201 intervals / 20.049 = 10.03 FPS. The source clock advanced 20.2 seconds. Output intervals were 81 ms median, 122 ms at the 95th percentile and 162 ms maximum, including the MJPEG polling interval. This measures output cadence, not neural network latency. Each sampled recording frame runs ball inference, with stance inference on alternate frames. The 59.94 FPS file therefore contributes about one in six frames to ball detection and one in twelve to player detection.

The old desk on 5013 reported 9 additional frames over roughly 10 seconds, all side view and zero additional ball analyses. Its session totals at the second sample were 6,608 frames, 6,038 side, 564 overhead, 6 unclear, 500 analyzed, 497 with cue and 487 with six pockets. This sample does not measure overhead throughput. The last published view was side. No cause for the low rate was established. Do not combine the two desks' counters or operate the same match from both.

## Capture and display

| Setting | Value or behavior |
| --- | --- |
| Recording | Lower of 10 FPS and slowest input FPS. One or two recordings. Three FFmpeg decoder threads per clip. Uses source timestamps and a requested start offset |
| Recording player inference | Every other processed frame, about 5 FPS here. Every frame during jersey scans |
| Live USB camera | Latest fresh frames, no fixed 10 FPS sleep. Two-camera arrival-time tolerance 150 ms, maximum frame age 500 ms. Wait 20 ms if no pair, timeout after 10 seconds |
| VDO.Ninja | Browser requests every >125 ms on a 65 ms timer, nominally 7.7 requests/s. Preview only >1.5 seconds between requests. Background scheduling, transport and GPU affect delivery |
| Browser conversion | Downscale to maximum width 1920, preserve aspect, JPEG quality 90%, server accepts up to 3,000,000 bytes per frame. Missing-frame timeout 25 seconds |
| Switched feed | VDO or diagnostic mode checks angle. Stable overhead required for balls. Side view used for players. Unknown view pauses ball analysis. Single recordings assume fixed framing |
| Angle gate | Analyze at 160 × 90 grayscale. Minimum center brightness 55, minimum center-to-outer contrast 18. Top wing ratios >0.72 and <1.35, side both <0.70. Require three consecutive top frames. Reset on cut or gap >0.55 s |
| Diagnostics | 100 processed frames per angle check. Jersey scan stops after 35 frames |
| Published view | 960 × 540 single or 1920 × 540 paired. Program checks for a new image every 40 ms, which cannot generate new detections |
| User interface | Desk state every 650 ms, broadcast state every 750 ms, player rotation every 9 s, training status every 8 s |

## Inference defaults

| Function | Configuration |
| --- | --- |
| Balls and pockets | models/9ball-full60.pt unless BILLIARD_WEIGHTS overrides it. CUDA device 0 if available, otherwise CPU |
| Default inference | Two passes per frame at image sizes 960 and 1280. Confidence 0.45. Merge overlaps, one detection per ball ID and at most six pockets |
| Yellow stripe | models/yellow.pt reclassifies 1 vs 9. For unrecognized custom weights the default is single size 960, confidence 0.35, no stripe model |
| Stance | models/arena-stance.pt at 640. Live adds yolo26n.pt for person class 0 at 640, confidence 0.40 |
| Recorded shirts | models/jerseys.npz for lime, yellow and other. Minimum jersey score 0.70, aim ≥0.50, unique aiming candidate |
| Live shirts | Color sampling of shirt region. Blue, gray, black, white, red, orange, yellow, lime, green, purple, pink or unknown. Minimum vote 0.65, at least two samples, aim >0.50 and unique candidate |
| Person tracks | Six-frame history. Reset gap >0.5 s, association window 0.36 s, minimum box IoU 0.18, smooth shirt observations under 0.9 s and aim over last three |
| Shooter evidence | At least two agreeing nonempty votes in previous 1.6 s, using 3 s history. Manual selection and turn-order constraints apply |

These are source defaults. The server does not expose the loaded model path or individual inference timings. A confidence threshold is not a measurement of accuracy.

## Automatic start and identification

- New-match assignment preference is stored in the browser. The active match has its own switch. Turning it off prevents jersey-based reassignment and retains the referee turn order. Explicit operator choices remain available.
- Before the first shot, automatic jersey matching uses tracks with at least three samples, at least three observations and a 45 s lookback. Duplicate colors and ambiguous profiles do not trigger a unique ID match.
- Rack preparation needs at least four numbered detections tightly clustered in the expected area, with two consecutive bright rim observations. Median center must be within 24–76% of frame width and 39–61% of height. Maximum normalized cluster radius 0.067.
- Start needs three clear frames and at least seven numbered balls, with horizontal spread >0.031 frame widths. Counters reset after a 0.65 s gap, arming resets after 12 s without a qualifying cluster or center movement >0.035. Use Start now if the triangle is already gone.
- The tracker separately uses at least seven balls, visible 9 and spread below 0.12 to recognize a stationary rack.

## Shot tracking and rules

| Parameter | Value |
| --- | --- |
| Geometry | 16:9 aspect. Distances normalized by frame width |
| Tracker confidence | 0.35 after detector filtering. Does not restore detections discarded at 0.45 |
| Start | Cue speed >0.08 frame widths/s for two consecutive samples. Velocity window 0.3 s |
| End | Visible balls below 0.015 widths/s for 1.0 s with missing-ball checks resolved |
| Disappearance | At least five missed samples and at least 0.7 s absent |
| Pocket test | Last location or projection 50, 100 or 150 ms ahead within 0.035 frame widths of a pocket. Missing away from pockets does not automatically mean potted |
| Contact and rails | First moved ball is an estimate. Rail reversals near the boundaries use a 0.045 margin. Incomplete observations can leave rails unknown |
| Persistence | Save on detected start. Matching finish scores once. Unresolved starts remain unconfirmed without scoring. Manual review can resolve the latest unconfirmed event |
| Log and export | Shot number, rack, shooter, ID, time, decision, lowest ball, first contact, rails, pots, result, foul, respot, review, source and timing fields. Excel includes six sheets |

The local Sharks rules engine plays to 13 racks, winner breaks, singles or Scotch doubles. It checks lowest-ball contact, four rails on a dry break, a rail after contact on a dry normal shot, scratches, no contact and other fouls. Fouls give ball in hand. Three consecutive team fouls lose the rack. A push-out is available immediately after a legal break with a play/pass decision. A legal 9 wins, including a golden break. A 9 on a foul or push-out is respotted. Push-outs are logged but excluded from ordinary shot statistics. Estimated or missing evidence requires operator review. These are the implemented house rules, not an independent certification of official tournament compliance.

## Training and storage

- Dashboard launches one local 30-epoch stance candidate from arena-stance.pt per training action. Defaults are 640 input, learning rate 0.00005, 10 frozen layers, batch 8, AdamW, seed 73, GPU 0, zero data workers and one warmup epoch. Allowed learning rate 0.00001–0.0003, freeze 0–12, image size 640 or 800. Evaluation uses 640. Training is blocked during active capture.
- Local, OpenAI and Claude settings assistance options. API model defaults are gpt-4.1-mini and claude-sonnet-4-6, overridable through OPENAI_MODEL and ANTHROPIC_MODEL. Provider choice in an individual browser tab was not measured. No cloud training job was launched.
- Local data under .local/matches, saved viewer setting under .local/vdo.json and experimental checkpoints under runs. Portraits accept JPEG, PNG and WebP up to 8 MB and 24 megapixels, resized to fit 900 × 1100.
- Desk controls change sources, start offset, roster, shot decisions, assignment, automatic start, labels and training settings. Detection rates, view gates and shot thresholds are code settings.

## Implementation references

[Desk UI](../arena.html) · [Capture](../arena_capture.py) · [Desk service](../matchdesk.py) · [Ball inference](../scripts/detector.py) · [Tracker](../scripts/shot_tracker.py) · [Player tracking](../scripts/player_tracks.py) · [Angle logic](../scripts/view_check.py) · [Rack logic](../scripts/rack_watch.py) · [Scoring](../referee.py) · [Training](../scripts/stance_ft/cycle.py) · [Broadcast](../broadcast.html)
