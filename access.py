"""Who may use the desk: operators with a PIN, allowed devices, and a record of who did what.

This computer works without a PIN until the first operator is added. The venue network is closed
unless run_desk.py --network opened it, and a device there needs approval from this computer.
Every route is closed to viewers unless it is named in VIEW or OPEN.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime

from flask import Blueprint, abort, g, has_request_context, jsonify, redirect, request, send_file

import matchdesk as desk

bp = Blueprint("access", __name__)
lock = threading.RLock()
clock = time.monotonic  # for sessions and waiting times, so changing the PC clock does not extend them
today = time.time  # for approvals, which outlive a restart

network = None  # {"host": "192.168.x.x:5020", "url": "https://192.168.x.x:5020"} while the network is open
sessions = {}  # hash of the cookie -> operator, device, started, used
asking = {}  # hash of the cookie -> a device that waits for approval
failures = {}  # device -> wrong PINs in a row and when it may try again
problem = ""  # shown to the operator when the record could not be written

QUIET, LONGEST = 4 * 3600, 12 * 3600  # a session ends after this many seconds
APPROVED = 30 * 86400
ASK = 600
TRIES = 5
HERE_NAME = "This computer"

# Anyone who can reach the desk
OPEN = {"access.page", "access.status", "access.ask", "access.sign_in", "access.sign_out", "access.view"}
# Approved screens, and OBS on this computer
VIEW = {"desk.broadcast", "desk.public_score", "desk.photo", "desk.program"}
# Never over the network, not even for an operator
HERE = {
    "access.operator", "access.remove_operator", "access.devices", "access.device", "access.link",
    "ai_stats.ai_stats", "ai_stats.state", "desk.set_vdo", "desk.receive", "desk.advice", "desk.training_info",
    "desk.training_status", "desk.start_training", "status", "dataset", "start", "legacy_dashboard", "frame", "api_control",
    "desk.recording", "sba.index", "sba.sessions", "sba.session_data", "sba.image", "sba.video", "sba.review",
}


def forget():
    """End every session and waiting request, as a restart does."""
    global problem
    with lock:
        sessions.clear(), asking.clear(), failures.clear()
        problem = ""


# ---------------------------------------------------------------- what is stored


def load():
    return desk.read(desk.STORE / "access.json", {"operators": [], "devices": []})


def keep(data):
    desk.save(desk.STORE / "access.json", data)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def scramble(pin, salt):
    return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()


def pin_problem(pin):
    if not isinstance(pin, str) or not re.fullmatch("[0-9]{6,12}", pin):
        return "Use 6 to 12 digits"
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])}
    if len(steps) == 1 and steps <= {0, 1, 9}:
        return "Do not use a row such as 123456 or 111111"
    return None


def tidy(name):
    name = "".join(c for c in name if c.isprintable()).replace("·", " ") if isinstance(name, str) else ""
    return " ".join(name.split())[:40]


# ---------------------------------------------------------------- the record


def write_line(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def record(file, did, /, **more):
    """Add one line. The match file already holds the decision, so a failure here only warns."""
    global problem
    row = dict(at=datetime.now().isoformat(timespec="seconds"), did=did, by=who(), **more)
    try:
        with lock:
            write_line(desk.STORE / "record" / (file + ".jsonl"), row)
    except OSError:
        problem = "The decision record could not be saved. Check the free disk space."


def log(did, /, **more):
    device = getattr(g, "device", None)
    record("access", did, device=device["name"] if device else HERE_NAME, address=request.remote_addr, **more)


def who():
    """The operator and device behind this request."""
    return getattr(g, "by", "") if has_request_context() else "The desk"


# ---------------------------------------------------------------- the check before every request


def cookie(kind, host):
    """Browsers share cookies between ports, and another desk may run on another port."""
    return f"sharks-{kind}-{host.partition(':')[2] or 'desk'}"


def set_cookie(response, kind, token, seconds):
    response.set_cookie(cookie(kind, request.host), token, max_age=seconds, httponly=True,
                        samesite="Strict", secure=request.is_secure)
    return response


def token(kind):
    value = request.cookies.get(cookie(kind, request.host), "")
    return digest(value) if value else ""


def known(data, key):
    """The approved device with this cookie."""
    return next((d for d in data["devices"] if key and hmac.compare_digest(d["key"], key)
                 and today() - d["approved"] < APPROVED), None)


def session_for(device_id, act=False):
    """The operator session of this browser. Only what a person does keeps it alive."""
    s = sessions.get(token("session"))
    now = clock()
    if not s or s["device"] != device_id or now - s["started"] >= LONGEST or now - s["used"] >= QUIET:
        return None
    if act:
        s["used"] = now
    return s


def identify(act=False):
    """Set who is asking: g.role is operator, view or none."""
    data = load()
    g.device, g.role, g.by, g.operator = None, "none", "", ""
    if g.network:
        g.device = known(data, token("device"))
        if not g.device:
            return
        g.role = "view"
        if g.device["role"] != "operator":
            return
    elif not data["operators"]:
        g.role, g.by = "operator", HERE_NAME
        return
    else:
        g.role = "view"
    s = session_for(g.device["id"] if g.device else None, act)
    name = next((o["name"] for o in data["operators"] if s and o["id"] == s["operator"]), "")
    if name:
        g.role, g.operator = "operator", name
        g.by = f"{name} · {g.device['name'] if g.device else HERE_NAME}"


def guard():
    """Runs before every request."""
    g.network = bool(request.environ.get("sharks.network"))
    g.role = "none"
    origin = request.headers.get("Origin")
    if g.network:
        if not network:
            return jsonify(error="The venue network is closed"), 403
        same = origin == network["url"] or origin is None and request.method in ("GET", "HEAD")
        if request.host != network["host"] or not same:
            return jsonify(error="This desk only answers its own pages"), 403
    elif request.host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost") or origin not in (
        None, request.host_url.rstrip("/")
    ):
        # Another website open in this browser must not read the desk or change the score.
        return jsonify(error="This desk only answers its own pages on this computer"), 403
    end = request.endpoint
    with lock:
        identify(act=request.method == "POST" and end not in OPEN | {"desk.receive"})
    if end in OPEN:
        return None
    if g.network and end in HERE:
        return jsonify(error="Do this on the desk computer"), 403
    if g.role == "operator" or g.role == "view" and end in VIEW:
        return None
    if end == "dashboard":
        return redirect("/desk/broadcast" if g.device and g.device["role"] == "view" else "/sign-in")
    if g.role == "none" or g.device and g.device["role"] == "view":
        return jsonify(error="This device is not allowed to do that"), 403
    return jsonify(error="Sign in first", sign_in=True), 401


def headers(response):
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def still_allowed():
    """A test for long streams: False once the device was removed or its approval ended."""
    device = getattr(g, "device", None)
    if not device:
        return lambda: True

    def check():
        with lock:
            now = known(load(), device["key"])
        return bool(network and now)

    return check


# ---------------------------------------------------------------- signing in


def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        abort(400)
    return d


def fail(text, code=400):
    return jsonify(error=text), code


@bp.get("/sign-in")
def page():
    return send_file(desk.ROOT / "sign-in.html")


@bp.get("/desk/access/status")
def status():
    with lock:
        data, wait = load(), waiting()
        may_sign_in = not g.network or g.device and g.device["role"] == "operator"
        return jsonify(
            network=g.network,
            device=g.device["role"] if g.device else "waiting" if wait else "new" if g.network else "here",
            name=g.device["name"] if g.device else wait["name"] if wait else HERE_NAME,
            code=wait["code"] if wait else "",
            operator=g.operator,
            ready=g.role == "operator",
            operators=[{k: o[k] for k in ("id", "name")} for o in data["operators"]] if may_sign_in else [],
        )


@bp.post("/desk/access/sign-in")
def sign_in():
    d = body()
    if g.network and (not g.device or g.device["role"] != "operator"):
        return fail("This device may not sign in", 403)
    device = g.device["id"] if g.device else None
    with lock:
        now = clock()
        f = failures.setdefault(device, dict(count=0, until=0))
        if now < f["until"]:
            minutes = int((f["until"] - now) // 60) + 1
            return fail(f"Too many wrong PINs. Try again in {minutes} minute{'s' * (minutes > 1)}.", 429)
        operator = next((o for o in load()["operators"] if o["id"] == d.get("operator")), None)
        pin = d.get("pin") if isinstance(d.get("pin"), str) else ""
        if not operator or len(pin) > 12 or not hmac.compare_digest(scramble(pin, operator["salt"]), operator["scrypt"]):
            f["count"] += 1
            if f["count"] >= TRIES:
                f["until"] = now + min(60 * 2 ** (f["count"] - TRIES), 3600)
            log("wrong PIN", operator=operator["name"] if operator else "")
            return fail("Wrong PIN", 401)
        failures.pop(device)
        for key in [k for k, s in sessions.items() if now - s["started"] >= LONGEST or now - s["used"] >= QUIET]:
            sessions.pop(key)
        value = secrets.token_urlsafe(32)
        sessions[digest(value)] = dict(operator=operator["id"], device=device, started=now, used=now)
        g.by = f"{operator['name']} · {g.device['name'] if g.device else HERE_NAME}"
        log("signed in")
    return set_cookie(jsonify(ok=True), "session", value, LONGEST)


@bp.post("/desk/access/sign-out")
def sign_out():
    with lock:
        if sessions.pop(token("session"), None):
            log("signed out")
    return set_cookie(jsonify(ok=True), "session", "", 0)


def end_sessions(**match):
    for key in [k for k, s in sessions.items() if all(s[a] == b for a, b in match.items())]:
        sessions.pop(key)


@bp.post("/desk/access/operator")
def operator():
    """Add an operator, or give one a new PIN."""
    d = body()
    name = tidy(d.get("name"))
    if not name:
        return fail("Enter a name")
    if trouble := pin_problem(d.get("pin")):
        return fail(trouble)
    with lock:
        data = load()
        o = next((o for o in data["operators"] if o["name"].casefold() == name.casefold()), None)
        did = "PIN changed" if o else "operator added"
        if not o:
            o = dict(id=secrets.token_hex(8), name=name)
            data["operators"].append(o)
        o["salt"] = secrets.token_hex(16)
        o["scrypt"] = scramble(d["pin"], o["salt"])
        keep(data)
        end_sessions(operator=o["id"])
        log(did, operator=o["name"])
    return jsonify(ok=True)


@bp.post("/desk/access/remove-operator")
def remove_operator():
    d = body()
    with lock:
        data = load()
        o = next((o for o in data["operators"] if o["id"] == d.get("id")), None)
        if not o:
            return fail("Unknown operator")
        if len(data["operators"]) == 1:
            return fail("Keep at least one operator")
        data["operators"].remove(o)
        keep(data)
        end_sessions(operator=o["id"])
        log("operator removed", operator=o["name"])
    return jsonify(ok=True)


# ---------------------------------------------------------------- devices


def waiting():
    """This browser's own request, while it lasts. Old requests are dropped here."""
    for key in [k for k, a in asking.items() if clock() - a["since"] >= ASK]:
        asking.pop(key)
    return asking.get(token("device"))


@bp.post("/desk/access/ask")
def ask():
    name = tidy(body().get("name")) or "Device"
    if not g.network or g.device:
        return fail("This device does not need to ask")
    with lock:
        if waiting():
            asking.pop(token("device"))
        if len(asking) >= 10 or sum(a["address"] == request.remote_addr for a in asking.values()) >= 3:
            return fail("Too many devices are waiting. Try again in ten minutes.", 429)
        value, used = secrets.token_urlsafe(32), {a["code"] for a in asking.values()}
        code = next(c for c in iter(lambda: f"{secrets.randbelow(10000):04d}", None) if c not in used)
        asking[digest(value)] = dict(id=secrets.token_hex(8), name=name, code=code, since=clock(),
                                     address=request.remote_addr)
        log("device asked", name=name)
    return set_cookie(jsonify(ok=True, code=code), "device", value, APPROVED)


@bp.get("/desk/access/devices")
def devices():
    with lock:
        waiting()
        data = load()
        return jsonify(
            network=network["url"] if network else "",
            operators=[{k: o[k] for k in ("id", "name")} for o in data["operators"]],
            asking=[{k: a[k] for k in ("id", "name", "code", "address")} for a in asking.values()],
            devices=[dict(id=d["id"], name=d["name"], role=d["role"], link=d["link"],
                          days=max(0, int((d["approved"] + APPROVED - today()) // 86400)))
                     for d in data["devices"]],
        )


@bp.post("/desk/access/device")
def device():
    """Let a device in as operator or view only, change that, or remove it."""
    d = body()
    role = d.get("role")
    if role not in ("operator", "view", "remove"):
        return fail("Choose operator, view or remove")
    with lock:
        waiting()
        data = load()
        key = next((k for k, a in asking.items() if a["id"] == d.get("id")), None)
        if key:
            a = asking.pop(key)
            if role == "remove":
                log("device refused", name=a["name"])
                return jsonify(ok=True)
            data["devices"].append(dict(id=a["id"], name=a["name"], role=role, key=key, link=False, approved=today()))
            did, name = "device let in", a["name"]
        else:
            old = next((x for x in data["devices"] if x["id"] == d.get("id")), None)
            if not old:
                return fail("This request has expired. Ask again on the device.")
            if old["link"] and role == "operator":
                return fail("A display link can only show the score")
            name, did = old["name"], "device removed" if role == "remove" else "device changed"
            if role == "remove":
                data["devices"].remove(old)
            else:
                old["role"] = role
            end_sessions(device=old["id"])
        keep(data)
        log(did, name=name, role=role)
    return jsonify(ok=True)


@bp.post("/desk/access/link")
def link():
    """An address that shows only the score, for a screen or streaming computer without a keyboard."""
    name = tidy(body().get("name")) or "Display"
    if not network:
        return fail("Open the venue network first")
    value = secrets.token_urlsafe(32)
    with lock:
        data = load()
        data["devices"].append(dict(id=secrets.token_hex(8), name=name, role="view", key=digest(value),
                                    link=True, approved=today()))
        keep(data)
        log("display link made", name=name)
    return jsonify(url=f"{network['url']}/view/{value}")


@bp.get("/view/<token>")
def view(token):
    with lock:
        found = known(load(), digest(token))
    if not g.network or not found or not found["link"]:
        return fail("This display link does not work any more", 403)
    page = send_file(desk.ROOT / "broadcast.html")
    return page if g.device else set_cookie(page, "device", token, APPROVED)


@bp.get("/desk/record")
def decisions():
    """Who decided what in one match."""
    key = request.args.get("id") or desk.read(desk.STORE / "current.json", "")
    if not re.fullmatch("[0-9a-f]{32}", key):
        return jsonify(rows=[])
    path = desk.STORE / "record" / (key + ".jsonl")
    with lock:
        lines = path.read_text(encoding="utf8").splitlines() if path.is_file() else []
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:  # cut off by a power failure
            continue
    return jsonify(rows=rows)
