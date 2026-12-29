# SBA v1.1 replay training

The first dataset uses a fixed overhead singles recording from 197 to 413.27 seconds of 20260708 Hadley vs Dennis.mp4. The recording runs at 59.94 FPS. The cached analysis contains 6,489 samples at about 30 samples per second. This sampling rate does not measure inference throughput.

The 360 sampled frames and 55 proposed events under runs/sba-v1.1/overhead01 need developer review. Inspect the proposed six-pocket calibration, then check every visible ball and pocket in each accepted frame. Eight entries have crossing and absence evidence, including the 3. Check the 8 at 360.2 seconds for an occlusion or missed entry. A disappearance alone cannot prove a pot. These counts do not measure accuracy.

## Review

Open http://127.0.0.1:5019/sba/ on this PC. To restart the separate desk from the repository root, run the following in PowerShell.

    .\.venv\Scripts\python.exe -c "from App import app; app.run(port=5019)"

Accept saves the original prediction. Save correction records edited labels. Reject excludes the frame. The latest decision controls export. Review history stays in review.sqlite alongside the session folders. Back up this directory locally with the source recordings. Events are evidence for later review and do not train the box detector.

## Build a candidate

Place two more fixed overhead MP4 recordings of distinct matches in videos. Replace the example names, IDs and times with real single-rack intervals. Keep each recording and match in one split. Use a fresh session ID for each interval.

    .\.venv\Scripts\python.exe -m scripts.sba_replay videos/second.mp4 --session overhead02 --match match02 --split val --start 10 --end 200
    .\.venv\Scripts\python.exe -m scripts.sba_replay videos/third.mp4 --session overhead03 --match match03 --split test --start 20 --end 240

Review all three splits before running the following command with a new version name.

    .\.venv\Scripts\python.exe -m scripts.sba_training v001 --train

This exports reviewed YOLO labels and starts a separate CUDA candidate from models/9ball-racks.pt. The minimum export check requires a reviewed positive frame in each split. That minimum does not establish sufficient coverage. Evaluate per-class precision, recall and mAP on independent data, then compare pocket events and false misses against manually reviewed timelines before deployment. No new checkpoint has been trained or deployed.

The rule profile in configs/sba_v1_1.json remains unapproved. Official fouls, push-outs, safeties, turns and rack outcomes need confirmed SBA rules and separate event validation. The replay workflow leaves live scoring, player identification and stance training unchanged.
