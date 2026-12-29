"""The page where a person checks every box. Only this computer can open it, and nothing leaves it."""

from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException

from playertrain.store import AIMING, EVENTS, LABELS, PLAYERS, TAGS

PAGE = Path(__file__).resolve().parent / "page"
LOCAL = ("127.0.0.1", "localhost")


def create(store):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

    @app.before_request
    def guard():
        """The same rules as shotlog/server.py: this computer, this page, and a header other websites cannot send."""
        origin = request.headers.get("Origin")
        if urlparse("//" + request.host).hostname not in LOCAL or (origin and urlparse(origin).netloc != request.host) \
                or request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            abort(403)
        if request.method not in ("GET", "HEAD") and not request.headers.get("X-Playertrain"):
            abort(403)

    @app.after_request
    def headers(r):
        r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                          "Content-Security-Policy": "default-src 'self'"})
        return r

    @app.errorhandler(ValueError)
    def refused(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(HTTPException)
    def failed(exc):
        return jsonify(error=exc.name), exc.code

    def body():
        d = request.get_json(silent=True)
        if not isinstance(d, dict):
            raise ValueError("Send a JSON object")
        return d

    def known(key):
        return next((p for p in store.pictures() if p["id"] == key), None) or abort(404)

    @app.get("/")
    def page():
        return send_from_directory(PAGE, "review.html")

    @app.get("/static/<path:name>")
    def static(name):
        return send_from_directory(PAGE, name)

    @app.get("/api/pictures")
    def pictures():
        rows = [{k: p[k] for k in ("id", "match", "split", "time")} | dict(verified=bool((store.label(p["id"]) or {}).get("verified")))
                for p in store.pictures()]
        return jsonify(pictures=rows, labels=LABELS, players=PLAYERS, aiming=AIMING, events=EVENTS, tags=TAGS)

    @app.get("/api/pictures/<key>")
    def label(key):
        known(key)
        return jsonify(store.label(key) or dict(boxes=[], tags=[], verified=False, verified_by=None))

    @app.put("/api/pictures/<key>")
    def save(key):
        known(key)
        d = body()
        return jsonify(store.save(key, d.get("boxes"), d.get("verified_by"), tags=d.get("tags", [])))

    @app.get("/picture/<key>.jpg")
    def image(key):
        return send_file(known(key)["path"], mimetype="image/jpeg")

    @app.get("/api/events")
    def events():
        return jsonify(store.events())

    @app.post("/api/events")
    def mark():
        d = body()
        return jsonify(store.mark(d.get("picture"), d.get("time"), d.get("type"), d.get("observable"), d.get("by")))

    @app.delete("/api/events/<int:number>")
    def unmark(number):
        store.unmark(number)
        return jsonify(ok=True)

    return app
