"""Runs the shared capture loop and turns what it sees into the shot log."""

import threading
import traceback
from collections import deque

from desk_config import DEFAULTS
from shotlog.shirts import Shirts, groups, reader
from shotlog.shooter import Shooter, find_people

RERACKED_S = 3  # all nine balls in view for this long: the next rack is ready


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
        self.ready_rack, self.full_since, self.seconds = 1, None, 0

    # ------------------------------------------------------------ match and shirts

    def open(self, match, shirts=None):
        """Work on this match. Its shirts come back after a restart."""
        players = self.book.setup(match)["players"]
        with self.lock:
            self.match, self.group = match, groups([p["shirt"] for p in players])
            self.shooter = Shooter(shirts or Shirts(max(self.group) + 1))
            self.shooter.learned = self.learned
            self.current, self.calls = None, {}
            self.notes.clear()
            view = self.book.view(match)
            self.ready_rack = view["rack"]  # after a restart the operator is at the table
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
            self.frame, self.problem, self.current, self.calls, self.full_since = b"", "", None, {}, None
            self.shooter.seen.clear()
            self.shooter.people = []
            self.shooter.finder = source.pop("finder", find_people)
            self.config = dict(source, phase=phase, recognise=self.shooter, media_root=self.folder / "replays",
                               rack_event=self.rack_event, labels=dict(players=True, balls=True, pockets=True))
            self.config["settings"] = DEFAULTS | source.get("settings", {})
            if phase == "playing":
                self.ready_rack = max(self.ready_rack, self.book.view(self.match)["rack"])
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
        self.config.update(remaining=left, breaking=view["breaking"], watched={n: None for n in range(1, 10) if n not in left})
        phase = self.config.get("phase")
        if phase == "setup":
            return
        if view["winner"] is not None:
            self.config["phase"] = "final"
        elif view["rack"] <= self.ready_rack:
            self.config["phase"] = "playing"
        elif phase not in ("break", "preparing"):
            self.config["phase"], self.full_since = "break", None

    def rack_ready(self):
        with self.lock:
            self.ready_rack = self.book.view(self.match)["rack"]
            if self.config.get("phase") != "setup":
                self.config["phase"] = "playing"

    def rack_event(self, event, t, colors):
        if event == "lifted":
            self.rack_ready()

    # ------------------------------------------------------------ called by the loop

    def publish(self, picture, crops, aim, t, moving):
        with self.lock:
            self.frame, self.seconds = picture, t
            if self.config.get("phase") in ("break", "preparing"):
                seen = self.config.get("metrics") or {}
                if seen.get("balls", 0) >= 9 and seen.get("cue"):
                    self.full_since = t if self.full_since is None else self.full_since
                    if t - self.full_since >= RERACKED_S:
                        self.rack_ready()
                else:
                    self.full_since = None

    def record(self, e):
        with self.lock:
            if self.config.get("phase") == "setup":
                return
            if e.get("camera"):
                self.notes.append(dict(time=e["time"], text=e["camera"].capitalize()))
            elif e.get("pending"):
                call = self.name(self.shooter.decide(e["time"] - self.config.get("start", 0)))
                self.calls = {e["capture_id"]: call}
                self.current = dict(call, time=e["time"], balls=[])
            elif e.get("seen_again"):
                self.book.seen_again(self.match, e["seen_again"])
                self.refresh()
            elif "entry" in e:
                if self.current:
                    ball = int(e["entry"][0]) if e["entry"][0].isdigit() else 0
                    self.current["balls"] = [b for b in self.current["balls"] if b["ball"] != ball]
                    if e.get("pocket"):
                        self.current["balls"].append(dict(ball=ball, pocket=e["pocket"]))
            elif e.get("kind"):
                call = self.calls.pop(e["capture_id"], None) or dict(player=None, team=None, score=0, why="")
                self.current = None
                self.book.add_camera(self.match, e, call)
                self.refresh()

    def name(self, call):
        """From a shirt to a player. A shirt that two people wear only gives the team."""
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
                people=[dict(track=p["track"], box=p["box"], shirt=p["shirt"], aiming=p["aim"] >= 0.5) for p in s.people] if self.running else [],
                size=[w, h],
                shirts=dict(method=self.method, counts=shirts.counts(), officials=len(shirts.rows.get(None, ())), group=getattr(self, "group", []),
                            learning=len(s.following), similar=list(close) if close else None),
            )
