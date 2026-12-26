import json
import os
import shutil
import sys
import time
from pathlib import Path

import cv2

repo = Path.cwd()
root = Path(os.getenv("STANCE_ROOT","runs/arena_ft")).resolve()
cycle = root / ("cycle" + sys.argv[1])
arena = "--arena" in sys.argv
qa = cycle / ("arena" if arena else "overhead")
for folder in ["scripts", "models", "videos"]:
    (qa / folder).mkdir(parents=True, exist_ok=True)
for f in [
    "App.py",
    "matchdesk.py",
    "referee.py",
    "arena.html",
    "ai_stats.py",
    "dashboard.html",
    "scripts/run_tracker.py",
    "scripts/detector.py",
    "scripts/yellow.py",
    "scripts/shot_tracker.py",
    "models/9ball-full60.pt",
    "models/yellow.pt",
]:
    shutil.copyfile(repo / f, qa / f)
shutil.copyfile(cycle / "weights/best.pt", qa / "models/arena-stance.pt")
cap = cv2.VideoCapture(
    str(
        repo
        / "videos"
        / ("2026-12-23 20-50-30.mp4" if arena else "20260708 Hadley vs Dennis.mp4")
    )
)
cap.set(1, 132600 - 299 if arena else round(197 * cap.get(5)))
w = cv2.VideoWriter(
    str(qa / "videos/sample.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10, (1920, 1080)
)
assert w.isOpened()
for i in range(50 if arena else 100):
    for _ in range(6):
        assert cap.grab()
    ok, f = cap.retrieve()
    assert ok
    w.write(f)
w.release()
cap.release()
os.chdir(qa)
sys.path.insert(0, str(qa))
os.environ["BILLIARD_ENABLE_GEMINI"] = "0"
os.environ.pop("BILLIARD_WEIGHTS", None)
import App

c = App.app.test_client()
assert b"9-Ball Stats" in c.get("/").data
assert not c.get("/api/status").json["problem"]
assert c.get("/api/videos").json == ["sample.mp4"]
assert c.post("/api/start", json={"name": "sample.mp4"}).json["ok"]
assert c.post("/api/control", json={"player": "P2"}).json["ok"]
frames = set()
import numpy as np

try:
    deadline = time.monotonic() + 90
    while App.tracker.poll() is None:
        assert time.monotonic() < deadline
        with c.get("/frame.jpg") as res:
            if res.status_code == 200:
                assert cv2.imdecode(np.frombuffer(res.data, np.uint8), 1).shape == (
                    540,
                    960,
                    3,
                )
                frames.add(hash(res.data))
        time.sleep(0.25)
    assert App.tracker.returncode == 0
finally:
    if App.tracker.poll() is None:
        App.tracker.terminate()
d = c.get("/api/state").json
report = {
    "frames_sampled": len(frames),
    "player": d["live"]["player"],
    "stats": d["stats"],
    "shots": [(x["start"], x.get("end"), x.get("potted")) for x in d["shots"]],
}
print(report)
(cycle / ("arena.json" if arena else "qa.json")).write_text(
    json.dumps(report, indent=2)
)
assert len(frames) > 5 and d["live"]["player"] == "P2"
if not arena:
    assert d["stats"]["P2"]["shots"] == 1 and d["stats"]["P2"]["balls_potted"] == 1
