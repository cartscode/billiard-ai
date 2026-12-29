"""Local-only reviewer UI for replay proposals. Does not touch the live match."""

from flask import Blueprint, abort, jsonify, request, send_file

from scripts import sba_training as training

bp = Blueprint("sba", __name__, url_prefix="/sba")


@bp.get("/")
def index():
    return send_file(training.ROOT / "static/sba.html")


@bp.get("/sessions")
def sessions():
    return jsonify(sessions=training.sessions(), profile=training.PROFILE)


@bp.get("/session/<session>")
def session_data(session):
    if session not in training.sessions():
        abort(404)
    return jsonify(**training.read_session(session), reviews=training.latest(session))


@bp.get("/image/<session>/<int:frame>")
def image(session, frame):
    if session not in training.sessions():
        abort(404)
    path = training.DATA / session / "images" / f"{frame}.jpg"
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg")


@bp.get("/video/<session>")
def video(session):
    if session not in training.sessions():
        abort(404)
    path = (
        training.ROOT / "videos" / training.read_session(session)["manifest"]["video"]
    ).resolve()
    if (
        path.parent != (training.ROOT / "videos").resolve()
        or path.suffix.lower() != ".mp4"
        or not path.is_file()
    ):
        abort(404)
    return send_file(path, conditional=True)


@bp.post("/review/<session>")
def review(session):
    body = request.get_json()
    try:
        return jsonify(
            training.review(session, body["item"], body["status"], body.get("decision"))
        )
    except (KeyError, TypeError, ValueError) as e:
        return jsonify(error=str(e)), 400
