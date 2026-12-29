"""Local match desk. Keep one active session and a durable ledger per match."""

import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from itertools import combinations
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from flask import Blueprint, Response, abort, g, jsonify, request, send_file

from desk_config import NUMBERS, CHOICES, DEFAULTS, PRESETS, settings
from referee import FOULS, RACE, score
import access
import simulation
import sba_policy

bp = Blueprint("desk", __name__, url_prefix="/desk")
ROOT = Path(__file__).resolve().parent


def store(env):
    """Where matches are kept. SBA_PREVIEW=1, as in results/sba12.md, keeps trial matches apart."""
    return ROOT / ".local" / ("sba12-preview" if env.get("SBA_PREVIEW") == "1" else "matches")


STORE = store(os.environ)
BACKUP = None  # set by run_desk.py --backup, for copies on another drive
SIMULATION = False  # set by run_desk.py --simulation, together with a separate STORE
lock = threading.RLock()
# Fouls the camera can only guess from first movement and rail evidence.
GUESSED = ("Wrong first ball", "No rail", "Illegal break", "No contact")
LONGEST_RACE = 25
VIDEOS = (".mp4", ".mkv", ".mov", ".avi")
RERACK_S = 10  # after a rack ends, its last balls may be back on the table this soon
setup_check = None  # the last finished check: what was checked, with which settings, and the result
found = {"busy": False, "live": False, "items": []}  # sources to choose from
pictures = {}  # their pictures, by source id
session = {"status": "Ready", "running": False, "crops": {}}
backup_problem = ""  # shown to the operator when the last copy could not be written
listed = {}  # match file -> (its time and size, what the match list shows), so old files are read once
watching = set()  # camera pictures being sent to the venue network
stop = threading.Event()
active_config = {}
labels = {
    "clean": False,
    "players": True,
    "balls": True,
    "pockets": True,
    "confidence": False,
    "paths": False,
}


def read(path, default):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


def save(path, data, sure=False):
    """Replace a file in one step. sure: wait until it is on the disk, so a power cut cannot empty it."""
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf8", newline="") as f:
        f.write(json.dumps(data, ensure_ascii=False))
        if sure:
            f.flush()
            os.fsync(f.fileno())
    for wait in (0.02, 0.05, 0.1, 0.2, 0.4, None):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # A virus scanner or sync client can hold the file briefly.
            if wait is None:
                raise
            time.sleep(wait)


def current():
    return read(STORE / "current.json", "")


def load(key=None):
    key = key or current()
    if not key:
        return None
    if len(key) != 32 or not key.isalnum():
        abort(404)
    return stored(STORE / (key + ".json"))


def opened(path):
    """A saved match and its score, or (None, None) when the file is missing or damaged."""
    try:
        m = read(path, None)
        return m, score(m)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, None


def stored(path):
    return opened(path)[0]


def entry(path):
    """What the match list shows, or None for a damaged file."""
    m, state = opened(path)
    try:
        label = m["date"] + " · " + " / ".join(p["name"] for p in m["players"])
    except (KeyError, TypeError):
        return None
    return dict(key=path.stem, label=label, open=state["winner"] is None)


def today():
    return datetime.now().strftime("%Y-%m-%d")


def backups():
    return BACKUP or STORE.parent / "backups" / STORE.name


def back_up(m):
    """Keep a second copy of the match, one per day. Scoring goes on when this fails."""
    global backup_problem
    folder = backups() / today()
    try:
        save(folder / (m["key"] + ".json"), m, sure=True)
        people, copy = STORE / "profiles.json", folder / "profiles.json"
        if people.is_file() and not (
            copy.is_file() and copy.stat().st_mtime_ns == people.stat().st_mtime_ns
        ):
            shutil.copy2(people, copy)
        backup_problem = ""
    except OSError:
        backup_problem = "The backup copy could not be saved. The match itself is saved. Check the backup folder and the free disk space."


def known(path):
    """entry(path), read again only when the file changed."""
    info = path.stat()
    stamp = info.st_mtime_ns, info.st_size
    if listed.get(path, (None,))[0] != stamp:
        listed[path] = stamp, entry(path)
    return listed[path][1]


def newest_copy(key):
    """The latest copy of a match that can be read."""
    return next((p for p in sorted(backups().glob(f"*/{key}.json"), reverse=True) if known(p)), None)


def restore(key):
    """Bring a damaged match back from its latest copy. The damaged file is kept beside it."""
    if not any(f["key"] == key for f in matches()[1]):
        raise ValueError("Only a damaged match can be restored")
    if session["running"] and key == current():
        raise ValueError("Stop the active feed first")
    copy = newest_copy(key)
    if not copy:
        raise ValueError("There is no readable copy of this match")
    path = STORE / (key + ".json")
    try:
        shutil.copy2(path, STORE / f"{key}.damaged-{datetime.now():%Y%m%d-%H%M%S}")
        save(path, stored(copy))
    except OSError:
        raise ValueError("The match file is in use or the disk is full. Nothing was changed. Try again.") from None


def matches():
    """(every readable match, newest first, and the damaged files)."""
    good, damaged, now = [], [], current()
    for path in sorted(STORE.glob("?" * 32 + ".json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        row = known(path)
        if row:
            good.append(row | dict(current=path.stem == now))
        else:
            copy = newest_copy(path.stem)
            when = copy and datetime.fromtimestamp(copy.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            damaged.append(dict(key=path.stem, current=path.stem == now, copy=when))
    return good, damaged


def set_phase(m, phase):
    m["phase"] = phase
    if active_config.get("key") == m["key"]:
        active_config["phase"] = phase


def persist(m):
    state = score(m)
    inventory = table(m, state)
    m["seen_again"] = {
        n: t for n, t in m.get("seen_again", {}).items() if int(n) in inventory["watched"]
    }
    save(STORE / (m["key"] + ".json"), m)
    if active_config.get("key") == m["key"]:
        active_config.update(inventory)
    if state["winner"] is not None:
        stop.set()
    return state


def forecast(m):
    """What the ledger would say if every waiting camera call were confirmed in order.

    Nothing here is saved or shown to the public.
    """
    trial = dict(m, events=list(m["events"]))
    state, calls = score(trial), []
    for p in m.get("proposals", []):
        call = dict(proposal=p, row=None, won=False, error="", asks=questions(p, state["remaining"]))
        calls.append(call)
        if p.get("pending"):
            continue
        try:
            before, state = apply(trial, dict(p), state)
        except ValueError as exc:
            call["error"] = str(exc)
            continue
        call.update(row=state["shots"][-1], won=len(state["racks"]) > len(before["racks"]))
    return state, calls


DOUBT = {
    "dim": "The light is too dim for the camera to tell.",
    "bright": "The light is too bright for the camera to tell.",
    "colour": "The light has a different colour than the camera learned.",
    "unclear": "The camera could not see the stripe clearly.",
}


def questions(p, left):
    """What the camera could not tell about a call. The operator has to answer each one.

    Every option lists the balls it adds to the pots.
    """
    asks = []
    lost = p.get("lost", [])
    edge = p.get("edge", []) + lost
    pots = p.get("pots", []) if not p.get("pending") else [
        int(k[0]) for k in p.get("pocket_entries", {}) if k[0].isdigit()
    ]
    if p.get("unsure_yellow") and {1, 9} <= set(left):
        down = len({1, 9} & set(pots))
        maybe = down + len({1, 9} & set(edge))
        sets = [list(c) for size in range(down, maybe + 1) for c in combinations((1, 9), size)]
        if len(sets) > 1:
            labels = {0: "Neither", 1: "{} was potted", 2: "{} and {} were potted"}
            asks.append(
                dict(
                    text="Was it the 1 or the 9? " + DOUBT[p["unsure_yellow"]],
                    balls=[1, 9],
                    options=[dict(label=labels[len(c)].format(*c), pots=c) for c in sets],
                )
            )
        edge = [n for n in edge if n not in (1, 9)]
    for n in edge:
        what = "cue ball" if n == 0 else n
        text = (
            f"The camera lost sight of the {what}. Is it down?"
            if n in lost
            else f"The {what} stopped at the edge of a pocket. Is it down?"
        )
        if n == 0:
            asks.append(
                dict(
                    text=text,
                    balls=[],
                    options=[
                        dict(label="Scratch", pots=[], scratch=True),
                        dict(label="Cue ball is still on the table", pots=[], scratch=False),
                    ],
                )
            )
        elif n in left and n not in pots:
            asks.append(
                dict(
                    text=text,
                    balls=[n],
                    options=[
                        dict(label=f"{n} is down", pots=[n]),
                        dict(label=f"{n} is still on the table", pots=[]),
                    ],
                )
            )
    return asks


def table(m, state):
    """Balls the capture loop should still track, and potted balls that should stay unseen.

    A watched ball maps to the time its watch ends, or None while the rack lasts.
    """
    if state["winner"] is not None:
        return dict(remaining=(), watched={}, settled=(), breaking=False)
    ahead, calls = forecast(m)
    watched = {n: None for n in range(1, 10) if n not in state["remaining"]}
    for call in calls:
        p, row = call["proposal"], call["row"]
        if not row:
            continue
        pots = [] if row["respot"] else p.get("pots", [])
        if call["won"]:
            end = (p.get("time") or 0) + (p.get("duration") or 0) + RERACK_S
            watched = {n: end for n in pots}
        else:
            watched.update({n: None for n in pots})
    settled = {
        n
        for row in state["shots"]
        if row.get("rack") == state["rack"]
        for n in m["events"][row["event_index"]].get("edge_down", [])
    }
    return dict(remaining=tuple(ahead["remaining"]), watched=watched, settled=tuple(sorted(settled)),
                breaking=ahead["breaking"])


def queue_view(m):
    """Waiting camera calls for the operator page, oldest first."""
    if score(m)["winner"] is not None:
        return []
    calls = forecast(m)[1]
    seen = m.get("seen_again", {})
    view = []
    for call in calls:
        p, row = call["proposal"], call["row"]
        entries = p.get("pocket_entries", {})
        pots = p.get("pots", [])
        view.append(
            dict(
                id=p["capture_id"],
                time=p.get("time"),
                origin=p.get("origin"),
                pending=bool(p.get("pending")),
                live=bool(
                    p.get("pending")
                    and call is calls[-1]
                    and watched()
                    and session.get("moving", True)
                    and not (session.get("metrics") or {}).get("slow")
                ),
                entries=entries,
                row=row,
                foul_guess=guessed_foul(p, row),
                asks=call["asks"],
                needs_result=needs_result(m, p),
                nine_back=nine_back(m, p, row),
                fallback=bool(p.get("fallback")),
                error=call["error"],
                repeat=repeat(m, p),
                shirt_of=next(
                    (x["name"] for x in m["players"] if shirt(x) == p.get("kit")), None
                )
                if row and "turn order" in row["review"]
                else None,
                seen_again=[n for n in pots if str(n) in seen],
            )
        )
    return view


def watched():
    """A source is running and shows the table."""
    return bool(session.get("running")) and not (session.get("metrics") or {}).get("lost")


def repeat(m, p):
    """Number of the shot already decided at this moment of this recording, if any."""
    if p.get("time") is None or p.get("live") or str(p.get("origin", "")).isdecimal() or p.get("origin") in (None, "", "vdo"):
        return None  # A live source cannot show the same moment twice.
    return next(
        (
            r["number"]
            for r in score(m)["shots"]
            for e in [m["events"][r["event_index"]]]
            if e.get("origin") == p["origin"] and not e.get("live") and abs((e.get("time") or -9) - p["time"]) < 1
        ),
        None,
    )


def guessed_foul(p, row):
    return row["foul"] if row and p.get("kind") == "Auto" and row["foul"] in GUESSED else ""


def needs_result(m, p):
    """SBA rules: when no ball went down, only the operator can say what the shot was."""
    return sba(m) and not (p.get("pending") or p.get("pots") or p.get("scratch"))


def nine_back(m, p, row):
    """SBA rules: the operator says that a 9 potted on a foul goes back on the table."""
    return bool(sba(m) and row and row.get("respot"))


def note(m, action, original, number):
    """Audit trail. Paths and clip timing stay out; they are large and never edited."""
    kept = {k: v for k, v in bare(original).items() if k != "call"}
    m["edits"].append(
        dict(
            action=action,
            event=json.dumps(kept),
            number=number,
            at=datetime.now().isoformat(timespec="seconds"),
            by=access.who(),
        )
    )


def bare(call):
    """A camera call without its large parts, which its decided shot keeps."""
    return {k: v for k, v in call.items() if k not in ("paths", "clip_times")}


def oldest(m, capture_id):
    """The next call to decide. Later calls depend on it, so they have to wait."""
    calls = m.get("proposals", [])
    if not any(p["capture_id"] == capture_id for p in calls):
        raise ValueError("This call was already decided")
    if calls[0]["capture_id"] != capture_id:
        raise ValueError("Decide the oldest call first")
    return calls[0]


def completed(events, index):
    if (
        not 0 <= index < len(events)
        or events[index].get("pending")
        or "turn" in events[index]
        or events[index].get("pass")
    ):
        raise ValueError("Select a completed shot")
    return events[index]


def sba(m):
    return m.get("profile") == sba_policy.PROFILE


def shot_facts(m, d, left, breaking):
    """Validate what an operator says happened, for a new, corrected or edited shot."""
    kind = d["kind"]
    if kind not in FOULS + (["Legal"] + sba_policy.NO_POT if sba(m) else ["Legal", "Safety", "Push-out", "Auto"]):
        raise ValueError("Invalid decision")
    pots = [int(n) for n in d.get("pots", [])]
    if not set(pots) <= set(left):
        raise ValueError("Ball already pocketed")
    if sba(m):
        sba_policy.check(kind, pots, breaking, FOULS, d.get("respot"))
    first, rails = d.get("first"), d.get("rails")
    if first is not None and first not in left:
        raise ValueError("Invalid contact")
    if rails is not None and rails not in range(11):
        raise ValueError("Invalid rail count")
    e = dict(kind=kind, pots=pots, first=first, rails=rails)
    if d.get("player") is not None:
        if d["player"] not in range(len(m["players"])):
            raise ValueError("Invalid player")
        e["player"] = d["player"]
    return e


def rephase(m):
    """Match the phase to the ledger after an older shot changes."""
    s = score(m)
    if s["winner"] is not None:
        set_phase(m, "final")
    elif m.get("phase") in ("final", "break"):
        set_phase(m, "break" if s["breaking"] and s["racks"] else "playing")


def conflicts(m, s):
    """Shots that claim a ball the ledger no longer has on the table, after an edit."""
    return [
        r["number"]
        for r in s["shots"]
        if not m["events"][r["event_index"]].get("pending")
        and not r.get("blocked")
        and ", ".join(map(str, sorted(set(m["events"][r["event_index"]].get("pots", [])))))
        != r["balls"]
    ]


def shirt(p):
    """The colour to look for: what the camera calls this shirt, else its own name."""
    return p.get("seen") or p["kit"]


def apply(m, e, state=None):
    """Add one shot to the ledger in memory. Returns the state before and after it."""
    state = state or score(m)
    if state["winner"] is not None:
        raise ValueError("Match complete")
    if e.get("source") == "Camera" and not m.get("auto_assign", True):
        e["source"] = "Turn order"
    if e.get("source") == "Camera":
        found = [
            i
            for i, p in enumerate(m["players"])
            if shirt(p) == e.get("kit") and shirt(p) and shirt(p) != "unknown"
        ]
        if len(found) == 1:
            # Turn order names the shooter. A shirt can be misread, so it only gives a warning.
            # The one exception is who breaks first, when the operator left that to the camera.
            if not m["events"] and m.get("auto_break", False):
                e["player"] = found[0]
            e["mismatch"] = found[0] != state["current"]
            e["source"] = ("Jersey " if "player" in e else "Turn order · ") + e["kit"]
        else:
            e["source"] = "Turn order"
    m["events"].append(e)
    try:
        return state, score(m)
    except ValueError:
        m["events"].pop()
        raise


def append(m, e):
    """Record a decided shot. Camera calls get here only through an operator."""
    before, after = apply(m, e)
    if after["winner"] is not None:
        set_phase(m, "final")
    elif len(after["racks"]) > len(before["racks"]) and not m.get("proposals"):
        set_phase(m, "break")  # With calls still waiting, the next rack is already running.
    persist(m)


def identify(m, colors):
    # Never overwrite a manually selected player or choose between same-kit profiles.
    profiles = read(STORE / "profiles.json", [])
    players = m["players"]
    used = {p["id"] for p in players if p.get("id")}
    colors = [k for k in colors if k not in [shirt(p) for p in players if p.get("id")]]
    empty = [i for i, p in enumerate(players) if not p.get("id")]
    if len(colors) > len(empty):
        return
    for i in empty:
        kit = players[i]["kit"]
        if not kit:
            reserved = {shirt(p) for p in players if shirt(p)}
            kit = next((k for k in colors if k not in reserved), "")
        if not kit or kit not in colors or sum(shirt(p) == kit for p in players) > 1:
            continue
        colors.remove(kit)
        players[i]["kit"] = kit
        found = [p for p in profiles if p["kit"] == kit and p["id"] not in used]
        if len(found) == 1:
            players[i] = found[0].copy()
            used.add(found[0]["id"])
        else:
            players[i]["name"] = kit.title() + " · " + str(i + 1)


def on_rack(key, event, t, colors):
    with lock:
        m = load(key)
        if not m or stop.is_set():
            return
        if not m.get("locked_at") and not m["events"] and m.get("auto_assign", True):
            identify(m, colors)
        if event == "lifted":
            if m.get("phase") == "playing":
                return  # already counted
            m.setdefault("started_at", t)
            m.setdefault("rack_times", []).append(t)
        set_phase(m, "playing" if event == "lifted" else "preparing")
        m["observed"] = colors
        persist(m)


def camera_event(m, e):
    """Queue what the camera saw. Nothing here can change the ledger or the public score."""
    state = score(m)
    if m.get("phase", "playing") != "playing" or state["winner"] is not None:
        return
    if e.get("seen_again"):
        if e["seen_again"] in table(m, state)["watched"]:
            m.setdefault("seen_again", {}).setdefault(str(e["seen_again"]), e["time"])
            persist(m)
        return
    e.setdefault("recorded_at", datetime.now().isoformat(timespec="seconds"))
    calls = m.setdefault("proposals", [])
    if e.get("pending"):
        calls.append(e)
        persist(m)
        return
    index = next(
        (
            i
            for i, p in enumerate(calls)
            if p.get("pending") and p["capture_id"] == e.get("capture_id")
        ),
        None,
    )
    if index is None:
        return  # An operator has already decided this shot.
    if e.get("entry"):
        if e.get("unsure_yellow"):
            calls[index]["unsure_yellow"] = e["unsure_yellow"]
        entries = calls[index].setdefault("pocket_entries", {})
        if e["pocket"]:
            entries[e["entry"]] = [e["pocket"], e["time"]]
        else:
            entries.pop(e["entry"], None)
    else:
        if placed(m, e):
            calls.pop(index)
            persist(m)
            access.record(m["key"], "placed", time=e.get("time"))
            return
        if m.get("push_pending"):
            e["kind"], m["push_pending"] = "Push-out", False
        calls[index] = e
    persist(m)


def placed(m, e):
    """Not a shot: nothing moved, or only the cue ball while a player may put it somewhere."""
    if "paths" not in e or e.get("pots") or e.get("scratch") or e.get("edge") or e.get("lost"):
        return False
    ahead = forecast(m)[0]
    return not e["paths"] or set(e["paths"]) == {"cue_ball"} and (ahead["hand"] or ahead["breaking"])


def fingerprint(name):
    """Model name and the start of its SHA-256, so a disputed call can be traced."""
    path = ROOT / "models" / name
    return f"{name} {hashlib.sha256(path.read_bytes()).hexdigest()[:8]}" if path.is_file() else name


def performance(chosen):
    """The settings that decide how fast this computer can look."""
    return {k: chosen[k] for k in ("model", "size", "device", "people")}


def allowed(cfg):
    """Camera calls need a source that passed its check. A live camera needs a new one each time."""
    now = dict(live=cfg["live"], sources=cfg["chosen"], settings=performance(cfg["settings"]))
    same = setup_check and all(setup_check[k] == v for k, v in now.items())
    if same and setup_check["level"] == "red":
        raise ValueError("This source did not pass the setup check. Score by hand, or fix it and check again.")
    if cfg["live"] and not same:
        raise ValueError("Run the setup check for this camera and these settings first.")


def look(live):
    """Collect one picture per source. Runs in its own thread, because cameras open slowly."""
    try:
        from scripts import source_list

        if live:
            listed = source_list.cameras()
        elif SIMULATION:
            listed = source_list.simulated()
        else:
            listed = source_list.recordings(ROOT / "videos", recorded())
        for one in listed:
            with lock:
                pictures[one["id"]] = one.pop("jpeg")
                found["items"].append(one)
    except Exception as exc:
        with lock:
            found["problem"] = str(exc)[:180]
    finally:
        with lock:
            found["busy"] = False


def recorded():
    folder = ROOT / "videos"
    return sorted(p.name for p in folder.iterdir() if p.suffix.lower() in VIDEOS) if folder.is_dir() else []


def capture(config, key):
    global setup_check
    diagnostic = config.get("diagnostic", False)
    chosen = config.get("chosen") or [Path(str(s)).name for s in config["sources"]]
    config["labels"] = labels
    if key:
        config["rack_event"] = lambda e, t, c: on_rack(key, e, t, c)

    def publish(frame, crops, aim, t, moving):
        away = (config.get("metrics") or {}).get("lost")
        with lock:
            session["crops"].update(crops)
            session.update(
                frame=frame,
                aim=aim,
                seconds=t,
                moving=moving,
                status="Checking the source"
                if diagnostic
                else "Camera lost"
                if away == "lost"
                else "Checking the camera"
                if away
                else "Tracking"
                if key
                else "Scanning",
                metrics=config.get("metrics"),
            )

    def record(e):
        if diagnostic or not key:
            return
        if e.get("camera"):
            access.record(key, e["camera"], time=e["time"])
            return
        if e.get("pending") or e.get("kind"):
            e.update(origin=origin, model=model, live=bool(config.get("live")))
        with lock:
            if e.get("pending"):
                session["moving"] = True
            camera_event(load(key), e)

    origin = model = None
    status = (
        "Setup check complete" if diagnostic else "Stopped" if key else "Scan complete"
    )
    try:
        from arena_capture import run

        names = config.get("names", {})
        origin = " + ".join(names.get(s) or s for s in chosen)
        model = "simulated" if config.get("simulation") else fingerprint(config["settings"]["model"])
        run(config, stop, publish, record, not key and not diagnostic)
    except EOFError:
        status = "Recording ended"
    except Exception as exc:
        import traceback

        traceback.print_exc()
        status = "Capture error · " + str(exc)[:180]
    finally:
        with lock:
            if diagnostic and stop.is_set():
                status = "Setup check stopped"
            elif diagnostic:
                checker = config.get("checker")
                report = checker.report() if checker and not status.startswith("Capture error") else dict(
                    level="red",
                    offer=None,
                    lines=[dict(key="view", name="Source", level="red", text=status.split(" · ", 1)[-1],
                                fix="Check the cable and that no other program is using this camera."
                                if checker else "Score by hand on this computer.")],
                )
                setup_check = dict(report, live=config["live"], sources=chosen,
                                   settings=performance(config["settings"]))
            session.update(status=status, running=False, moving=False, aim=None)


class BrowserFeed:
    failed = None
    last = None

    def close(self):
        self.last = None


def view_id():
    value = read(ROOT / ".local" / "vdo.json", {}).get("view", "")
    return value if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) else ""


@bp.get("/vdo")
def vdo():
    # The viewer link works like a password, so it stays on the desk computer.
    return jsonify(view="" if g.network else view_id())


@bp.post("/vdo/frame")
def receive():
    if (
        request.headers.get("Origin") != request.host_url.rstrip("/")
        or request.mimetype != "image/jpeg"
    ):
        abort(403)
    if not 0 < (request.content_length or 0) <= 3000000:
        abort(413)
    with lock:
        feed = session.get("receiver")
        if (
            not session["running"]
            or feed is None
            or request.headers.get("X-Session") != session.get("token")
        ):
            abort(409)
    import cv2
    import numpy as np

    frame = cv2.imdecode(np.frombuffer(request.get_data(), np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        abort(400)
    feed.last = (feed.last[0] + 1 if feed.last else 1, time.monotonic(), frame)
    return "", 204


@bp.post("/recording")
def recording():
    """Add a local video. It gets its name only after its first picture could be read."""
    import cv2
    from werkzeug.utils import secure_filename

    name = secure_filename(request.args.get("name", ""))
    kind = Path(name).suffix.lower()
    if SIMULATION:
        return jsonify(error="The practice desk only plays its own scenes"), 400
    if request.headers.get("X-Desk") != "recording" or kind not in VIDEOS:
        return jsonify(error="Choose a video file: " + ", ".join(VIDEOS)), 400
    folder = ROOT / "videos"
    folder.mkdir(exist_ok=True)
    if not request.content_length or request.content_length > shutil.disk_usage(folder).free - 1024**3:
        return jsonify(error="There is not enough free disk space for this video"), 413
    name = Path(name).stem[:70] + "-" + uuid.uuid4().hex[:12] + kind
    part = folder / (name + ".part")
    try:
        with part.open("xb") as out:
            shutil.copyfileobj(request.stream, out, 1024**2)
        if part.stat().st_size != request.content_length:
            return jsonify(error="The copy was interrupted. Try again."), 400
        with part.open("rb") as start:
            if start.read(12).lstrip().startswith((b"#", b"<")):  # a playlist could open other addresses
                return jsonify(error="This is not a video"), 400
        video = cv2.VideoCapture(str(part), cv2.CAP_FFMPEG)
        try:
            if not video.read()[0]:
                return jsonify(error="This video cannot be read"), 400
        finally:
            video.release()
        part.rename(folder / name)
        return jsonify(name=name)
    finally:
        part.unlink(missing_ok=True)


@bp.get("/config")
def configuration():
    return jsonify(numbers=NUMBERS, choices=CHOICES, defaults=DEFAULTS, presets=PRESETS)


@bp.get("/media/<key>/<clip>/<int:index>")
def media(key, clip, index):
    if not all(re.fullmatch("[0-9a-f]{32}", s) for s in (key, clip)) or index >= 180:
        abort(404)
    path = STORE / "media" / key / clip / f"{index}.jpg"
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg", max_age=86400)


def revision(m):
    """Grows with every operator change to the ledger, and never with a camera event."""
    return len(m["events"]) + 2 * len(m["edits"])


def decided(m, e, action):
    """Stamp who changed the shot and which revision made it public."""
    e.setdefault("event_id", e.get("capture_id") or uuid.uuid4().hex)
    e["decision"] = dict(
        action=action,
        at=datetime.now().isoformat(timespec="seconds"),
        revision=revision(m) + 1,
        by=access.who(),
    )
    return e


def public(m):
    """The confirmed match. Waiting camera calls never appear here."""
    s = score(m)
    for row in s["shots"]:
        e = m["events"][row["event_index"]]
        decision = e.get("decision", {})
        if not isinstance(decision, dict):  # the sba/v1.2 desk saved a word here
            decision = {}
        row.update(
            event_id=e.get("event_id"),
            status=decision.get("action", "confirmed" if e.get("reviewed") else "recorded"),
            revision=decision.get("revision"),
            by=decision.get("by"),
            model=e.get("model"),
            origin=e.get("origin"),
        )
    hidden = ("events", "proposals", "seen_again", "last_rejected", "last_change")
    return (
        {k: v for k, v in m.items() if k not in hidden}
        | s
        | dict(
            conflicts=conflicts(m, s),
            revision=revision(m),
            simulation=bool(m.get("simulation")),
        )
    )


@bp.get("/public")
def public_score():
    """Everything the broadcast page may know. No waiting calls, settings, profiles or sources."""
    with lock:
        if request.args.get("id") and g.role == "view" and request.args["id"] != current():
            abort(403)  # viewers follow the current match only
        m = load(request.args.get("id"))
        live = watched() and not request.args.get("id")
        shown = None
        if m:
            p = public(m)
            # Matches from an older desk can still hold open or unreviewed camera calls.
            rows = [r for r in p["shots"] if not r.get("capture_id") and not r["review"]]
            keep = ("score", "rack", "phase", "winner", "current", "remaining", "hand", "stats",
                    "simulation", "revision", "race_to")
            person = ("name", "nickname", "team", "nationality", "photo", "kit", "identifier")
            shown = {k: p.get(k) for k in keep} | dict(
                venue=m.get("venue", ""),
                look={k: m.get("settings", {}).get(k) for k in ("accent", "rotation")},
                players=[{k: x.get(k, "") for k in person} for x in m["players"]],
                last={k: rows[-1][k] for k in ("number", "player", "result", "balls")}
                if rows
                else None,
            )
        return jsonify(
            match=shown,
            running=bool(live),
            seconds=session.get("seconds"),
            clean=bool(labels["clean"]),
        )


@bp.get("/state")
def state():
    with lock:
        m = load(request.args.get("id"))
        history, damaged = matches()
        info = {
            k: v
            for k, v in session.items()
            if k not in ("frame", "crops", "receiver", "token")
        }
        return jsonify(
            **info,
            labels=labels,
            confirmation_required=True,
            simulation=SIMULATION,
            access=dict(operator=g.operator, here=not g.network, problem=access.problem or backup_problem,
                        asking=len(access.asking) if not g.network else 0),
            check=setup_check,
            found=found,
            queue=queue_view(m) if m and not request.args.get("id") else [],
            seen_again=m.get("seen_again", {}) if m and not request.args.get("id") else {},
            guided=True,
            kits=list(session["crops"]),
            profiles=read(STORE / "profiles.json", []),
            history=history,
            damaged=damaged,
            match=public(m) if m else None,
        )


@bp.get("/program")
def program():
    allowed_still, viewer = access.still_allowed(), g.role == "view"

    def ready():
        """Viewers see the camera of the current match, never the setup."""
        return session["running"] and not (
            viewer and (active_config.get("diagnostic") or active_config.get("key") != current())
        )

    with lock:
        if viewer and not ready():
            abort(403)
        if g.network and len(watching) >= 8:
            return "Too many screens show the camera", 503
        place = object()
        if g.network:
            watching.add(place)

    def stream():
        last, sent, asked = None, 0, time.monotonic()
        while True:
            now = time.monotonic()
            with lock:
                frame = session.get("frame")
                if not ready():
                    return
            if now - asked > 1:
                asked = now
                if not allowed_still():
                    return
            if frame and (frame is not last or now - sent > 2):  # a repeat shows whether the viewer left
                last, sent = frame, now
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
            time.sleep(0.04)

    response = Response(
        stream(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store"},
    )
    response.call_on_close(lambda: watching.discard(place))
    return response


@bp.get("/image/<name>")
def image(name):
    with lock:
        data = session.get("frame") if name == "frame" else session["crops"].get(name)
        return Response(
            data,
            status=200 if data else 204,
            mimetype="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )


@bp.get("/source")
def source():
    """The small picture of one source."""
    with lock:
        data = pictures.get(request.args.get("id"))
    return Response(data, status=200 if data else 204, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


def sources(d):
    live = bool(d.get("live"))
    src = d.get("sources", [])
    if SIMULATION and src:
        if live or len(src) != 1 or src[0] not in simulation.SCENES:
            raise ValueError("Simulation mode only plays simulated sources")
        start = float(d.get("start", 0))
        if not 0 <= start < 86400:
            raise ValueError("Invalid start time")
        return dict(live=False, start=start, sources=src, simulation=simulation.Source(src[0], start))
    if src == ["vdo"] and view_id():
        return dict(live=True, start=0, sources=src, receiver=BrowserFeed())
    if len(src) > 2 or len(set(src)) != len(src):
        raise ValueError("Choose distinct sources")
    for name in src:
        if live:
            if not name.isdecimal() or int(name) > 32:
                raise ValueError("Use camera indexes 0–32")
        elif (
            Path(name).name != name
            or not (ROOT / "videos" / name).is_file()
            or Path(name).suffix.lower() not in (".mp4", ".mov", ".avi", ".mkv")
        ):
            raise ValueError("Unknown recording")
    t = float(d.get("start", 0))
    if not 0 <= t < 86400:
        raise ValueError("Invalid start time")
    return dict(
        live=live,
        start=0 if live else t,
        sources=src if live else [str(ROOT / "videos" / s) for s in src],
    )


def register(rows, allow_auto=False):
    profiles = read(STORE / "profiles.json", [])
    if len(rows) not in (2, 4) and not (len(rows) == 1 and not allow_auto):
        raise ValueError("Select two or four players")
    players = []
    for i, row in enumerate(rows):
        name = row.get("name", "").strip()[:60] or "Player " + str(i + 1)
        kit = row.get("kit", "").strip().lower()[:30]
        seen = str(row.get("seen", "")).strip().lower()[:30]
        seen = {"seen": seen} if seen else {}  # belongs to this match, not to the profile
        old = next((p for p in profiles if p["id"] == row.get("id")), None)
        if (
            allow_auto
            and not old
            and not any(
                str(row.get(k, "")).strip()
                for k in (
                    "name",
                    "identifier",
                    "photo",
                    "nickname",
                    "team",
                    "nationality",
                )
            )
        ):
            players.append(dict(id="", kit=kit, name=name, identifier="", **seen))
            continue
        if old is None:
            if row.get("id"):
                raise ValueError("Unknown player ID")
            old = dict(id=f"SHK-{len(profiles) + 1:04d}")
            profiles.append(old)
        if any(p["id"] == old["id"] for p in players):
            raise ValueError("Select different profiles")
        old.update(
            name=name, kit=kit, identifier=row.get("identifier", "").strip()[:50]
        )
        for k in ("nickname", "team", "nationality", "photo"):
            value = row.get(k, old.get(k, "")).strip()[:60]
            if (
                k == "photo"
                and value
                and (
                    not re.fullmatch("[a-f0-9]{32}", value)
                    or not (STORE / "photos" / (value + ".jpg")).is_file()
                )
            ):
                raise ValueError("Unknown portrait")
            old[k] = value
        players.append(old | seen)
    save(STORE / "profiles.json", profiles, sure=True)
    return players


def affected(m, op, d):
    """The shot that a decision was about, for the record."""
    shots = score(m)["shots"]
    if op in ("confirm", "shot"):
        row = shots[-1]
    elif op in ("edit", "review"):
        row = next((r for r in shots if r["event_index"] == int(d["index"])), None)
    elif op in ("reject", "remove", "undo") and m["edits"]:
        change = m["edits"][-1]
        e = json.loads(change["event"])
        if "pots" not in e:  # a turn or a pass
            return {}
        return dict(shot=change["number"], balls=", ".join(map(str, e["pots"])), result=change["action"])
    else:
        return {}
    return dict(shot=row["number"], balls=row["balls"], result=row["result"], player=row["player"]) if row else {}


@bp.post("/action")
def action():
    d = request.get_json()
    if not isinstance(d, dict):
        abort(400)
    op = d.get("op")
    with lock:
        answer = act(d, op)
        if isinstance(answer, tuple) or op in ("look", "scan", "diagnostic"):
            return answer
        if m := load(d["id"] if op == "restore" else None):
            back_up(m)
            about = affected(m, op, d)
            access.record(m["key"], op, score="–".join(map(str, score(m)["score"])), revision=revision(m), **about)
        return answer


def act(d, op):
    with lock:
        try:
            if op == "stop":
                stop.set()
                return jsonify(ok=True)
            if op in ("look", "scan", "start", "resume", "diagnostic", "reopen"):
                if session["running"]:
                    raise ValueError("Stop the active feed first")
                if found["busy"]:
                    raise ValueError("Wait until all sources have been listed")
            if op == "look":
                live = bool(d.get("live"))
                if live and SIMULATION:
                    raise ValueError("Simulation mode only plays simulated sources")
                pictures.clear()
                found.clear()
                found.update(busy=True, live=live, items=[])
                threading.Thread(target=look, args=(live,), daemon=True, name="look").start()
                return jsonify(ok=True)
            if op == "restore":
                restore(d.get("id"))
                return jsonify(ok=True)
            if op == "reopen":
                if not any(h["key"] == d.get("id") and h["open"] for h in matches()[0]):
                    raise ValueError("Choose a match that is not finished")
                save(STORE / "current.json", d["id"], sure=True)
                session.clear()
                session.update(running=False, status="Ready", crops={})
                return jsonify(ok=True)
            if op in ("scan", "start", "resume", "diagnostic"):
                if g.network and d.get("sources") == ["vdo"]:
                    raise ValueError("Start a VDO.Ninja source on the desk computer")
                cfg = sources(d)
                cfg["chosen"] = list(d.get("sources", []))
                cfg["names"] = {
                    str(k): v.strip()[:40] for k, v in d.get("names", {}).items() if isinstance(v, str)
                }
                chosen = cfg["settings"] = settings(d.get("settings", {}))
                points = d.get("calibration")
                if points is not None:
                    if (
                        not isinstance(points, list)
                        or len(points) != 6
                        or not all(
                            isinstance(p, list)
                            and len(p) == 2
                            and all(type(x) in (int, float) and 0 <= x <= 1 for x in p)
                            for p in points
                        )
                    ):
                        raise ValueError("Expected six calibrated pockets")
                    cfg["calibration"] = points
                cfg["diagnostic"] = op == "diagnostic"
                key = None
                if op == "start" and cfg["sources"]:
                    allowed(cfg)
                if op == "start":
                    if len(d["players"]) not in (2, 4):
                        raise ValueError("Choose singles or doubles")
                    if d.get("confirmed") is not True:
                        raise ValueError(
                            "Review and confirm the players before starting"
                        )
                    if any(
                        not isinstance(row.get("name"), str) or not row["name"].strip()
                        for row in d["players"]
                    ):
                        raise ValueError("Select or name every player before locking")
                    race = d.get("race_to", RACE)
                    if type(race) is not int or not 1 <= race <= LONGEST_RACE:
                        raise ValueError(f"Choose a race from 1 to {LONGEST_RACE} racks")
                    profile = d.get("profile") or ""
                    if profile not in ("", sba_policy.PROFILE):
                        raise ValueError("Unknown rules. Choose the usual rules or SBA 1.2.")
                    if profile and len(d["players"]) != 2:
                        raise ValueError("SBA rules are for singles")
                    armed = bool(
                        d.get("arm") and cfg["sources"] and d.get("break_start", True)
                    )
                    key = uuid.uuid4().hex
                    m = dict(
                        key=key,
                        date=datetime.now().strftime("%Y-%m-%d %H:%M"),
                        auto_assign=bool(d.get("auto_assign", True)),
                        settings=cfg["settings"],
                        calibration=points,
                        venue=str(d.get("venue", ""))[:80],
                        table=str(d.get("table", ""))[:40],
                        players=register(d["players"]),
                        locked_at=datetime.now().isoformat(timespec="seconds"),
                        phase="waiting" if armed else "playing",
                        armed=armed,
                        race_to=race,
                        profile=profile,
                        events=[],
                        edits=[],
                        break_start=d.get("break_start", True),
                        auto_break=d.get("auto_break", False),
                        source=d.get("sources", []),
                        simulation=SIMULATION,
                    )
                    persist(m)
                    save(STORE / "current.json", key, sure=True)
                elif op == "resume":
                    m = load()
                    if not m or score(m)["winner"] is not None:
                        raise ValueError("Choose a current match")
                    key = m["key"]
                    # The computer may need a lighter setting. How shots are judged stays the same.
                    speed = {k: v for k, v in performance(chosen).items() if k in d.get("settings", {})}
                    cfg["settings"] = settings(m.get("settings", {}) | speed)
                    if cfg["sources"]:
                        allowed(cfg)
                        if cfg["chosen"] != m.get("source"):
                            m.update(source=cfg["chosen"], calibration=points)
                        elif m.get("calibration"):
                            cfg["calibration"] = m["calibration"]
                        m["settings"] = cfg["settings"]
                        persist(m)
                if cfg["sources"]:
                    if key:
                        cfg["phase"] = m.get("phase", "playing")
                        cfg["key"] = key
                        cfg["media_root"] = STORE / "media" / key
                        cfg.update(table(m, score(m)))
                    global active_config, setup_check
                    active_config = cfg
                    if key and cfg["live"]:
                        setup_check = None  # used up
                    stop.clear()
                    session.clear()
                    session.update(
                        running=True,
                        status="Loading models",
                        source_kind="Simulation" if SIMULATION else "Live camera" if cfg["live"] else "Recording",
                        crops={},
                        target_fps=cfg["settings"]["fps"],
                    )
                    if "receiver" in cfg:
                        session.update(
                            receiver=cfg["receiver"],
                            token=uuid.uuid4().hex,
                            status="Waiting for VDO.Ninja",
                        )
                    threading.Thread(
                        target=capture, args=(cfg, key), daemon=True, name="capture"
                    ).start()
                elif not key:
                    raise ValueError("Select a video or camera")
                else:
                    session.update(
                        status="Manual scoring", frame=None, crops={}, seconds=0
                    )
                return jsonify(
                    ok=True, token=session.get("token") if "receiver" in cfg else None
                )
            m = load()
            if not m or m["key"] != d.get("key"):
                raise ValueError("Refresh the active match")
            if d.get("revision", revision(m)) != revision(m):
                return jsonify(
                    error="The match changed on another screen or by an earlier click. "
                    "Check it, then try again."
                ), 409
            s = score(m)
            events = m["events"]
            if op == "play" and s["winner"] is None:
                set_phase(m, "playing")
                m.setdefault("started_at", session.get("seconds", 0))
            elif op == "auto_assign":
                if type(d.get("enabled")) is not bool:
                    raise ValueError("Choose automatic or manual assignment")
                m["auto_assign"] = d["enabled"]
            elif op == "assign":
                if m.get("locked_at") or s["shots"]:
                    raise ValueError("Player identities are locked for this match")
                i = int(d["player"])
                if i not in range(len(m["players"])):
                    raise ValueError("Invalid player")
                profile = next(
                    (
                        x
                        for x in read(STORE / "profiles.json", [])
                        if x["id"] == d["id"]
                    ),
                    None,
                )
                if not profile or any(
                    p["id"] == profile["id"]
                    for j, p in enumerate(m["players"])
                    if i != j
                ):
                    raise ValueError("Choose a different profile")
                m["players"][i] = profile
            elif op == "review" and sba(m):
                raise ValueError("Edit the shot to decide it")
            elif op == "review":
                index = int(d["index"])
                original = completed(events, index)
                if original.get("reviewed"):
                    raise ValueError("Shot already reviewed")
                decision = d.get("decision")
                row = next(r for r in s["shots"] if r["event_index"] == index)
                if decision == "Safety":
                    if row["result"] != "Miss" or row["shot"] == "Break":
                        raise ValueError(
                            "Only a non-break miss can be marked as safety"
                        )
                    events[index] = decided(m, dict(original, kind="Safety", reviewed=True), "edited")
                elif decision == "Accept":
                    events[index] = decided(m, dict(original, reviewed=True), "confirmed")
                else:
                    raise ValueError("Invalid review")
                m["edits"].append(
                    dict(
                        action=decision,
                        event=json.dumps(original),
                        number=row["number"],
                        at=datetime.now().isoformat(timespec="seconds"),
                        by=access.who(),
                    )
                )
                m["last_change"] = dict(op="edit", index=index, event=original, revision=revision(m))
            elif op == "confirm":
                p = oldest(m, d["id"])
                if p.get("pending"):
                    raise ValueError("This shot has no result yet. Correct or reject it.")
                call = forecast(m)[1][0]
                if call["error"]:
                    raise ValueError(call["error"])
                if call["asks"]:
                    raise ValueError("Answer the camera's question first")
                if needs_result(m, p):
                    sba_policy.check("Legal", [], s["breaking"], FOULS, None)
                if nine_back(m, p, call["row"]):
                    sba_policy.check("Scratch", [9], s["breaking"], FOULS, d.get("respot"))
                e = dict(p, reviewed=True, call=bare(p))
                guess = guessed_foul(p, call["row"])
                if guess and type(d.get("foul")) is not bool:
                    raise ValueError("Choose foul or no foul")
                if guess and not d["foul"]:
                    e.update(kind="Legal", first=None, rails=None)
                elif p["kind"] == "Auto":
                    # Store the decision, so later edits cannot judge the evidence again.
                    e["kind"] = call["row"]["foul"] or "Legal"
                m["proposals"].pop(0)
                note(m, "Confirmed", p, len(s["shots"]) + 1)
                decided(m, e, "confirmed")
                append(m, e)
                return jsonify(ok=True)
            elif op == "reject":
                p = next((p for p in m.get("proposals", []) if p["capture_id"] == d["id"]), None)
                if p is None:
                    raise ValueError("This call was already decided")
                position = m["proposals"].index(p)
                m["proposals"].remove(p)
                note(m, "Rejected", p, None)
                if p.get("kind") == "Push-out" and s["push"]:  # The declared push-out is still to come.
                    later = m["proposals"][position] if position < len(m["proposals"]) else {}
                    if later.get("kind") == "Auto":
                        later["kind"] = "Push-out"
                    else:
                        m["push_pending"] = True
                m["last_rejected"] = dict(call=p, position=position, revision=revision(m))
            elif op == "dismiss":
                m.get("seen_again", {}).pop(str(int(d["ball"])), None)
            elif op in ("edit", "remove"):
                index = int(d["index"])
                original = completed(events, index)
                number = next(
                    (r["number"] for r in s["shots"] if r["event_index"] == index), None
                )
                if op == "remove":
                    events.pop(index)
                    note(m, "Removed", original, number)
                    m["last_change"] = dict(op=op, index=index, event=original, revision=revision(m))
                else:
                    before = score(dict(m, events=events[:index]))
                    if any(r.get("blocked") for r in before["shots"]):
                        raise ValueError("Decide the earlier held shot first")
                    facts = shot_facts(m, d, before["remaining"], before["breaking"])
                    e = dict(
                        original, source="Manual review", reviewed=True, estimated=False,
                        scratch=False, mismatch=False,
                    )
                    e.update(facts)
                    e["pocket_entries"] = {
                        k: v
                        for k, v in original.get("pocket_entries", {}).items()
                        if k in [f"{n}_ball" for n in facts["pots"]]
                    }
                    events[index] = e
                    note(m, "Edited", original, number)
                    e["decision"] = dict(decided(m, e, "edited")["decision"], revision=revision(m))
                    m["last_change"] = dict(op=op, index=index, event=original, revision=revision(m))
                rephase(m)
            elif op == "undo" and m.get("last_rejected", {}).get("revision") == revision(m):
                # The latest action was a reject, so give that call back and nothing else.
                back = m.pop("last_rejected")
                m["proposals"].insert(back["position"], back["call"])
                note(m, "Undo reject", back["call"], None)
                if back["call"].get("kind") == "Push-out":
                    m["push_pending"] = False
                    for later in m["proposals"][back["position"] + 1 :]:
                        if later.get("kind") == "Push-out":
                            later["kind"] = "Auto"
            elif op == "undo" and m.get("last_change", {}).get("revision") == revision(m):
                # The latest action changed an earlier shot, so put that shot back and nothing else.
                back = m.pop("last_change")
                index = back["index"]
                number = next((r["number"] for r in s["shots"] if r["event_index"] == index), None)
                note(m, "Undo " + back["op"], events[index] if back["op"] == "edit" else back["event"], number)
                events[index : index + (back["op"] == "edit")] = [back["event"]]
                rephase(m)
            elif op == "undo":
                if not events:
                    raise ValueError("No events")
                set_phase(m, "playing")
                e = events.pop()
                note(m, "Undo", e, len(s["shots"]))
                if e.get("call"):  # The camera call waits for a decision again.
                    large = {k: e[k] for k in ("paths", "clip_times") if k in e}
                    m.setdefault("proposals", []).insert(0, dict(e["call"], **large))
                m["push_pending"] = False
            elif op == "push" and s["push"]:
                m["push_pending"] = not m.get("push_pending", False)
            elif op == "pass" and s["choice"]:
                events.append({"pass": True})
            elif op == "turn" and d["player"] in range(len(m["players"])):
                events.append({"turn": d["player"]})
            elif op == "shot":
                if m.get("phase") in ("waiting", "preparing"):
                    raise ValueError("Wait for lift or start now")
                if m.get("phase") == "break":
                    set_phase(m, "playing")
                if any(r.get("blocked") and not r.get("capture_id") for r in s["shots"]):
                    raise ValueError("Decide the held shots of the older desk first: edit them in the match details")
                e = dict(
                    shot_facts(m, d, s["remaining"], s["breaking"]),
                    time=session.get("seconds")
                    if session.get("status") != "Manual scoring"
                    else None,
                    recorded_at=datetime.now().isoformat(timespec="seconds"),
                )
                if e["kind"] != "Auto":
                    e["reviewed"] = True  # The operator stated the result.
                calls = m.get("proposals", [])
                push = False
                if d.get("resolve") and any(p["capture_id"] == d["resolve"] for p in calls):
                    p = oldest(m, d["resolve"])
                    if "open" in d and bool(d["open"]) != bool(p.get("pending")):
                        raise ValueError("The camera just finished this shot. Look at the call again, then save.")
                    push = not p.get("pending") and m.get("push_pending", False)
                    e.update(
                        {
                            k: p[k]
                            for k in (
                                "time", "aim", "seconds", "duration", "confidence", "clip",
                                "clip_times", "paths", "recorded_at", "origin", "model", "live", "capture_id",
                            )
                            if k in p
                        },
                        source="Manual review",
                        reviewed=True,
                        call=bare(p),
                        edge_down=sorted(set(p.get("edge", [])) & set(e["pots"])),
                        pocket_entries={
                            k: v
                            for k, v in p.get("pocket_entries", {}).items()
                            if k in [f"{n}_ball" for n in e["pots"]]
                        },
                    )
                    calls.pop(0)
                    note(m, "Corrected", p, len(s["shots"]) + 1)
                elif d.get("resolve"):
                    # Matches saved by an older desk kept the unfinished shot in the ledger.
                    if (
                        not events
                        or not events[-1].get("pending")
                        or events[-1]["capture_id"] != d["resolve"]
                    ):
                        raise ValueError("Shot changed. Review the latest shot first.")
                    original = events.pop()
                    e.update(
                        time=original["time"],
                        source="Manual review",
                        aim=original.get("aim"),
                    )
                    m["edits"].append(
                        dict(action="Reviewed", event=json.dumps(original), by=access.who(),
                             at=datetime.now().isoformat(timespec="seconds"))
                    )
                elif any(not p.get("pending") for p in calls):
                    raise ValueError("Decide the waiting camera calls first")
                m["push_pending"] = push
                decided(m, e, "corrected" if d.get("resolve") else "manual")
                append(m, e)
                return jsonify(ok=True)
            else:
                raise ValueError("Action unavailable")
            persist(m)
            return jsonify(ok=True)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return jsonify(error=str(exc)), 400


@bp.get("/excel/<key>")
def excel(key):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        text = "Excel export needs the openpyxl package on this computer. The match is saved."
        return text, 503, {"Content-Type": "text/plain"}

    with lock:
        m = load(key)
    if not m:
        abort(404)
    s = score(m)
    book = Workbook()
    book.remove(book.active)

    def sheet(name, rows, cols):
        ws = book.create_sheet(name)
        ws.append([k.replace("_", " ").title() for k in cols])
        for r in rows:
            ws.append([r.get(k) for k in cols])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        for c in ws[1]:
            c.font = Font(color="FFFFFF", bold=True)
            c.fill = PatternFill("solid", fgColor="125451")
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for j, column in enumerate(ws.columns, 1):
            ws.column_dimensions[get_column_letter(j)].width = min(
                58, max(len(str(c.value or "")) for c in column) + 5
            )

    sheet(
        "Match Summary",
        [
            dict(
                date=m["date"],
                format="Singles" if len(m["players"]) == 2 else "Scotch doubles",
                locked_at=m.get("locked_at"),
                venue=m.get("venue"),
                table=m.get("table"),
                race_to=s["race_to"],
                team_A=s["score"][0],
                team_B=s["score"][1],
                winner="AB"[s["winner"]] if s["winner"] is not None else "In progress",
            )
        ],
        "date format race_to team_A team_B winner locked_at venue table".split(),
    )
    rows = [
        dict(
            **{k: v for k, v in p.items() if k != "photo"},
            match_side="AB"[i % 2],
            **s["stats"][i],
        )
        for i, p in enumerate(m["players"])
    ]
    sheet("Player Statistics", rows, list(rows[0]))
    sheet("Rack History", s["racks"], "rack winner result score break_run".split())
    sheet(
        "Shot Log",
        s["shots"],
        "rack player id time shot lowest first rails balls result review source seconds aim number foul respot team jersey identifier score_after next_player ball_in_hand score_before duration confidence reviewed recorded_at pocket_details events".split(),
    )
    sheet(
        "Fouls",
        [r for r in s["shots"] if r["foul"]],
        "rack player id time foul respot".split(),
    )
    sheet(
        "Decisions",
        [
            r | {k: d.get(k) for k in ("at", "by")}
            for r in s["shots"]
            for d in [m["events"][r["event_index"]].get("decision")]
            for d in [d if isinstance(d, dict) else {}]
        ]
        + m["edits"],
        "rack player time source result review action event number at by".split(),
    )
    buf = io.BytesIO()
    book.save(buf)
    buf.seek(0)
    return send_file(
        buf, as_attachment=True, download_name="Sharks-" + key[:8] + ".xlsx"
    )


@bp.get("/broadcast")
def broadcast():
    return send_file(ROOT / "broadcast.html")


@bp.post("/vdo")
def set_vdo():
    with lock:
        if session["running"]:
            return jsonify(error="Stop the current feed first"), 409
        link = request.get_json().get("url", "").strip()
        if "://" not in link:
            link = "https://" + link
        try:
            url = urlsplit(link)
            params = parse_qs(url.query, keep_blank_values=True)
            views = params.get("view", [])
            if (
                url.scheme != "https"
                or url.netloc.lower() not in ("vdo.ninja", "www.vdo.ninja")
                or url.path not in ("/", "")
                or len(views) != 1
                or not re.fullmatch("[a-zA-Z0-9_-]{1,100}", views[0])
                or "password" in params
                or "p" in params
            ):
                raise ValueError
        except ValueError:
            return jsonify(error="Use a public https://vdo.ninja/?view=… link"), 400
        save(ROOT / ".local" / "vdo.json", dict(view=views[0]))
        return jsonify(view=views[0])


@bp.post("/labels")
def change_labels():
    opts = request.get_json()
    with lock:
        if not isinstance(opts, dict) or any(
            k not in labels or type(v) != bool for k, v in opts.items()
        ):
            abort(400)
        labels.update(opts)
        return jsonify(labels)


@bp.post("/photo")
def upload():
    from PIL import Image, ImageOps, JpegImagePlugin, PngImagePlugin, WebPImagePlugin

    if request.headers.get("X-Desk") != "portrait":
        abort(403)
    if not 0 < (request.content_length or 0) <= 8 * 1024**2:
        return jsonify(error="Choose a photo under 8 MB"), 413
    try:
        data = request.get_data()
        if data.startswith(b"\xff\xd8\xff"):
            decoder = JpegImagePlugin.JpegImageFile
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            decoder = PngImagePlugin.PngImageFile
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            decoder = WebPImagePlugin.WebPImageFile
        else:
            raise ValueError
        with decoder(io.BytesIO(data)) as im:
            if im.width * im.height > 24000000:
                raise ValueError
            pic = ImageOps.exif_transpose(im).convert("RGB")
            pic.thumbnail((900, 1100))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return jsonify(error="Use a JPEG, PNG or WebP up to 24 megapixels"), 400
    key = uuid.uuid4().hex
    folder = STORE / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    pic.save(folder / (key + ".jpg"), quality=91)
    return jsonify(photo=key)


@bp.get("/photo/<key>")
def photo(key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        abort(404)
    if g.role == "view" and key not in [p.get("photo") for p in (load() or {}).get("players", [])]:
        abort(403)  # viewers see the players of the current match only
    path = STORE / "photos" / (key + ".jpg")
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg")


@bp.post("/profile")
def profile():
    with lock:
        try:
            row = request.get_json()
            if not row.get("name", "").strip():
                raise ValueError("Enter the player’s name")
            return jsonify(register([row])[0])
        except (ValueError, AttributeError) as exc:
            return jsonify(error=str(exc)), 400


@bp.get("/career/<pid>")
def career(pid):
    with lock:
        history = []
        for path in sorted(STORE.glob("?" * 32 + ".json"), reverse=True):
            m = stored(path)
            for i, p in enumerate(m["players"] if m else ()):
                if p["id"] == pid:
                    state = score(m)
                    history.append(
                        dict(
                            key=m["key"],
                            date=m["date"],
                            opponent=" / ".join(
                                t["name"]
                                for j, t in enumerate(m["players"])
                                if j % 2 != i % 2
                            ),
                            score=state["score"][i % 2 :: -1]
                            if i % 2
                            else state["score"],
                            winner=state["winner"] == i % 2,
                            completed=state["winner"] is not None,
                            stats=state["stats"][i],
                        )
                    )
        totals = {
            k: sum(x["stats"][k] for x in history)
            for k in [
                "shots",
                "pots",
                "balls",
                "fouls",
                "racks",
                "breaks",
                "break_runs",
            ]
        }
        totals.update(
            wins=sum(x["winner"] for x in history),
            played=sum(x["completed"] for x in history),
        )
        return jsonify(
            totals=totals,
            history=sorted(history, key=lambda x: x["date"], reverse=True),
        )


@bp.get("/training")
def training_info():
    return jsonify(
        openai=bool(os.getenv("OPENAI_API_KEY")),
        claude=bool(os.getenv("ANTHROPIC_API_KEY")),
        prompt=training_prompt(),
    )


def training_prompt():
    return (
        "Suggest one bounded fine-tuning configuration for a local 9-ball aiming detector. "
        "The fixed-camera dataset has 273 train frames and 83 validation frames, 78 aiming boxes in training. "
        "The baseline is YOLO at 640 pixels. Improve aiming recall while preserving precision. "
        "Reply with only JSON containing lr0 (0.00001 to 0.0003), freeze (integer 0 to 12), "
        'and imgsz (640 or 800). Example: {"lr0":0.00005,"freeze":10,"imgsz":640}.'
    )


@bp.post("/training/advice")
def advice():
    import requests

    provider = request.get_json().get("provider")
    if provider not in ("openai", "claude"):
        abort(400)
    key = os.getenv("OPENAI_API_KEY" if provider == "openai" else "ANTHROPIC_API_KEY")
    if not key:
        return jsonify(
            error="API key unavailable. Use the subscription handoff below."
        ), 400
    try:
        if provider == "openai":
            res = requests.post(
                "https://api.openai.com/v1/responses",
                headers={"Authorization": "Bearer " + key},
                json=dict(
                    model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
                    input=training_prompt(),
                    store=False,
                ),
                timeout=35,
                allow_redirects=False,
            )
            res.raise_for_status()
            text = next(
                part["text"]
                for item in res.json()["output"]
                for part in item.get("content", [])
                if part["type"] == "output_text"
            )
        else:
            res = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                json=dict(
                    model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
                    max_tokens=200,
                    messages=[dict(role="user", content=training_prompt())],
                ),
                timeout=35,
                allow_redirects=False,
            )
            res.raise_for_status()
            text = res.json()["content"][0]["text"]
        return jsonify(suggestion=text[:600])
    except (requests.RequestException, ValueError, KeyError, StopIteration, IndexError):
        return jsonify(
            error="Provider request failed. Check the configured model and API access."
        ), 502


job = None
job_path = None


@bp.get("/training/status")
def training_status():
    with lock:
        if job is None:
            return jsonify(status="Idle")
        code = job.poll()
        return jsonify(
            status="Training"
            if code is None
            else "Complete"
            if code == 0
            else "Failed",
            run=job_path.name,
        )


@bp.post("/training/run")
def start_training():
    import subprocess
    import sys

    global job, job_path
    with lock:
        if session["running"] or job and job.poll() is None:
            return jsonify(error="Stop capture or wait for the current run"), 409
        if not (ROOT / "runs/arena_ft/data/arena.yaml").exists():
            return jsonify(error="Prepare the local training data first"), 400
        d = request.get_json()
        try:
            cfg = d["config"]
            if set(cfg) != {"lr0", "freeze", "imgsz"} or not (
                type(cfg["lr0"]) == float
                and 0.00001 <= cfg["lr0"] <= 0.0003
                and type(cfg["freeze"]) == int
                and 0 <= cfg["freeze"] <= 12
                and type(cfg["imgsz"]) == int
                and cfg["imgsz"] in (640, 800)
            ):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            return jsonify(
                error="Invalid settings. Check the bounds in the training prompt."
            ), 400
        job_path = ROOT / "runs" / ("desk-" + uuid.uuid4().hex[:10])
        job_path.mkdir(parents=True)
        with (job_path / "train.log").open("wb") as log:
            job = subprocess.Popen(
                [
                    sys.executable,
                    "scripts/stance_ft/cycle.py",
                    "1",
                    str(job_path),
                    "30",
                    json.dumps(cfg),
                ],
                cwd=ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=dict(os.environ, YOLO_OFFLINE="true"),
            )
        return jsonify(run=job_path.name)
