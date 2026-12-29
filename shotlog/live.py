"""Runs the shared capture loop and turns what it sees into the shot log."""

import math
import sqlite3
import threading
import traceback
from collections import Counter, deque

from desk_config import DEFAULTS
from shotlog.rack import TableWatch
from shotlog.shirts import Shirts, groups, reader
from shotlog.shooter import Shooter, find_people

OVERLAYS = dict(players=True, balls=True, pockets=True, paths=False, confidence=False)
AGAIN_S = 2.0  # a 9 that is seen for this long right after it was potted is still on the table


def run(*args):
    from arena_capture import run as loop  # loads OpenCV and the models only when needed

    return loop(*args)


class Hurry(threading.Event):
    """Stops the loop when asked, but never waits: a recording is read as fast as the computer can."""

    def wait(self, timeout=None):
        return self.is_set()


class Live:
    def __init__(self, book, folder):
        self.book, self.folder = book, folder
        self.lock = threading.RLock()
        self.match = None
        self.shooter = Shooter(Shirts())
        self.method = ""
        self.keep = lambda: None  # saves the shirts
        self.config, self.thread, self.halt = {}, None, threading.Event()
        self.frame, self.problem, self.status = b"", "", "Ready"
        self.current, self.calls, self.notes = None, {}, deque(maxlen=30)
        self.causes = Counter()  # how the shots of this source were decided
        self.ready_rack, self.seconds = 1, 0
        self.labels = dict(OVERLAYS)
        self.table, self.looked, self.missed, self.unsaved = TableWatch(), None, None, deque()
        self.rack = dict(left=9, breaking=True, shots=0)
        self.nine_since, self.ended_at = None, None
        self.weights = lambda: None  # an approved player model, if there is one

    # ------------------------------------------------------------ match and shirts

    def open(self, match, shirts=None):
        """Work on this match. Its shirts come back after a restart."""
        players = self.book.setup(match)["players"]
        with self.lock:
            self.match, self.group = match, groups([p["shirt"] for p in players])
            self.shooter = Shooter(shirts or Shirts(max(self.group) + 1))
            self.shooter.layout = self.shooter.shirts.view
            self.shooter.learned = self.learned
            self.current, self.calls = None, {}
            self.notes.clear()
            view = self.book.view(match)
            # Between two racks the balls still have to be racked, also after a restart.
            self.ready_rack = view["rack"] - (view["breaking"] and view["rack"] > 1)
            self.missed, self.ended_at = None, None
            self.unsaved.clear()
            self.choose()

    def choose(self):
        players = self.book.setup(self.match)["players"]
        first = {g: p for g, p in reversed(list(zip(self.group, players)))}
        names = [first[g]["shirt"] for g in sorted(first)]
        self.shooter.reader, self.method = reader(names, self.shooter.shirts)
        self.shooter.names = [
            " / ".join(p["name"] for g, p in zip(self.group, players) if g == k).encode("ascii", "replace").decode() for k in sorted(first)
        ]

    def learned(self, done):
        self.choose()
        if done:
            self.keep()

    def teach(self, track, player):
        if player is not None and (type(player) is not int or not 0 <= player < len(self.group)):
            raise ValueError("Choose a player of this match")
        self.shooter.teach(track, None if player is None else self.group[player])
        self.choose()

    def teach_region(self, region, player):
        if player is not None and (type(player) is not int or not 0 <= player < len(self.group)):
            raise ValueError("Choose a player of this match")
        self.shooter.teach_region(region, None if player is None else self.group[player])

    def forget(self, player):
        self.shooter.shirts.forget(None if player is None else self.group[player])
        self.choose()

    # ------------------------------------------------------------ capture

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, phase, source, fast=False):
        with self.lock:
            if self.running:
                raise ValueError("A source is already running. Stop it first.")
            self.halt = Hurry() if fast and not source["live"] else threading.Event()
            self.frame, self.problem, self.current, self.calls = b"", "", None, {}
            self.table, self.looked, self.missed, self.nine_since, self.ended_at = TableWatch(), None, None, None, None
            self.shooter.clear()
            self.causes = Counter()
            self.shooter.finder = source.pop("finder", find_people)
            self.shooter.layout = self.shooter.shirts.view = source.pop("layout", "two")
            self.choose()
            self.config = dict(source, phase=phase, recognise=self.shooter, media_root=self.folder / "replays",
                               rack_event=self.rack_event, labels=self.labels, stance_weights=self.weights())
            self.config["settings"] = DEFAULTS | source.get("settings", {})
            self.refresh()
            self.status = "Showing the picture" if phase == "setup" else "Logging"
            self.thread = threading.Thread(target=self.work, args=(self.config, self.halt), daemon=True, name="capture")
            self.thread.start()

    def stop(self):
        self.halt.set()
        if self.thread:
            self.thread.join(15)

    def work(self, config, halt):
        status = "Stopped"
        try:
            run(config, halt, self.publish, self.record)
        except EOFError:
            status = "Recording ended"
        except Exception as exc:
            traceback.print_exc()
            status, self.problem = "Stopped", str(exc)[:200] or type(exc).__name__
        self.status, self.current = status, None
        self.keep()

    def refresh(self):
        """Tell the running loop what is on the table, after every new shot and every correction."""
        view = self.book.view(self.match)
        left = tuple(view["remaining"])
        self.rack = dict(left=len(left), breaking=view["breaking"], shots=view["racks"][-1]["shots"], stage=view["stage"])
        if self.missed and self.missed["rack"] != view["rack"]:
            self.missed = None
        self.config.update(remaining=left, breaking=view["breaking"], watched={n: None for n in range(1, 10) if n not in left})
        phase = self.config.get("phase")
        if phase == "setup":
            return
        if view["winner"] is not None:
            self.config["phase"] = "final"
        elif view["rack"] <= self.ready_rack:
            self.config["phase"] = "playing"
        elif phase not in ("break", "preparing"):
            self.config["phase"] = "break"

    def rack_ready(self, ready=True):
        """The balls stand for the next break. ready=False takes that back."""
        with self.lock:
            view = self.book.view(self.match)
            self.ready_rack = view["rack"] - (not ready)
            if self.config.get("phase") not in (None, "setup", "final"):
                self.config["phase"] = "playing" if ready else "break"
            if self.running:
                self.shooter.floor = max(self.shooter.floor, self.seconds - self.config.get("start", 0) - 3)

    def again(self):
        """The same table, but tell me once more what is on it."""
        self.table.told = None
        return self.table

    def note(self, time, text):
        self.notes.append(dict(time=round(time, 1), text=text))

    def watch(self, now):
        """One look at the table. It can end the waiting, or ask a question. It never gives a point."""
        t, phase, last = now["t"], self.config.get("phase"), self.looked
        self.looked = t
        if last is not None and t <= last:
            self.nine_since = None
        events = self.table.update(now, self.shooter.aspect)
        if phase in ("break", "preparing"):
            if "formed" in events:
                self.rack_ready()
                self.note(t, "The balls are racked. Waiting for the break")
            self.still_there(now)
        elif phase == "playing" and not self.rack["breaking"]:
            if "formed" in events and self.unsaved:
                self.again()  # first the shots of the old rack
            elif "formed" in events and self.rack["left"] < 9:
                # The next shot must become shot 1 of a new rack. Who won this one stays open.
                self.book.close_rack(self.match, None, kind="rack")
                self.note(t, "A new rack was set up, but the end of the last one was not seen. Who won it?")
                self.problem = ""
                self.refresh()
                self.rack_ready()
            elif events:
                self.missed = dict(kind=events[0], rack=self.book.view(self.match)["rack"], time=round(t, 1))

    def still_there(self, now):
        """The 9 was logged as potted, but it lies there right after the shot."""
        balls = [b[0] for b in now["balls"]]
        if self.ended_at is None or 9 not in balls or not now["ready"]:
            self.nine_since = None
            return
        t = now["t"]
        self.nine_since = t if self.nine_since is None else self.nine_since
        if self.nine_since > self.ended_at + 1.5:
            self.ended_at = None  # it came back later: somebody is racking
        elif t - self.nine_since >= AGAIN_S:
            self.ended_at = None
            self.book.seen_again(self.match, 9)

    def rack_event(self, event, t, colors):
        if event == "lifted":
            self.rack_ready()

    # ------------------------------------------------------------ called by the loop

    def publish(self, picture, crops, aim, t, moving):
        with self.lock:
            self.frame, self.seconds = picture, t
            self.save()
            now = self.config.get("table_now")
            if now and now["t"] != self.looked and self.config.get("phase") != "setup":
                try:
                    self.watch(now)
                except sqlite3.Error:
                    self.table, self.problem = self.again(), "The end of a rack could not be saved yet. Check the free space on this computer."

    def record(self, e):
        with self.lock:
            if self.config.get("phase") == "setup":
                return
            if e.get("camera"):
                self.notes.append(dict(time=e["time"], text=e["camera"].capitalize()))
            elif e.get("pending"):
                start = e["time"] - self.config.get("start", 0)
                self.shooter.hold(start)
                call = self.name(self.shooter.decide(start))
                self.calls = {e["capture_id"]: call}
                self.current = dict(call, time=e["time"], balls=[])
            elif e.get("seen_again"):
                if self.table.what == "formed":
                    return  # the balls are being racked again
                self.book.seen_again(self.match, e["seen_again"])
                self.refresh()
            elif "entry" in e:
                if self.current:
                    ball = int(e["entry"][0]) if e["entry"][0].isdigit() else 0
                    self.current["balls"] = [b for b in self.current["balls"] if b["ball"] != ball]
                    if e.get("pocket"):
                        self.current["balls"].append(dict(ball=ball, pocket=e["pocket"]))
            elif e.get("kind"):
                self.calls.pop(e["capture_id"], None)
                self.current = None
                start = e["time"] - self.config.get("start", 0)
                if self.rack["breaking"] and only_the_cue_ball(e):
                    self.note(e["time"], "The cue ball was moved before the break. This was not logged")
                    self.shooter.held = None
                    return
                # Decided again now: the first pictures of the stroke, and where the cue ball went, are known.
                call = self.name(self.shooter.decide(start, stroke(e)))
                self.shooter.held, self.shooter.floor = None, start + (e.get("duration") or 0)
                self.causes[call["who"]["code"] or "named"] += 1
                self.unsaved.append((self.match, e, call))
                self.save()

    def save(self):
        """Write what is waiting, in order. A shot that cannot be written now stays here and is tried again."""
        while self.unsaved:
            match, e, call = self.unsaved[0]
            try:
                self.book.add_camera(match, dict(e, who=call["who"]), call)
            except sqlite3.Error:
                self.problem = f"{len(self.unsaved)} shot(s) could not be saved yet. Check the free space on this computer."
                return
            self.unsaved.popleft()
            self.problem = ""
            if match == self.match:
                self.refresh()
                if self.rack["stage"] == "end_candidate":
                    self.ended_at = e["time"] + (e.get("duration") or 0)

    def name(self, call):
        """From a shirt to a player. A shirt that two people wear only gives the team."""
        lean = [i for i, g in enumerate(self.group) if g == call["lean"]] if call["lean"] is not None else []
        who = {k: call[k] for k in ("code", "why", "line", "looks", "shares", "sample", "timeline")} | dict(
            lean=lean[0] if len(lean) == 1 else None, layout=self.shooter.layout, method=self.method)
        return self.player(call) | dict(who=who)

    def player(self, call):
        if call["shirt"] is None:
            return dict(player=None, team=None, score=0, why=call["why"])
        wearing = [i for i, g in enumerate(self.group) if g == call["shirt"]]
        if len(wearing) == 1:
            return dict(player=wearing[0], team=None, score=call["score"], why="")
        teams, names = {i % 2 for i in wearing}, [p["name"] for p in self.book.setup(self.match)["players"]]
        return dict(player=None, team=teams.pop() if len(teams) == 1 else None, score=call["score"],
                    why=" and ".join(names[i] for i in wearing) + " wear the same shirt")

    def state(self):
        with self.lock:
            s, shirts = self.shooter, self.shooter.shirts
            h, w = s.frame.shape[:2] if s.frame is not None else (1, 1)
            close = shirts.closest()
            return dict(
                running=self.running, status=self.status, problem=self.problem, phase=self.config.get("phase") if self.running else None,
                seconds=self.seconds, current=self.current, notes=list(self.notes), metrics=self.config.get("metrics") or {},
                sources=self.config.get("shown", []), live=self.config.get("live", False),
                people=[dict(track=p["track"], box=p["box"], shirt=p["shirt"], aiming=p["aim"] >= 0.5,
                             score=round(max(p["votes"][1:], default=0), 2), samples=p["samples"], conf=round(p.get("conf", 1), 2),
                             crop=p["crop"]) for p in s.people] if self.running else [],
                rejected=[dict(box=p["box"], why=p["reject"], conf=round(p.get("conf", 1), 2)) for p in s.rejected] if self.running else [],
                stage=self.stage(), ready=self.ready_rack >= self.book.view(self.match)["rack"] if self.match else False,
                missed=self.missed, overlays=dict(self.labels),
                diagnostics=dict(layout=s.layout, player_model="approved" if self.config.get("stance_weights") else "original", stages=dict(s.stages), rejects=dict(s.rejects), crops=dict(s.crops), decided=dict(self.causes),
                                 advice=self.advice()),
                size=[w, h],
                shirts=dict(method=self.method, counts=shirts.counts(), officials=len(shirts.rows.get(None, ())), group=getattr(self, "group", []),
                            learning=len(s.following), similar=list(close) if close else None,
                            places=shirts.places(), **self.shirt_test()),
            )

    def stage(self):
        """Where the rack is, from the log and the table together."""
        if not self.match:
            return None
        view = self.book.view(self.match)
        if view["stage"] in ("match_complete", "end_candidate"):
            return view["stage"]
        if view["breaking"] and view["rack"] > 1:
            return "ready_for_break" if self.ready_rack >= view["rack"] else "waiting_for_setup"
        return "ready_for_break" if view["breaking"] else "playing"

    def shirt_test(self):
        shirts = self.shooter.shirts
        size = str(shirts.counts()), len(shirts.rows.get(None, ())), shirts.view  # testing is slow, so only after a change
        if getattr(self, "tested", (None,))[0] != (id(shirts), size):
            self.tested = (id(shirts), size), shirts.check()
        return self.tested[1]

    def learn(self, shot):
        """Add the shirt of a shot to its player. Only after the operator said who it was."""
        view = self.book.view(self.match)
        s = next((s for s in view["shots"] if s["id"] == shot), None)
        who = self.book.facts(shot).get("who") or {}
        if not s or s["confirmed"] is None or not who.get("sample"):
            raise ValueError("First say who played this shot. It also needs a clear picture of one player.")
        shirts = self.shooter.shirts
        if who["layout"] != shirts.view:
            raise ValueError("This shot was seen from another angle")
        with self.shooter.lock:
            shirts.teach(self.group[s["confirmed"]], who["sample"], f"shot {shot % 2}")
        self.learned(True)

    def advice(self):
        """The first step that fails, in words, with what to do about it."""
        s, n = self.shooter, self.shooter.stages
        if not self.config.get("recognise"):
            return ""
        if not n["looks"]:
            if s.layout == "switched":
                return "People were never looked for, because the program has not shown the player view. With one camera above the table, choose “One camera above the table”."
            return "People were never looked for. The picture may still be starting." if self.running else "People were never looked for."
        if not n["people"]:
            why = ", ".join(f"{v} {k}" for k, v in s.rejects.most_common(3))
            return f"No person was found in {n['looks']} pictures" + (f" (left out: {why})." if why else ". Is anybody in view? The camera may be too high or too tight.")
        if not n["shirt_known"]:
            if sum(s.crops.values()) > 0.7 * n["people"]:
                return f"People are found, but their shirts cannot be read: {s.crops.most_common(1)[0][0]}."
            return "People are found, but no shirt is recognised. Teach the shirts in Setup."
        if self.causes and not self.causes["named"]:
            return "Shirts are recognised, but no shot has a player yet. The reason is written with each shot."
        return ""


def only_the_cue_ball(e):
    """The rack stood in full view and nothing in it moved: somebody placed or tried the cue ball."""
    rest = e.get("rest") or {}
    return len(rest) >= 8 and not any(e.get(k) for k in ("pots", "scratch", "edge", "lost", "first")) and not (set(e.get("paths") or {}) - {"cue_ball"})


def stroke(e):
    """Where the cue ball lay and which way it left, as parts of the picture."""
    rest, path = e.get("rest") or {}, (e.get("paths") or {}).get("cue_ball") or []
    cue = rest.get("cue_ball")
    if not cue:
        return None
    first = rest.get(f"{e.get('first')}_ball")
    step = next((p[1:] for p in path if math.dist(p[1:], cue) > 0.012), None)
    if step and (math.dist(step, cue) < 0.3 or not first):  # further than that it may have bounced already
        return dict(cue=cue, to=step)
    return dict(cue=cue, to=first) if first else None
