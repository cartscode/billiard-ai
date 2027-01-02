"""Runs the shared capture loop and turns what it sees into the shot log.

One run of the loop goes through several modes without being restarted: preview, lag, official, paused. Only strokes
that begin in the official mode become shots by themselves.
"""

import math
import sqlite3
import threading
import traceback
import uuid
from collections import Counter, deque

from desk_config import DEFAULTS
from shotlog.book import predict
from shotlog.inventory import Inventory
from shotlog.lag import LagWatch
from shotlog.learning import Lessons
from shotlog.rack import TableWatch
from shotlog.recheck import Recheck
from shotlog.shirts import Shirts, groups, reader
from shotlog.shooter import Shooter, find_people
from shotlog.zones import Areas, Screens, Zones, moved

STATUS = dict(preview="Showing the picture", lag="Watching the lag", official="Logging", paused="Logging is paused")
OVERLAYS = dict(players=True, balls=True, pockets=True, paths=False, confidence=False)
AGAIN_S = 2.0  # a 9 that is seen for this long right after it was potted is still on the table


def run(*args):
    from arena_capture import run as loop  # loads OpenCV and the models only when needed

    return loop(*args)


class Halt(threading.Event):
    """Stops the loop when asked. With fast it never waits: a recording is read as fast as the computer can."""

    fast = False

    def wait(self, timeout=None):
        return self.is_set() if self.fast else super().wait(timeout)


class Live:
    def __init__(self, book, folder):
        self.book, self.folder = book, folder
        self.lock = threading.RLock()
        self.match = None
        self.shooter = Shooter(Shirts())
        self.method = ""
        self.keep = lambda: None  # saves the shirts
        self.config, self.thread, self.halt = {}, None, Halt()
        self.mode, self.resume_to, self.starting = "preview", "official", threading.Lock()
        self.session, self.recording, self.identity, self.switches = "", None, None, deque(maxlen=20)
        self.skipped, self.recent = 0, deque(maxlen=12)  # strokes outside the official mode, and where the balls lay before the last shots
        self.zones, self.screens, self.lag = Zones(folder / "zones.json"), Screens(), LagWatch()
        self.area_version, self.off_since, self.staged = 0, None, None
        self.lessons, self.recheck = Lessons(self, folder / "jerseys.json"), Recheck(self)
        self.frame, self.problem, self.status = b"", "", "Ready"
        self.current, self.calls, self.notes = None, {}, deque(maxlen=30)
        self.causes = Counter()  # how the shots of this source were decided
        self.ready_rack, self.seconds = 1, 0
        self.labels = dict(OVERLAYS)
        self.table, self.looked, self.missed, self.unsaved = TableWatch(), None, None, deque()
        self.inventory = Inventory()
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
            self.ready_rack = view["rack"] - (view["breaking"] and (view["rack"] > 1 or view["opening"]["mode"] == "lag"))
            self.mode, self.skipped, self.lag = "preview", 0, LagWatch()
            self.recent = deque((r for s in view["shots"][-12:] if s["rack"] == view["rack"] and (r := self.book.facts(s["id"]).get("rest"))), maxlen=12)
            self.recheck.clear()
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

    def start(self, phase, source, fast=False, switch=False):
        """Show the picture (setup) or log (playing). The same source goes on in place: nothing is opened again.

        A different source is only taken with switch=True. Live cameras that are in both choices stay open.
        """
        with self.starting:
            wish = source.get("settings", {})
            identity = source["sources"], source["live"], source.get("layout", "two"), {k: v for k, v in wish.items() if k != "replay"}
            if self.running and identity == self.identity:
                self.config["settings"]["replay"] = wish.get("replay", self.config["settings"]["replay"])  # no reason to open anything again
                return self.go("official" if phase == "playing" else self.mode, fast)
            if self.running:
                if not switch:
                    raise ValueError("Another source is running. Stop it first, or say that you want to change it.")
                source["reuse"] = self.hand_over(source)
            with self.lock:
                self.open_source(source, identity)
                self.halt.fast = fast and not source["live"]
                if phase == "playing":
                    self.check_place(source.get("start", 0))
                self.mode = self.wanted("official") if phase == "playing" else "preview"
                self.refresh()
                self.status = STATUS[self.mode]
                self.thread = threading.Thread(target=self.work, args=(self.config, self.halt), daemon=True, name="capture")
                self.thread.start()
            return self.where(True)

    def open_source(self, source, identity):
        self.inventory = Inventory()
        self.halt, self.identity = Halt(), identity
        self.frame, self.problem, self.current, self.calls = b"", "", None, {}
        self.table, self.looked, self.missed, self.nine_since, self.ended_at = TableWatch(), None, None, None, None
        self.recording = None if source["live"] or "feeds" in source else str(source["sources"][0]).replace("\\", "/").split("/")[-1]
        self.session = self.recording or uuid.uuid4().hex
        self.seconds, self.screens, self.lag, self.off_since = source.get("start", 0), Screens(), LagWatch(), None
        self.switches.clear()
        self.shooter.clear()
        self.causes = Counter()
        self.shooter.unsure = False
        self.shooter.finder = source.pop("finder", find_people)
        self.shooter.layout = self.shooter.shirts.view = source.pop("layout", "two")
        self.shooter.find_areas = lambda shape: self.areas("people", shape)
        self.choose()
        self.config = dict(source, recognise=self.shooter, media_root=self.folder / "replays",
                           rack_event=self.rack_event, labels=self.labels, stance_weights=self.weights(), layout=self.shooter.layout)
        self.config["settings"] = DEFAULTS | source.get("settings", {})
        if not self.shooter.above:
            self.config["outside"] = self.areas("table").outside

    def hand_over(self, source):
        """End this run, but leave the live cameras open that the next one also uses."""
        old, both = self.config, {}
        if old.get("live") and source["live"]:
            both = {name: feed for name, feed in zip(old["sources"], old.get("open") or ()) if name in source["sources"] and not feed.failed}
        old["handover"] = list(both.values())
        self.stop()
        if self.running:
            raise ValueError("The old source does not stop. Try again in a moment.")
        return both

    def wanted(self, mode):
        """Before the first breaker is chosen, a match that opens with a lag only watches."""
        return "lag" if mode == "official" and self.match and not self.book.view(self.match)["opening"]["decided"] else mode

    def go(self, mode, fast=None):
        """Change what is done with the running picture. Asking twice changes nothing the second time."""
        with self.lock:
            if not self.running:
                raise ValueError("Show the picture first")
            mode, before = self.wanted(mode), self.mode
            if fast is not None:
                self.halt.fast = fast and not self.config["live"]
            if mode == before:
                return self.where(False)
            if mode in ("official", "lag") and before == "preview":
                self.check_place(self.seconds)
            self.mode = mode
            if mode == "official":
                self.again()  # a rack that already stands is told once more
            self.refresh()
            self.status = STATUS[mode]
            self.switches.append(dict(mode=mode, before=before, session=self.session) | (self.config.get("at") or dict(time=self.seconds)))
            return self.where(True)

    def where(self, changed):
        return dict(changed=changed, mode=self.mode, session=self.session, time=self.seconds, picture=(self.config.get("at") or {}).get("picture"))

    def check_place(self, place):
        """A part of a recording that is in the log already is not logged a second time."""
        logged = [s["time"] for s in self.book.view(self.match)["shots"] if s["source"] == "camera" and s["time"] is not None]
        if not self.config["live"] and logged and max(logged) >= place:
            raise ValueError(f"This match already has camera shots up to {max(logged):.0f} seconds. "
                             "Start later than that, begin a new match, or use “Check a part again”.")

    def pause(self, on=True):
        """Stop or continue the logging. The picture goes on."""
        with self.lock:
            if on and self.mode in ("official", "lag"):
                self.resume_to = self.mode
                return self.go("paused")
            if not on and self.mode == "paused":
                return self.go(self.resume_to)
            return self.where(False)

    def freeze(self, on=True):
        """Let a recording stand still, at any time, and go on from the same picture."""
        if not self.running or self.config["live"]:
            raise ValueError("Only a recording can stand still. For a camera, pause the logging.")
        self.config["frozen"] = bool(on)

    def stop(self):
        self.halt.set()
        self.recheck.halt.set()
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
        now = self.match, view["rack"], view["winner"]
        if self.staged and self.staged[:2] != now[:2]:
            self.recent.clear()  # every rack may begin with the same picture
        if self.staged and self.staged != now and self.staged[0] == self.match:
            self.lessons.stage()  # a rack is over: put its confirmed shots in line for the review
        self.staged = now
        last = view["shots"][-1] if view["shots"] else None
        self.rack["in_hand"] = bool(last) and last["result"] == "foul" and not last["ends_rack"]
        self.config.update(remaining=left, breaking=view["breaking"], watched={n: None for n in range(1, 10) if n not in left})
        phase = self.config.get("phase")
        if self.mode != "official":
            self.config["phase"] = {"preview": "setup"}.get(self.mode, self.mode)
        elif view["winner"] is not None:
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
            if self.mode == "official" and self.config.get("phase") not in (None, "final"):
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
            if not now or now["t"] != self.looked:
                self.inventory.update(now, self.config.get("remaining") or (), self.staged, moving)
            if now and now["t"] != self.looked:
                self.shooter.rack_table(now | dict(racking=self.config.get("phase") in ("break", "preparing")))
                self.check_view(now)
                try:
                    self.watch(now) if self.mode == "official" else self.watch_quietly(now)
                except sqlite3.Error:
                    self.table, self.problem = self.again(), "The end of a rack could not be saved yet. Check the free space on this computer."

    def watch_quietly(self, now):
        """Before the match, during the lag and in a pause: know the table, but change nothing in the log."""
        self.looked = now["t"]
        self.table.update(now, self.shooter.aspect)
        if self.mode == "preview" and self.shooter.frame is not None:
            h, w = self.shooter.frame.shape[:2]
            people = [(p["track"], [p["box"][0] / w, p["box"][1] / h, p["box"][2] / w, p["box"][3] / h]) for p in self.shooter.people]
            self.screens.update(self.shooter.frame, now["t"], people, now["table"] if self.shooter.above else [])
        if self.mode == "lag" and (seen := self.lag.update(now, self.shooter.aspect)):
            for run in seen["runs"]:
                call = self.shooter.decide(run["started"] - self.config.get("start", 0), dict(cue=run["start"], to=run["to"])) if self.shooter.above else None
                run["player"] = self.player(call)["player"] if call else None
            best = None if seen["best"] is None else seen["runs"][seen["best"]]["player"]
            self.book.moment(self.match, "lag", dict(seen, player=best))
            self.note(now["t"], "Both lag balls were seen. Say who won and who breaks")

    def decide_opening(self, winner=None, breaker=None, again=False):
        """The operator's word on the lag. Then the balls are racked for the first break."""
        with self.lock:
            self.book.open_match(self.match, winner, breaker, again)
            self.lag = LagWatch()
            if self.running and self.mode in ("lag", "official"):
                self.go("official")
            elif self.config:
                self.refresh()

    def record(self, e):
        with self.lock:
            if e.get("unofficial"):
                return self.unofficial(e)
            if e.get("cut"):
                start = e["time"] - self.config.get("start", 0)
                self.calls, self.current = {}, None
                self.leave_out(e["cut"], e, self.name(self.shooter.decide(start, stroke(e))))
            elif e.get("camera"):
                self.notes.append(dict(time=e["time"], text=e["camera"].capitalize()))
            elif e.get("pending"):
                start = e["time"] - self.config.get("start", 0)
                self.shooter.hold(start)
                call = self.name(self.shooter.decide(start))
                self.calls = {e["capture_id"]: call}
                self.current = dict(call, time=e["time"], balls=[], predicted=self.probably(call))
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
                before = [r for r in self.recent if same_table(r, e.get("rest"))]
                # Decided again now: the first pictures of the stroke, and where the cue ball went, are known.
                call = self.name(self.shooter.decide(start, stroke(e)))
                self.shooter.held, self.shooter.floor = None, start + (e.get("duration") or 0)
                if before and not self.rack["breaking"]:
                    return self.leave_out("All balls lay exactly as before an earlier shot, so this may be a replay", e, call)
                if self.rack.get("in_hand") and nothing_hit(e):
                    return self.leave_out("After a foul the cue ball may be placed by hand", e, call)
                if e.get("rest"):
                    self.recent.append(e["rest"])
                if call["player"] is not None:
                    self.shooter.officials.played(call["who"]["track"])
                self.causes[call["who"]["code"] or "named"] += 1
                self.unsaved.append((self.match, e | self.origin() | dict(predicted_first=self.probably(call)), call))
                self.save()

    def probably(self, call):
        """The prediction as it is now, before any later correction."""
        view = self.book.view(self.match)
        turn = dict(player=view["next"], sure=view["next_sure"], why=view["next_why"])
        return predict(call | dict(checked=False), dict(who=call["who"]), turn, [p["name"] for p in view["players"]])[0]

    def origin(self):
        """Where a shot comes from and what was set up at that time, for the log and for training."""
        settings = self.config.get("settings") or DEFAULTS
        marks = dict(areas=self.area_version, shirts=self.shooter.shirts.counts(), player_model="approved" if self.config.get("stance_weights") else "original",
                     detection={k: settings.get(k) for k in ("model", "size", "confidence")},
                     layout=self.shooter.layout,
                     sources=self.config.get("shown", []), moved=self.shooter.unsure)
        return dict(session=self.session, recording=self.recording, marks=marks)

    def leave_out(self, reason, e, call):
        """Not logged by itself. It waits in a list, and the operator can still make it a shot."""
        self.shooter.held = None
        facts = {k: v for k, v in e.items() if k not in ("cut", "unofficial")} | self.origin() | dict(who=call["who"])
        try:
            self.book.leave_out(self.match, reason, facts, call)
        except sqlite3.Error:
            self.problem = "A stroke that was left out could not be saved. Check the free space on this computer."
        self.note(e["time"], "Left out: " + reason)

    def unofficial(self, e):
        """A stroke that began in the preview, the lag or a pause. If the logging began meanwhile, the operator decides."""
        start = e["time"] - self.config.get("start", 0)
        if e.get("pending"):
            self.shooter.hold(start)
        elif e.get("kind"):
            call = self.name(self.shooter.decide(start, stroke(e)))
            self.shooter.held = None
            if self.mode == "official" and not nothing_hit(e):
                self.leave_out("It was already running when the logging began", e, call)
            else:
                self.skipped += 1

    # ------------------------------------------------------------ areas that do not count

    def area_key(self, view="people", shape=None):
        shape = shape or (self.shooter.shape if view == "people" else None) or (0, 0)
        name = "+".join(map(str, self.config.get("shown") or self.config.get("sources") or ()))
        return self.zones.key(name, self.shooter.layout, view, shape)

    def areas(self, view, shape=None):
        kept = self.zones.get(self.area_key(view, shape))
        if view == "people":
            self.area_version = kept["version"]
            if self.shooter.above:
                self.config["outside"] = Areas(kept["rows"]).outside if kept["rows"] else None
        return Areas(kept["rows"])

    def set_areas(self, rows, view="people"):
        """Replace the areas of this picture. They hold for this camera, view and picture size, with the table where it is now."""
        with self.lock:
            if not self.running or view == "people" and not self.shooter.shape:
                raise ValueError("Show the picture first")
            now = self.config.get("table_now") or {}
            self.zones.put(self.area_key(view), rows, now.get("table") if self.shooter.above or view == "table" else None)
            if view == "people":
                self.shooter.areas = self.areas("people")
            if view == "table" and not self.shooter.above:
                self.config["outside"] = self.areas("table").outside
            self.shooter.unsure, self.off_since = False, None

    def check_view(self, now):
        """The table is somewhere else than when the areas were drawn: say so, and learn no shirts until it is checked."""
        kept = self.zones.get(self.area_key("people" if self.shooter.above else "table"))
        off = moved(kept["table"], now["table"]) if kept["rows"] else False
        if off is None:
            return
        self.off_since = (self.off_since if self.off_since is not None else now["t"]) if off else None
        self.shooter.unsure = off and now["t"] - self.off_since >= 3

    # ------------------------------------------------------------ writing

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
            lean=lean[0] if len(lean) == 1 else None, layout=self.shooter.layout, method=self.method, track=call["track"], box=call["box"],
            guess=self.guessed(call["guess"]))
        return self.player(call) | dict(who=who)

    def guessed(self, guess):
        """The guess with a player in place of the shirt. A shirt that two people wear is no guess."""
        wearing = [i for i, g in enumerate(self.group) if guess and g == guess["shirt"]]
        return {k: guess[k] for k in ("source", "why", "support", "track")} | dict(player=wearing[0]) if len(wearing) == 1 else None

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
            kept = self.zones.get(self.area_key())
            people, out = list(s.people), list(s.rejected)  # the loop replaces them at any time
            role = {p["track"]: s.officials.of(p["track"]) for p in people}
            view = self.book.view(self.match) if self.match else None
            return dict(
                mode=self.mode if self.running else None, step=self.step(view), session=self.session, switches=list(self.switches), skipped=self.skipped,
                frozen=bool(self.config.get("frozen")) and self.running, recording=self.recording, recheck=self.recheck.state(),
                areas=dict(rows=kept["rows"], table=[] if s.above else self.zones.get(self.area_key("table"))["rows"], version=kept["version"], moved=s.unsure, can_check=s.above, proposed=self.proposals(kept["rows"]) if self.running else []),
                profiles=self.lessons.offers() if self.match else [], lesson=self.lessons.last,
                running=self.running, status=self.status, problem=self.problem, phase=self.config.get("phase") if self.running else None,
                inventory=self.inventory.current if self.running and self.mode != "lag" and not (self.config.get("metrics") or {}).get("lost") else None,
                seconds=self.seconds, current=self.current, notes=list(self.notes), metrics=self.config.get("metrics") or {},
                sources=self.config.get("shown", []), live=self.config.get("live", False),
                people=[dict(track=p["track"], box=p["box"], shirt=p["shirt"], aiming=p["aim"] >= 0.5,
                             score=round(max(p["votes"][1:], default=0), 2), samples=p["samples"], conf=round(p.get("conf", 1), 2),
                             crop=p["crop"], referee=role[p["track"]][0], signs=role[p["track"]][1], said=p["track"] in s.said) for p in people] if self.running else [],
                rejected=[dict(box=p["box"], why=p["reject"], conf=round(p.get("conf", 1), 2)) for p in out] if self.running else [],
                stage=self.stage(), ready=self.ready_rack >= self.book.view(self.match)["rack"] if self.match else False,
                missed=self.missed, overlays=dict(self.labels),
                diagnostics=dict(layout=s.layout, player_model="approved" if self.config.get("stance_weights") else "original", stages=dict(s.stages), rejects=dict(s.rejects), crops=dict(s.crops), decided=dict(self.causes),
                                 advice=self.advice()),
                size=[w, h],
                shirts=dict(method=self.method, counts=shirts.counts(), officials=len(shirts.rows.get(None, ())), alone=shirts.alone, group=getattr(self, "group", []),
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
        if view["breaking"] and (view["rack"] > 1 or view["opening"]["mode"] == "lag"):
            return "ready_for_break" if self.ready_rack >= view["rack"] else "waiting_for_setup"
        return "ready_for_break" if view["breaking"] else "playing"

    def proposals(self, have):
        """Screens and posters that were found in the preview and are not marked yet."""
        mark = Areas(have)
        around = lambda p: [f(v[k] for v in p["points"]) for f, k in ((min, 0), (min, 1), (max, 0), (max, 1))]
        return [p for p in self.screens.found if mark.share(around(p)) < 0.6]

    def step(self, view):
        """Where the match is, for the line at the top of the page."""
        if not view or not self.running and not view["shots"]:
            return "setup"
        if view["winner"] is not None:
            return "complete"
        if self.running and self.mode in ("preview", "paused"):
            return dict(preview="calibration", paused="paused")[self.mode]
        if not view["opening"]["decided"]:
            return "confirm_breaker" if view["opening"]["lag"] else "lag"
        if view["stage"] == "end_candidate":
            return "rack_review"
        if view["breaking"]:
            return "break_armed" if self.ready_rack >= view["rack"] else "rack_preparation"
        return "playing"

    def set_alone(self, on):
        """The operator says that there is no referee in view."""
        self.shooter.shirts.alone = bool(on)
        self.learned(True)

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


def nothing_hit(e):
    """Only the cue ball moved."""
    return not any(e.get(k) for k in ("pots", "scratch", "edge", "lost", "first")) and not (set(e.get("paths") or {}) - {"cue_ball"})


def same_table(a, b):
    """The same balls in the same places, the cue ball too. In a real match that does not happen twice."""
    if not a or not b or "cue_ball" not in a or set(a) != set(b) or len(a) < 3:
        return False
    return all(math.dist(a[n], b[n]) < 0.008 for n in a)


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
