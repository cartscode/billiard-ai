"""Runs the shared capture loop and turns what it sees into the shot log."""

import math
import sqlite3
import threading
import traceback
from collections import Counter, deque

from desk_config import DEFAULTS
from shotlog.rack import TableWatch
from shotlog.placement import CueWatch, placement
from shotlog.profiles import Profiles
from shotlog.pocket_watch import PocketWatch
from shotlog.shirts import Shirts, groups, reader
from shotlog.shooter import Shooter, find_people

OVERLAYS = dict(players=True, balls=True, pockets=True, paths=False, confidence=False,
                shooting_lines=False, auto_safety=True)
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
        self.profiles = Profiles(folder)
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
        self.reset_detection()

    def reset_detection(self):
        self.pocket_frames = deque(maxlen=180)
        self.contact_watch = None
        self.covered, self.missing_frames = False, 0
        self.pocket_watch = PocketWatch()
        self.mode, self.in_hand, self.examples = "auto", False, []
        self.racking_at = -math.inf
        self.official_hand_at = -math.inf
        self.last_cue, self.pickup_at, self.overlap_at = None, -math.inf, -math.inf
        self.pickups = set()
        self.placing = False
        self.still_since = None

    def detection(self, mode):
        with self.lock:
            if mode not in ("auto", "hand", "rack", "ready") or self.config.get("phase") != "playing":
                raise ValueError("Choose a detection mode while logging")
            self.mode = mode
            self.contact_watch = None
            self.pocket_watch.items.clear()
            self.config["placement_pause"] = mode in ("hand", "rack")
            self.config["cue_watch"] = CueWatch()
            self.config["safety_view"] = None
            self.placing = False
            self.still_since = None
            self.config["detection_epoch"] = self.config.get("detection_epoch", 0) + 1
            self.current, self.shooter.held = None, None
            self.calls.clear()
            self.pickups.clear()
            self.shooter.floor = self.seconds - self.config.get("start", 0)
            self.last_cue, self.pickup_at, self.overlap_at = None, -math.inf, -math.inf

    def check_pickup(self, t, cue, hand_near):
        candidate = self.contact_watch
        if not self.last_cue:
            self.covered, self.missing_frames = False, 0
            return
        last, pos = self.last_cue
        gap = t - last
        if not cue:
            if gap <= .65 and (hand_near or last <= self.overlap_at <= t):
                self.covered = True
            self.missing_frames += 1
        # Require a hand/person at the disappearance, then relocation or a
        # sustained absence after the person has cleared the old position.
        lifted = self.covered and self.missing_frames >= 2 and (
            (cue and .25 <= gap <= 12 and math.dist(cue, pos) > .035) or
            (not cue and gap >= 1.2 and not hand_near and t - self.overlap_at > .5))
        if cue:
            self.covered, self.missing_frames = False, 0
        if not candidate:
            return
        shot, end = candidate["shot"], candidate["end"]
        if t > end + 30 or self.racking_at >= end or self.config.get("phase") != "playing":
            self.contact_watch = None
            return
        if last < max(candidate["start"] + .2, end - 2) or t < end:
            return
        if lifted:
            if self.book.pickup_foul(self.match, shot):
                self.config["safety_view"] = None
                self.placing = True
                self.refresh()
                self.note(t, "Foul · No ball hit, then cue ball picked up")
            self.contact_watch = None

    def observe_cue(self, now):
        t = now["t"]
        self.shooter.rack_points = []
        if self.shooter.layout == "overhead" and self.shooter.frame is not None:
            h, w = self.shooter.frame.shape[:2]
            if now["ready"] and now["pockets"] >= 4:
                points = [(x,y) for n,x,y in now["balls"] if n]
                for x,y in points:
                    cluster = [(a,b) for a,b in points if math.hypot(a-x, (b-y)*h/w) < .085]
                    if len(cluster) >= 5 and .25 < y < .75:
                        self.shooter.rack_points = cluster
                        break
            for person in self.shooter.people:
                if person.get("official"):
                    l, u, r, b = person["box"]
                    if self.last_cue and t - self.last_cue[0] < .65:
                        x,y = self.last_cue[1]
                        if l <= x*w <= r and u <= y*h <= b:
                            self.overlap_at = self.official_hand_at = t
                    if sum(1 for x,y in self.shooter.rack_points if l <= x*w <= r and u <= y*h <= b) >= 4:
                        self.racking_at = t
        cue = next(((x, y) for n, x, y in now["balls"] if not n), None)
        if not now["ready"] or now["pockets"] < 4:
            self.contact_watch = None
            self.last_cue = None
            self.still_since = None
            return
        watch = self.config.get("cue_watch")
        hand_near = watch and 0 <= t - watch.hand_at <= .25
        if not cue or hand_near or not self.last_cue or math.dist(cue, self.last_cue[1]) > .006:
            self.still_since = None
        elif self.still_since is None:
            self.still_since = t
        elif t - self.still_since >= .45:
            self.placing = False
        if self.last_cue:
            last, pos = self.last_cue
            if self.shooter.layout == "overhead" and self.shooter.seen:
                for person in self.shooter.seen[-1][2]:
                    l, u, r, b = person["box"]
                    if l <= pos[0] <= r and u <= pos[1] <= b and not person["aim"]:
                        self.overlap_at = t
            if not cue and .15 <= t - last <= 1 and (hand_near or t - self.overlap_at < .5):
                self.placing = True
            if cue and 0.25 <= t - last <= 12 and math.dist(cue, pos) > 0.035:
                if self.placing or hand_near or t - self.overlap_at < 1 or t - last >= 0.6:
                    self.pickup_at = t
                    self.placing = True
        self.check_pickup(t, cue, hand_near)
        if cue:
            self.last_cue = t, cue

    # ------------------------------------------------------------ match and shirts

    def open(self, match, shirts=None):
        """Work on this match. Its shirts come back after a restart."""
        players = self.book.setup(match)["players"]
        with self.lock:
            self.players = players
            self.match, self.group = match, groups([p["shirt"] + ("+" + p["secondary"] if p.get("secondary") else "") for p in players])
            self.reset_detection()
            self.examples = self.book.false_examples()
            self.shooter = Shooter(shirts or self.profiles.restore(players, self.group, "overhead"))
            self.shooter.shirts.audit()
            self.shooter.mode = self.profiles.mode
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
        secondary = [first[g].get("secondary", "") for g in sorted(first)]
        self.shooter.reader, self.method = reader(names, self.shooter.shirts, secondary)
        self.shooter.colours = names
        self.shooter.black_kit = "black" in names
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
        g = None if player is None else self.group[player]
        with self.shooter.lock:
            self.shooter.shirts.forget(g)
            self.shooter.following.clear()
            self.shooter.auto_skip.add(g)
            self.profiles.forget(self.players, self.group, self.shooter.layout, g)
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
            self.reset_detection()
            self.causes = Counter()
            self.shooter.finder = source.pop("finder", find_people)
            layout = source.pop("layout", "two")
            if layout != self.shooter.shirts.taught:
                self.keep()
                self.shooter.shirts = self.profiles.restore(self.players, self.group, layout)
                self.shooter.shirts.audit()
            self.shooter.layout = self.shooter.shirts.view = layout
            self.choose()
            self.config = dict(source, phase=phase, recognise=self.shooter, media_root=self.folder / "replays",
                               rack_event=self.rack_event, labels=self.labels, stance_weights=self.weights(), cue_watch=CueWatch())
            self.config["settings"] = DEFAULTS | source.get("settings", {})
            # One extra video second to verify a drop after normal settling.
            self.config["settings"]["settle_s"] += 1.0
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
        self.shooter.set_turn(view["rack"], view["next"] if len(self.group) == 2 else None)
        left = tuple(view["remaining"])
        last = view["shots"][-1] if view["shots"] else None
        self.in_hand = bool(last and last["foul"] and not last["ends_rack"])
        self.examples = self.book.false_examples()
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

    def delayed(self, shot, number, pocket, reason):
        self.book.delayed(self.match, shot, number, pocket, reason)
        self.config["safety_view"] = None
        self.refresh()
        self.note(self.seconds, f"{number or 'Cue ball'} at {pocket.replace('_', ' ')} · {reason or 'delayed fall'}")

    def publish(self, picture, crops, aim, t, moving):
        with self.lock:
            self.frame, self.seconds = picture, t
            self.save()
            now = self.config.get("table_now")
            if now and now["t"] != self.looked and self.config.get("phase") != "setup":
                try:
                    if not self.config.get("placement_pause"):
                        self.observe_cue(now)
                        if moving or self.pocket_watch.items:
                            boxes = []
                            if self.shooter.layout == "overhead" and self.shooter.frame is not None:
                                h,w = self.shooter.frame.shape[:2]
                                boxes = [(l/w,u/h,r/w,b/h) for l,u,r,b in (p["box"] for p in self.shooter.people)]
                            # table_now is sampled before tracker.update; moving is the final state.
                            if moving:
                                self.pocket_frames.append((now, boxes))
                            else:
                                self.pocket_watch.update(dict(now, moving=False), boxes, self.delayed)
                        self.watch(now)
                except sqlite3.Error:
                    self.table, self.problem = self.again(), "The end of a rack could not be saved yet. Check the free space on this computer."

    def record(self, e):
        with self.lock:
            if self.config.get("phase") == "setup" or self.config.get("placement_pause"):
                return
            if e.get("camera"):
                self.pocket_frames.clear()
                self.contact_watch = None
                for item in self.pocket_watch.items.values():
                    item.update(blocked=True, missing=0)
                self.notes.append(dict(time=e["time"], text=e["camera"].capitalize()))
            elif e.get("pending"):
                self.pocket_frames.clear()
                # The tracker can start a new event on the very frame of replacement,
                # before publish() observes that frame.
                now = self.config.get("table_now")
                if self.covered and self.contact_watch and now and now["ready"] and now["pockets"] >= 4:
                    cue = next(((x, y) for n, x, y in now["balls"] if not n), None)
                    if cue:
                        self.check_pickup(now["t"], cue, False)
                self.contact_watch = None
                lip = self.pocket_watch.items.get(0)
                self.pocket_watch.items.clear()
                self.config["safety_view"] = None
                start = e["time"] - self.config.get("start", 0)
                self.shooter.hold(start)
                call = self.name(self.shooter.decide(start))
                call["referee_racking"] = abs(e["time"] - self.racking_at) < 1.2
                call["referee_hand"] = abs(e["time"] - self.official_hand_at) < .8
                if lip:
                    call["cue_lip"] = lip
                self.calls = {e["capture_id"]: call}
                self.pickups = {e["capture_id"]} if abs(e["time"] - self.pickup_at) < 0.8 else set()
                watch = self.config.get("cue_watch")
                if watch:
                    call["hand"] = abs(e["time"] - watch.hand_at) < .65
                    call["cue_stroke"] = abs(e["time"] - watch.strike_at) < .45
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
                PocketWatch.verify(e, self.pocket_frames)
                self.pocket_frames.clear()
                early = self.calls.pop(e["capture_id"], {}) or {}
                for key in ("hand", "cue_stroke"):
                    e[key] = early.get(key, False)
                self.current = None
                start = e["time"] - self.config.get("start", 0)
                e["pickup"] = e["capture_id"] in self.pickups or abs(e["time"] - self.pickup_at) < 0.8
                e["referee_racking"] = early.get("referee_racking") or abs(e["time"] - self.racking_at) < 1.2
                e["referee_hand"] = early.get("referee_hand") or abs(e["time"] - self.official_hand_at) < .8
                held = self.shooter.held
                e["posture"] = bool(held and sum(any(p["aim"] for p in people)
                                    for t, _, people in held[1] if abs(t - start) < 0.6) >= 2)
                # A ball tipping into the mouth can itself start the motion tracker.
                lip = early.get("cue_lip")
                if (lip and e.get("scratch") and not any(e.get(k) for k in
                        ("pots", "first", "rails", "cue_stroke", "aim", "posture")) and self.mode != "ready"):
                    watch = self.pocket_watch
                    path = (e.get("paths") or {}).get("cue_ball", [])
                    start_pos = (e.get("rest") or {}).get("cue_ball")
                    if (start_pos and watch.distance(start_pos, lip["center"]) <= 1.6 and
                            all(watch.distance(p[1:], lip["center"]) <= 1.6 for p in path)):
                        reason = "Late scratch" if e["time"] - watch.end > 5 else None
                        if lip["blocked"] or e["hand"]:
                            reason = "Cue ball obscured"
                        self.delayed(watch.shot, 0, lip["pocket"], reason)
                        self.shooter.held = None
                        return
                skip = self.mode != "ready" and placement(e, self.rack["breaking"], self.in_hand or self.placing,
                                                          self.shooter.aspect, self.examples)
                if skip:
                    self.placing = True
                    self.note(e["time"], skip + " · not logged")
                    self.shooter.held, self.shooter.floor = None, start + (e.get("duration") or 0)
                    return
                self.mode = "auto"
                if e.get("after") and not e.get("unsure_yellow") and not e.get("review"):
                    from shotlog.safety import analyse
                    remaining = set(self.config.get("remaining", ())) - set(e.get("pots", []))
                    e["safety"] = analyse(e["after"], e.get("table_pockets", []), remaining, self.book.safety_examples())
                    e["auto_safety"] = self.labels["auto_safety"]
                    self.config["safety_view"] = e["safety"]
                self.placing = bool(e.get("review") and (e["pickup"] or e["hand"]))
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
                shot = self.book.add_camera(match, dict(e, who=call["who"]), call)
            except sqlite3.Error:
                self.problem = f"{len(self.unsaved)} shot(s) could not be saved yet. Check the free space on this computer."
                return
            self.unsaved.popleft()
            self.problem = ""
            if match == self.match:
                self.pocket_watch.start(shot, e)
                if self.pocket_watch.items:
                    self.pocket_watch.last = max(self.pocket_watch.end, self.seconds)
                self.contact_watch = None
                if (e.get("no_contact") and not any(e.get(k) for k in
                        ("review", "first", "pots", "scratch", "edge", "referee_racking"))
                        and not any(e.get("lost") or [])
                        and not any(points for name, points in e["paths"].items() if name != "cue_ball")):
                    self.contact_watch = dict(shot=shot, end=e["time"] + (e.get("duration") or 0),
                                              start=e["time"])
                self.refresh()
                if self.rack["stage"] == "end_candidate":
                    self.ended_at = e["time"] + (e.get("duration") or 0)

    def name(self, call):
        """From a shirt to a player. A shirt that two people wear only gives the team."""
        lean = [i for i, g in enumerate(self.group) if g == call["lean"]] if call["lean"] is not None else []
        who = {k: call[k] for k in ("code", "why", "line", "looks", "shares", "sample", "timeline")} | dict(
            lean=lean[0] if len(lean) == 1 else None, layout=self.shooter.layout, method=self.method)
        decision = self.player(call)
        expected = self.shooter.turn[1] if self.shooter.turn else None
        if len(self.group) == 2:
            who.update(turn_order=True, camera_player=decision["player"])
            if expected is not None and decision["player"] != expected:
                # The only person in view may be the opponent. Never train on that crop.
                who.update(code="turn", why="Assigned by turn order", sample=None)
                decision = dict(player=expected, team=None, score=0, why=who["why"])
        return decision | dict(who=who)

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
                watching=dict(shot=self.pocket_watch.shot, balls=list(self.pocket_watch.items),
                              left=round(max(0, self.pocket_watch.end+5-self.seconds), 1)) if self.running and self.pocket_watch.items else None,
                awaiting_pickup=self.contact_watch["shot"] if self.contact_watch and self.running else None,
                detection=dict(mode=self.mode, hand=self.in_hand or self.placing, examples=len(self.examples),
                               rack=self.table.what == "formed" or self.rack["breaking"]),
                sources=self.config.get("shown", []), live=self.config.get("live", False),
                people=[dict(track=p["track"], box=p["box"], shirt=p["shirt"], aiming=p["aim"] >= 0.5,
                             score=round(p.get("lock_score", p["votes"][p["shirt"] + 1]) if p["shirt"] is not None else 0, 2), samples=p["samples"], conf=round(p.get("conf", 1), 2),
                             label=p["kit"], official=p.get("official", False), crop=p["crop"]) for p in s.people] if self.running else [],
                rejected=[dict(box=p["box"], why=p["reject"], conf=round(p.get("conf", 1), 2)) for p in s.rejected] if self.running else [],
                stage=self.stage(), ready=self.ready_rack >= self.book.view(self.match)["rack"] if self.match else False,
                missed=self.missed, overlays=dict(self.labels),
                diagnostics=dict(layout=s.layout, player_model="approved" if self.config.get("stance_weights") else "original", stages=dict(s.stages), rejects=dict(s.rejects), crops=dict(s.crops), decided=dict(self.causes),
                                 advice=self.advice()),
                size=[w, h],
                shirts=dict(method=self.method, mode=self.profiles.mode, counts=shirts.counts(), officials=len(shirts.rows.get(None, ())), group=getattr(self, "group", []),
                            isolated=[len(shirts.isolated.get(i, [])) for i in range(shirts.count)],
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
