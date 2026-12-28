import json
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from flask import Flask, jsonify, request, send_file, send_from_directory
from ai_stats import bp as ai_stats_bp
import matchdesk
import simulation
from matchdesk import bp as desk_bp

ROOT = Path(__file__).resolve().parent
app = Flask(__name__)
app.register_blueprint(ai_stats_bp)
app.register_blueprint(desk_bp)


@app.before_request
def local_only():
    """Another website open in this browser must not read the desk or change the score."""
    host = request.host.rsplit(":", 1)[0]
    origin = request.headers.get("Origin")
    if host not in ("127.0.0.1", "localhost") or origin not in (None, request.host_url.rstrip("/")):
        return jsonify(error="This desk only answers its own pages on this computer"), 403


tracker = None   # the running run_tracker.py process


VIDEO_TYPES = (".mp4", ".mkv", ".mov", ".avi")


def detector_status():
    missing = [name for name in ("cv2", "torch", "ultralytics", "requests") if find_spec(name) is None]
    if missing:
        return "Detector setup pending. Missing packages: " + ", ".join(missing)
    reviewed = ROOT / "models/9ball-full60.pt"
    weights = ROOT / (os.getenv("BILLIARD_WEIGHTS") or reviewed)
    if not weights.is_file():
        return "Detector weights missing."
    paired = (reviewed.resolve(), (ROOT / "models/9ball-reviewed.pt").resolve())
    if weights.resolve() in paired and not (ROOT / "models/yellow.pt").is_file():
        return "Yellow-ball classifier missing."
    return ""


@app.get("/api/status")
def status():
    return jsonify(problem=detector_status(), review=(ROOT / "dataset/review.html").is_file())


@app.get("/dataset/<path:name>")
def dataset(name):
    if name != "review.html" and Path(name).suffix.lower() not in (".txt", ".jpg"):
        return "", 404
    return send_from_directory(ROOT / "dataset", name)


@app.get("/api/videos")
def videos():
    if matchdesk.SIMULATION:
        return jsonify(list(simulation.SCENES))
    folder = ROOT / "videos"
    folder.mkdir(exist_ok=True)
    return jsonify(sorted(p.name for p in folder.iterdir() if p.suffix.lower() in VIDEO_TYPES))


@app.post("/api/start")   # {"name": "game.mp4"}
def start():
    """Starts the tracker on a video already in videos/. Nothing is copied."""
    global tracker
    name = (request.get_json() or {}).get("name", "")
    if name not in videos().get_json():
        return jsonify(error="Video not found"), 404
    if problem := detector_status():
        return jsonify(error=problem), 503
    if tracker and tracker.poll() is None:
        tracker.terminate()
        tracker.wait()
    for old in ("control.json", "ai_results.json", "shot_events.json", "latest.jpg"):
        (ROOT / old).unlink(missing_ok=True)
    tracker = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "run_tracker.py"),
                                str(ROOT / "videos" / name)], cwd=ROOT)
    return jsonify(ok=True)


@app.get("/")
def dashboard():
    return send_file(ROOT / "arena.html")


@app.get("/legacy")
def legacy_dashboard():
    return send_file(ROOT / "dashboard.html")


@app.get("/frame.jpg")
def frame():
    path = Path("latest.jpg").resolve()
    if not path.exists():
        return "", 204
    return send_file(path, mimetype="image/jpeg", max_age=0)


@app.post("/api/control")   # {"player": "P2"} or {"new_rack": true}
def api_control():
    Path("control.json").write_text(json.dumps(request.get_json()))
    return jsonify(ok=True)


if __name__ == "__main__":
    os.chdir(ROOT)
    app.run(host="127.0.0.1", port=5000, threaded=True)
