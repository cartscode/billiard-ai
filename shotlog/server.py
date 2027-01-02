"""The web server of the shot logger: one page and a small JSON API under /api/v1.

Only this computer can reach it. Changes also need the header X-Shotlog, which other websites cannot send.
"""

import base64
import hashlib
import json
import threading
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from desk_config import settings as check_settings
from shotlog.book import FOULS, POCKETS, Book, Review
from shotlog.live import OVERLAYS, Live
from shotlog.shirts import Shirts

HERE = Path(__file__).resolve().parent
VIDEOS = (".mp4", ".mkv", ".mov", ".avi")
LOCAL = ("127.0.0.1", "localhost")
LAYOUTS = ("overhead", "two", "switched")  # one camera above the table, table and player camera, one program that switches


def registered(source):
    """Players from the main application: its profiles.json, or its address on this computer. Read only."""
    if not source:
        return []
    if str(source).startswith("http"):
        if urlparse(str(source)).hostname not in LOCAL:
            raise ValueError("The main application must run on this computer")
        with urllib.request.urlopen(str(source).rstrip("/") + "/desk/state", timeout=3) as r:
            rows = json.load(r)["profiles"]
    else:
        path = Path(source)
        rows = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
    return [dict(id=p["id"], name=p["name"], nickname=p.get("nickname", ""), shirt=p.get("kit", "")) for p in rows]


def player_model(file):
    """The weights that were tested and approved with playertrain, or None for the original ones."""
    try:
        chosen = json.loads(file.read_text(encoding="utf8"))
        path = Path(chosen["weights"])
        return str(path) if hashlib.sha256(path.read_bytes()).hexdigest() == chosen["sha256"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def since(started):
    """Seconds since the match was set up: the clock of its live shots, also after a restart."""
    return round(max(0, (datetime.now() - datetime.fromisoformat(started)).total_seconds()), 1)


APPROVED = HERE.parent / ".local" / "shotlog" / "player_model.json"  # written by playertrain promote, for every data folder


def create(data, videos, profiles=None, practice=False, model=APPROVED):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    book = app.book = Book(data / "shotlog.db")
    live = app.live = Live(book, data)
    shirts_file, saving = data / "shirts.json", threading.Lock()

    def keep_shirts():
        if live.match:
            live.profiles.save(live.players, live.group, live.shooter.shirts)
        rows = json.dumps(dict(match=live.match, shirts=live.shooter.shirts.dump()))
        part = shirts_file.with_suffix(".tmp")
        with saving:
            part.write_text(rows, encoding="utf8")
            part.replace(shirts_file)

    live.keep = keep_shirts
    live.weights = lambda: player_model(model)
    if last := book.matches()[:1]:
        kept = None
        try:
            saved = json.loads(shirts_file.read_text(encoding="utf8"))
            kept = Shirts.load(saved["shirts"]) if saved["match"] == last[0]["id"] else None
        except (OSError, ValueError, KeyError):
            pass  # the shirts can be taught again
        live.open(last[0]["id"], kept)

    @app.before_request
    def guard():
        host = urlparse("//" + request.host).hostname
        origin = request.headers.get("Origin")
        if host not in LOCAL or (origin and urlparse(origin).netloc != request.host) \
                or request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            abort(403)
        if request.method not in ("GET", "HEAD") and not request.headers.get("X-Shotlog"):
            abort(403)

    @app.after_request
    def headers(r):
        r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                          "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"})
        r.headers.setdefault("Cache-Control", "no-store")
        return r

    @app.errorhandler(Review)
    def look_first(exc):
        return jsonify(error=str(exc) + ". Send it again with \"sure\": true to do it.", review=exc.effects), 409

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

    def after_change(match):
        with live.lock:
            if match == live.match:
                if live.config:
                    live.refresh()
                else:
                    live.examples = book.false_examples()
        return jsonify(book.view(match))

    # ------------------------------------------------------------ page

    @app.get("/")
    def page():
        return send_from_directory(HERE / "static", "index.html")

    @app.get("/static/<path:name>")
    def static(name):
        return send_from_directory(HERE / "static", name)

    # ------------------------------------------------------------ match and shots

    @app.get("/api/v1/state")
    def state():
        s = live.state()
        revision = book.revision(live.match) if live.match else None
        fresh = live.match and request.args.get("have") != f"{live.match}.{revision}"  # a long log is sent only when it changed
        return jsonify(**s, match=book.view(live.match) if fresh else None, match_id=live.match, revision=revision, practice=practice,
                       fouls=FOULS, pockets=POCKETS)

    @app.get("/api/v1/players")
    def players():
        try:
            return jsonify(players=registered(profiles), problem="")
        except Exception:
            return jsonify(players=[], problem="The registered players could not be read. Type the names instead.")

    @app.get("/api/v1/matches")
    def matches():
        return jsonify(book.matches())

    @app.post("/api/v1/matches")
    def start_match():
        if live.running:
            raise ValueError("Stop the source before starting another match")
        key = book.start(body())
        live.config = {}
        live.open(key)
        return jsonify(book.view(key))

    @app.get("/api/v1/matches/<key>")
    def match(key):
        return jsonify(book.view(key))

    @app.post("/api/v1/matches/<key>/open")
    def open_match(key):
        if live.running:
            raise ValueError("Stop the source before opening another match")
        live.config = {}
        live.open(key)
        return jsonify(book.view(key))

    @app.get("/api/v1/matches/<key>/shots")
    def shots(key):
        book.setup(key)
        revision = book.revision(key)
        if request.args.get("after") == revision:
            return jsonify(revision=revision, changed=False)
        view = book.view(key)
        return jsonify(revision=view["revision"], changed=True, shots=view["shots"])

    @app.post("/api/v1/matches/<key>/shots")
    def add_shot(key):
        d = body()
        sure = d.pop("sure", False) is True
        book.add_manual(key, d, sure)
        return after_change(key)

    @app.post("/api/v1/matches/<key>/rack")
    def end_rack(key):
        """Close or refuse the end of a rack. It names its shot, so an old or repeated message cannot hit another rack."""
        d = body()
        book.setup(key)
        action, winner, shot, sure = d.get("action"), d.get("winner"), d.get("shot"), d.get("sure") is True
        if shot is not None and (type(shot) is not int or book.match_of(shot) != key):
            raise ValueError("Unknown shot")
        if action == "auto_score" and shot is not None:
            book.auto_score(key, shot)
        elif action == "close":
            book.close_rack(key, winner, shot, sure)
        elif action == "reject":
            book.reject_rack(key, shot, sure)
        else:
            raise ValueError("Choose close or reject")
        return after_change(key)

    @app.get("/api/v1/matches/<key>/shots.xlsx")
    def excel(key):
        return Response(book.excel(key), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename=shots-{key[:8]}.xlsx"})

    @app.get("/api/v1/matches/<key>/export.json")
    def export(key):
        r = jsonify(book.export(key))
        r.headers["Content-Disposition"] = f"attachment; filename=match-{key[:8]}.json"
        return r

    @app.get("/api/v1/matches/<key>/shots.csv")
    def table(key):
        return Response("\ufeff" + book.csv(key), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=shots-{key[:8]}.csv"})

    @app.get("/api/v1/matches/<key>/changes")
    def changes(key):
        return jsonify(book.changes(key))

    @app.post("/api/v1/matches/<key>/undo")
    def undo(key):
        book.undo(key, (request.get_json(silent=True) or {}).get("sure") is True)
        return after_change(key)

    @app.get("/api/v1/shots/<int:shot>")
    def one_shot(shot):
        """Everything the camera measured, with the path of every ball that moved."""
        facts = book.facts(shot)
        return jsonify(id=shot, paths=facts.pop("paths", {}), facts=facts)

    @app.patch("/api/v1/shots/<int:shot>")
    def edit(shot):
        d = body()
        sure = d.pop("sure", False) is True
        automatic = d.pop("automatic", False) is True
        return after_change(book.edit(shot, d, sure, automatic=automatic))

    @app.post("/api/v1/shots/<int:shot>/safety")
    def safety(shot):
        d = body()
        with live.lock:
            if book.match_of(shot) != live.match:
                raise ValueError("Choose a shot from the open match")
            return after_change(book.mark_safety(shot, d.get("result"), d.get("automatic") is True))

    @app.post("/api/v1/movements/<int:shot>")
    def resolve_motion(shot):
        decision = body().get("decision")
        if decision not in ("valid", "placement"):
            raise ValueError("Choose Ball placement or Valid shot")
        with live.lock:
            book.resolve_motion(live.match, shot, decision == "valid")
            return after_change(live.match)

    @app.post("/api/v1/placement/reset")
    def reset_placement():
        if body().get("confirm") is not True:
            raise ValueError("Confirm reset of placement examples")
        with live.lock:
            book.reset_examples()
            live.examples = []
        return jsonify(ok=True)

    @app.post("/api/v1/detection")
    def detection():
        live.detection(body().get("mode"))
        return jsonify(ok=True)

    @app.post("/api/v1/shots/<int:shot>/false")
    def false_shot(shot):
        with live.lock:
            if book.match_of(shot) != live.match or not any(
                s["id"] == shot and s["source"] == "camera" for s in book.view(live.match)["shots"]
            ):
                raise ValueError("Choose a camera shot in the open match")
            return after_change(book.edit(shot, {"deleted": True}, body().get("sure") is True, kind="false_shot"))

    @app.post("/api/v1/shots/<int:shot>/learn")
    def learn(shot):
        if book.match_of(shot) != live.match:
            raise ValueError("Open the match of this shot first")
        live.learn(shot)
        return jsonify(live.state()["shirts"])

    @app.get("/api/v1/shots/<int:shot>/replay/<int:n>.jpg")
    def replay(shot, n):
        facts = book.facts(shot)
        if not facts.get("clip") or n >= len(facts.get("clip_times") or []):
            abort(404)
        return send_from_directory(data.resolve() / "replays" / facts["clip"], f"{n}.jpg")

    # ------------------------------------------------------------ source, shirts, rack

    @app.get("/api/v1/sources")
    def sources():
        """Recordings and the practice table. With ?cameras=1 every camera is opened for a moment."""
        found = [dict(id="practice", name="Practice table", live=False)] if practice else []
        if videos.is_dir():
            found += [dict(id=p.name, name=p.name, live=False) for p in sorted(videos.iterdir()) if p.suffix.lower() in VIDEOS]
        if request.args.get("cameras") == "1":
            if live.running:
                raise ValueError("Stop the source before looking for cameras")
            from scripts import source_list

            for one in source_list.cameras():
                picture = one["jpeg"] and "data:image/jpeg;base64," + base64.b64encode(one["jpeg"]).decode()
                found.append(dict(id=one["id"], name=f"Camera {one['id']}", live=True, picture=picture, problem=one["problem"]))
        return jsonify(found)

    @app.post("/api/v1/capture")
    def capture():
        d = body()
        phase, chosen, start, is_live = d.get("phase"), d.get("sources"), d.get("start", 0), d.get("live", False)
        if phase not in ("setup", "playing"):
            raise ValueError("Choose setup or playing")
        if not live.match:
            raise ValueError("Start a match first")
        if not isinstance(chosen, list) or not 1 <= len(chosen) <= 2 or not all(isinstance(s, str) for s in chosen) or len(set(chosen)) != len(chosen):
            raise ValueError("Choose the table camera, and if you have one, a different player camera")
        if type(start) not in (int, float) or not 0 <= start < 86400 or type(is_live) is not bool:
            raise ValueError("Check the start time")
        wish = dict(d.get("settings") or {}) if isinstance(d.get("settings") or {}, dict) else {"?": 0}
        # Says what the cameras show. Without it, one camera is taken to look down on the table.
        layout = d.get("layout") or ("two" if len(chosen) == 2 else "switched" if wish.get("angles") == "switched" else "overhead")
        if layout not in LAYOUTS:
            raise ValueError("Choose what the cameras show")
        if chosen == ["practice"]:
            layout = "two"
        elif (layout == "two") != (len(chosen) == 2):
            raise ValueError("Two cameras need two different sources" if layout == "two" else "This choice uses one camera only")
        wish.update(angles="switched" if layout == "switched" else "fixed", people="on")
        source = dict(live=is_live, start=0 if is_live else start, shown=chosen, layout=layout, settings=check_settings(wish))
        if practice and chosen == ["practice"]:
            from shotlog.practice import feeds

            more, finder = feeds()
            source.update(more, sources=chosen, finder=finder, live=False, start=0)
        elif is_live:
            if not all(s.isdecimal() and int(s) <= 32 for s in chosen):
                raise ValueError("Use camera numbers from 0 to 32")
            source.update(sources=chosen, start=since(book.view(live.match)["started"]))
        else:
            if not all(Path(s).name == s and Path(s).suffix.lower() in VIDEOS and (videos / s).is_file() for s in chosen):
                raise ValueError("Unknown recording")
            source["sources"] = [str(videos / s) for s in chosen]
        if phase == "playing" and not source["live"]:
            view = book.view(live.match)
            logged = [s["time"] for s in view["shots"] if s["source"] == "camera"] + [s["time"] for s in view["movements"]]
            if logged and max(logged) >= source["start"]:
                raise ValueError(f"This match already has camera shots up to {max(logged):.0f} seconds. "
                                 "Start later than that, or begin a new match.")
        live.start(phase, source, bool(d.get("fast")))
        return jsonify(ok=True)

    @app.post("/api/v1/capture/stop")
    def stop():
        live.stop()
        return jsonify(ok=True)

    @app.post("/api/v1/shots/<int:shot>/fall")
    def fall(shot):
        data = body()
        ball = data.get("ball")
        if type(ball) is not int or not 0 <= ball <= 9 or data.get("decision") not in ("count","leave"):
            raise ValueError("Choose a ball and a decision")
        with live.lock:
            if book.match_of(shot) != live.match:
                raise ValueError("Open this match first")
            book.delayed(live.match, shot, ball, decision=data["decision"], sure=data.get("sure") is True)
            return after_change(live.match)

    @app.post("/api/v1/samples")
    def samples():
        d = body()
        g = d.get("group")
        with live.lock, live.shooter.lock:
            shirts = live.shooter.shirts
            if not live.match or type(g) is not int or not 0 <= g < shirts.count or d.get("match") != live.match:
                raise ValueError("Choose a shirt in the current match")
            if "index" in d:
                shirts.move_sample(g, d["index"], d.get("restore") is True)
                live.shooter.auto_skip.add(g)
                live.shooter.following.clear()
                live.tested = (None,)
                live.learned(True)
            def sample(row, place):
                return dict(place=place, weights=[round(float(x)**2, 3) for x in row])
            return jsonify(active=[sample(*r) for r in zip(shirts.rows.get(g, []), shirts.spots.get(g, []))],
                           isolated=[sample(*r) for r in shirts.isolated.get(g, [])])

    @app.post("/api/v1/recognition")
    def recognition():
        mode = body().get("mode")
        if mode not in ("manual", "semi", "auto"):
            raise ValueError("Choose a recognition mode")
        with live.shooter.lock:
            live.shooter.mode = live.profiles.mode = mode
            live.shooter.following.clear()
            live.shooter.auto_skip.clear()
            with live.profiles.lock:
                live.profiles.write()
        return jsonify(mode=mode)

    @app.post("/api/v1/teach")
    def teach():
        d = body()
        if not live.running or "track" not in d or "player" not in d:
            raise ValueError("Show the picture, then choose a person in it")
        live.teach(d["track"], d["player"])
        return jsonify(live.state()["shirts"])

    @app.post("/api/v1/teach/region")
    def teach_region():
        """A shirt marked by hand: {"region": [left, top, right, bottom] as parts of the picture, "player": 0}."""
        d = body()
        region = d.get("region")
        if not live.running or not isinstance(region, list) or len(region) != 4 or not all(type(v) in (int, float) and 0 <= v <= 1 for v in region) \
                or region[0] >= region[2] or region[1] >= region[3] or "player" not in d:
            raise ValueError("Show the picture, then mark a shirt in it")
        live.teach_region(region, d["player"])
        return jsonify(live.state()["shirts"])

    @app.post("/api/v1/overlays")
    def overlays():
        d = body()
        if set(d) - set(OVERLAYS) or not all(type(v) is bool for v in d.values()):
            raise ValueError("Unknown layer")
        live.labels.update(d)
        return jsonify(live.labels)

    @app.post("/api/v1/forget")
    def forget():
        player = body().get("player")
        if not live.match or player is not None and (type(player) is not int or not 0 <= player < len(live.group)):
            raise ValueError("Choose a player of this match")
        live.forget(player)
        keep_shirts()
        return jsonify(live.state()["shirts"])

    @app.post("/api/v1/rack")
    def rack():
        if not live.match:
            raise ValueError("Start a match first")
        action = (request.get_json(silent=True) or {}).get("action", "ready")
        if action not in ("ready", "not_ready", "dismiss"):
            raise ValueError("Unknown rack action")
        if action == "dismiss":
            live.missed = None
        else:
            live.rack_ready(action == "ready")
        return jsonify(ok=True)

    @app.get("/api/v1/frame.jpg")
    def frame():
        return Response(live.frame, status=200 if live.frame else 204, mimetype="image/jpeg")

    @app.get("/api/v1/people.jpg")
    def people():
        """The player camera alone, for pointing at people."""
        picture = live.shooter.frame if live.running else None
        if picture is None:
            return "", 204
        import cv2

        small = cv2.resize(picture, (960, round(960 * picture.shape[0] / picture.shape[1])))
        return Response(cv2.imencode(".jpg", small)[1].tobytes(), mimetype="image/jpeg")

    return app
