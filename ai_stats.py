"""Flask blueprint: POST /api/ai-stats and GET /api/state. Needs GEMINI_API_KEY."""
import json, os, threading
from pathlib import Path
from typing import Literal, Optional
from flask import Blueprint, jsonify, request
from pydantic import BaseModel, Field

MODEL, THINKING, TRUST = "gemini-helium", "low", 0.7
EVENTS, AI = Path("shot_events.json"), Path("ai_results.json")
bp, lock, _client = Blueprint("ai_stats", __name__), threading.Lock(), None
ENABLED = os.environ.get("BILLIARD_ENABLE_GEMINI") == "1" and bool(os.environ.get("GEMINI_API_KEY"))


class ShotAI(BaseModel):
    first_ball_hit: Optional[int] = None
    lowest_ball_hit_first: Literal["legal", "foul", "unclear"]
    shot_type: Literal["straight-in", "cut", "bank", "kick", "combo", "carom", "unknown"]
    shot_outcome: Literal["made", "miss", "intentional_safety", "foul", "scratch"]
    confidence: float = Field(ge=0, le=1)
    reasoning: str = Field(description="One short line")


PROMPT = """You judge one 9-ball shot seen from a fixed overhead camera.
Image 1 is before the shot, image 2 after all balls settled.
Ball paths are [seconds, x, y], sampled about 10 times per second, so contacts can
fall between samples. The lowest ball on the table was {lowest}.
The local tracker's first object ball to move was {first} (0 or null = unclear).
Use "unclear" or "unknown" with low confidence when the evidence is not enough.
Telemetry:
{telemetry}"""


def read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def classify(shot, before, after):
    from google import genai
    from google.genai import types
    global _client
    _client = _client or genai.Client(http_options=types.HttpOptions(timeout=45_000))
    on_table = [int(n.split("_")[0]) for n in shot["before"] if n[0].isdigit()]
    lowest = min(on_table, default=None)
    res = _client.models.generate_content(
        model=MODEL,
        contents=[types.Part.from_bytes(data=before, mime_type="image/jpeg"),
                  types.Part.from_bytes(data=after, mime_type="image/jpeg"),
                  PROMPT.format(lowest=lowest, first=shot["first_moved"],
                                telemetry=json.dumps(shot["table"] or shot["paths"]))],
        config=types.GenerateContentConfig(
            response_mime_type="application/json", response_schema=ShotAI,
            thinking_config=types.ThinkingConfig(thinking_level=THINKING)))
    ai = ShotAI.model_validate_json(res.text)
    if shot["scratch"]:                      # local facts win over the model
        ai.shot_outcome = "scratch"
    elif ai.lowest_ball_hit_first == "foul":
        ai.shot_outcome = "foul"
    elif shot["potted"]:
        ai.shot_outcome = "made"
    elif ai.shot_outcome in ("made", "scratch"):
        ai.shot_outcome = "miss"
    return {**ai.model_dump(), "lowest_ball": lowest, "local_first_moved": shot["first_moved"],
            "needs_review": ai.confidence < TRUST or bool(
                shot["first_moved"] and ai.first_ball_hit != shot["first_moved"])}


@bp.post("/api/ai-stats")
def ai_stats():
    if not ENABLED:
        return jsonify(error="Cloud analysis disabled"), 403
    try:
        shot = json.loads(request.form["telemetry"])
        before, after = request.files["before"].read(), request.files["after"].read()
        key = f'{shot["session"]}:{shot["id"]}'
    except (KeyError, ValueError):
        return jsonify(error="need before, after and telemetry"), 400
    with lock:                               # one call per shot, even if posted twice
        store = read(AI, {})
        if store.get("session") != shot["session"]:
            store = {"session": shot["session"], "results": {}}
        if key not in store["results"]:
            try:
                ai = classify(shot, before, after)
            except Exception as e:           # quota, network, bad JSON
                return jsonify(error=str(e)), 502
            ai.update(player=shot["player"], shot_id=shot["id"],
                      potted_nine=any(p["ball"] == 9 for p in shot["potted"]))
            store["results"][key] = ai
            tmp = AI.with_suffix(".tmp")
            tmp.write_text(json.dumps(store, indent=1))
            os.replace(tmp, AI)
        return jsonify(store["results"][key])


@bp.get("/api/state")
def state():
    """Local stats plus AI results. Adjustments are computed on read, never saved twice."""
    data, store = read(EVENTS, {}), read(AI, {}) if ENABLED else {}
    data["cloud_analysis"] = ENABLED
    results = list(store.get("results", {}).values())
    by_id = {r["shot_id"]: r for r in results}
    for shot in data.get("shots", []):
        shot["ai"] = by_id.get(shot["id"])
    for player, st in data.get("stats", {}).items():
        mine = [r for r in results if r["player"] == player]
        sure = [r for r in mine if not r["needs_review"]]
        ball_fouls = [r for r in sure if r["shot_outcome"] == "foul"]
        st["safeties"] = sum(r["shot_outcome"] == "intentional_safety" for r in sure)
        st["fouls"] += len(ball_fouls)
        st["racks_won"] -= sum(r["potted_nine"] for r in ball_fouls)
        st["needs_review"] = len(mine) - len(sure)
    data["last_ai"] = results[-1] if results else None
    return jsonify(data)
