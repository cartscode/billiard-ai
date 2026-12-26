"""Run from the repo root: python scripts/run_tracker.py  (control it at http://127.0.0.1:5000, Ctrl+C to stop)"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2
import numpy as np
import requests
from ultralytics import YOLO
from detector import Detector
from shot_tracker import ShotTracker

START_MINUTE, TARGET_FPS = 0, 10
if len(sys.argv) > 1:          # the dashboard passes the uploaded file
    video = Path(sys.argv[1])
else:
    video = next(p for p in Path("videos").iterdir() if p.suffix.lower() in (".mp4", ".mkv", ".mov", ".avi"))
cloud = os.getenv("BILLIARD_ENABLE_GEMINI") == "1" and bool(os.getenv("GEMINI_API_KEY"))
model = Detector()
stance = YOLO(str(Path(__file__).resolve().parents[1] / "models/arena-stance.pt"))
cap = cv2.VideoCapture(str(video))
if not cap.isOpened():
    raise SystemExit(f"Cannot open {video}")
fps = cap.get(cv2.CAP_PROP_FPS) or 30
step = max(1, round(fps / TARGET_FPS))
i = int(START_MINUTE * 60 * fps)
cap.set(cv2.CAP_PROP_POS_FRAMES, i)
API = "http://127.0.0.1:5000/api/ai-stats"
SESSION = str(int(time.time()))
pool = ThreadPoolExecutor(max_workers=1)   # one Gemini call at a time, in order
frames = {}


def jpg(img):
    return cv2.imencode(".jpg", cv2.resize(img, (1280, 720)), [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


def table_coords(shot):
    """Homography from the 4 corner pockets to a 200 x 100 table."""
    if len(tracker.pockets) < 4:
        return {}
    pk = np.float32(tracker.pockets)
    s, d = pk.sum(1), pk[:, 0] - pk[:, 1]
    src = np.float32([pk[s.argmin()], pk[d.argmax()], pk[s.argmax()], pk[d.argmin()]])
    M = cv2.getPerspectiveTransform(src, np.float32([[0, 0], [200, 0], [200, 100], [0, 100]]))
    def warp(x, y):
        p = cv2.perspectiveTransform(np.float32([[[x, y * 9 / 16]]]), M)[0][0]
        return [round(float(p[0]), 1), round(float(p[1]), 1)]
    return {k: {n: warp(*v) for n, v in shot[k].items()} for k in ("before", "after")} | {
        "paths": {n: [[t, *warp(x, y)] for t, x, y in p] for n, p in shot["paths"].items()}}


def post(files, data):
    try:
        requests.post(API, files=files, data=data, timeout=60).raise_for_status()
    except requests.RequestException as e:
        print("AI stats skipped:", e)


def on_shot_end(shot):
    telemetry = {**shot, "session": SESSION, "table": table_coords(shot)}
    pool.submit(post, {"before": frames["before"], "after": frames["after"]},
                {"telemetry": json.dumps(telemetry)})


tracker, control, stamp = ShotTracker(on_shot_end=on_shot_end if cloud else None), Path("control.json"), 0
tracker.save()
clock = float("-inf")   # maps video time to real time

while cap.grab():
    i += 1
    if i % step:
        continue
    ok, frame = cap.retrieve()
    if not ok:
        break
    t = i / fps
    if control.exists() and control.stat().st_mtime != stamp:   # written by Flask
        stamp = control.stat().st_mtime
        try:
            c = json.loads(control.read_text())
            tracker.player = c.get("player", tracker.player)
            if c.get("new_rack"):
                tracker.start_rack(t)
        except (OSError, ValueError):
            stamp = 0
    r = model.predict(frame)
    dets = [{"class": model.names[int(k)], "bbox": b, "conf": c}
            for b, c, k in zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())]
    if cloud:
        frames["after"] = jpg(frame)
        if not tracker.shot and not tracker.fast:
            frames["before"] = frames["after"]
    for e in tracker.update(dets, t):
        print(e)
    s = stance.predict(frame, device=model.device, verbose=False)[0]
    view = cv2.resize(s.plot(img=r.plot(line_width=2, conf=False), line_width=2), (960, 540))
    try:
        Path("latest.tmp").write_bytes(cv2.imencode(".jpg", view)[1].tobytes())
        os.replace("latest.tmp", "latest.jpg")   # picture shown on the dashboard
    except PermissionError:
        pass   # file busy, the next frame will update it
    clock = max(clock, time.perf_counter() - t)   # don't rush to catch up after a slow frame
    time.sleep(max(0, clock + t - time.perf_counter()))

cap.release()
tracker.save()
pool.shutdown(wait=True)