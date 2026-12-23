import os
import json
import subprocess
import sys
from pathlib import Path
from flask import Flask, jsonify, request, send_file
from ai_stats import bp as ai_stats_bp

ROOT = Path(__file__).parent
app = Flask(__name__)
app.register_blueprint(ai_stats_bp)
tracker = None   # the running run_tracker.py process

env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "GEMINI_API_KEY":
            os.environ["GEMINI_API_KEY"] = value.strip().strip("\"'")
VIDEO_TYPES = (".mp4", ".mkv", ".mov", ".avi")


@app.get("/api/videos")
def videos():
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
    if tracker and tracker.poll() is None:
        tracker.terminate()
        tracker.wait()
    for old in ("control.json", "ai_results.json", "shot_events.json", "latest.jpg"):
        Path(old).unlink(missing_ok=True)
    tracker = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "run_tracker.py"),
                                str(ROOT / "videos" / name)])
    return jsonify(ok=True)


@app.get("/")
def dashboard():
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
    app.run(port=5000, threaded=True)