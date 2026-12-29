"""Phase 1 nine-ball stats from per-frame YOLO detections. No packages needed."""
import json, math, os, time
from collections import Counter, deque
from statistics import median

if __package__:
    from .first_contact import gap
else:
    from first_contact import gap

OBJECT_BALLS = [f"{i}_ball" for i in range(1, 10)]
CUE, PLAYERS = "cue_ball", ("P1", "P2")

# Distances are in frame widths, times in seconds (so frame rate doesn't matter)
CFG = dict(
    aspect=9 / 16,      # frame height / width
    conf=0.35,
    move_speed=0.08,    # cue speed that starts a shot
    still_speed=0.015,  # below this a ball is at rest
    start_frames=2,     # consecutive fast frames needed
    push=0.005, push_s=0.5,  # a cue ball that moved this far in this time was struck, even if it stopped
    window_s=0.3,       # speed is measured over this window (hides box jitter)
    settle_s=1.0,       # everything at rest this long ends the shot
    gone_s=0.7, gone_frames=5,   # both needed before a ball counts as gone
    pocket_radius=0.035,
    drop_depth=0.45, drop_samples=8,  # mean squared depth in the mouth that counts as down
    edge_depth=1.0,                   # resting between the two: down or on the lip, cannot tell
    sure_depth=0.35,                  # one look this deep is enough
    exit_samples=3,                   # looks outside the mouth that cancel an entry
    near=0.03,                        # two ball widths: another ball may have touched this one
    rack_min_balls=7, rack_spread=0.12,
)


class Track:
    def __init__(self):
        self.hist, self.votes, self.seen, self.missed, self.pos = deque(), Counter(), 0.0, 0, None

    def add(self, pos, t, window):
        if self.missed:            # reappeared: don't treat the jump as speed
            self.hist.clear()
        self.pos, self.seen, self.missed = pos, t, 0
        self.hist.append((t, pos))
        while len(self.hist) > 2 and t - self.hist[1][0] >= window:
            self.hist.popleft()

    def velocity(self):
        if len(self.hist) < 2:
            return (0.0, 0.0)
        (t0, a), (t1, b) = self.hist[0], self.hist[-1]
        dt = max(t1 - t0, 1e-3)
        return ((b[0] - a[0]) / dt, (b[1] - a[1]) / dt)

    def speed(self):
        return math.hypot(*self.velocity())


class ShotTracker:
    def __init__(self, path="shot_events.json", on_shot_end=None, **cfg):
        self.cfg = {**CFG, **cfg}
        self.path, self.on_shot_end = path, on_shot_end   # hook for Phase 2
        self.player = "P1"                                # set by your manual toggle
        self.pocket_samples, self.pockets = [], []
        self.mouths = {}
        self.inside = set()
        self.depths, self.outside = {}, {}   # recent pocket depth, looks outside after an entry
        self.tracks, self.shots = {}, []
        self.rack_no, self.rack = 0, self._new_rack(active=False)
        self.stats = {p: dict(shots=0, pot_shots=0, pot_pct=0.0, balls_potted=0, fouls=0,
                              racks_won=0, current_run=0, best_run=0, dry_breaks=0,
                              break_and_runs=0, avg_shot_s=None) for p in PLAYERS}
        self.times = {p: [] for p in PLAYERS}
        self.shot, self.fast, self.still_since, self.settled_at = None, 0, None, None
        self.rest = {}   # positions before the cue started moving
        self.rests = deque()   # the last push_s seconds of them

    # ---------- public ----------
    def start_rack(self, t=0.0):
        self.inside.clear()
        self.rack_no += 1
        self.rack = self._new_rack(active=True)
        self.shot, self.settled_at = None, None
        for p in PLAYERS:
            self.stats[p]["current_run"] = 0
        return [self._event("rack_start", t, rack=self.rack_no)]

    def update(self, detections, t):
        """detections: [{'class', 'bbox': (x1,y1,x2,y2) normalized 0-1, 'conf'}]"""
        events = []
        self._ingest(detections, t)
        events += [self._event("pocket_exit", t, ball=name) for name in self.exits]

        if self.shot is None and self._is_rack():
            if not self.rack["active"] or self.rack["shots"]:
                events += self.start_rack(t)

        cue = self.tracks.get(CUE)
        if self.shot is None:
            moving = cue and not cue.missed and cue.speed() > self.cfg["move_speed"]
            earlier = self._struck(cue) if cue and not cue.missed and not moving else None
            self.fast = self.fast + 1 if moving or earlier else 0
            if not self.fast:
                # A ball the last look missed is still where it was.
                kept = {n: p for n, p in self.rest.items()
                        if n in self.tracks and self.tracks[n].missed and not self._gone(self.tracks[n], t)}
                self.rest = kept | self._telemetry()
                self.rests.append((t, self.rest))
                while t - self.rests[0][0] > self.cfg["push_s"]:
                    self.rests.popleft()
            elif earlier:
                self.rest = earlier
            if self.fast >= self.cfg["start_frames"]:
                events += self._start_shot(t)
                events += self._capture_entries(t)
        else:
            self._trace(t)
            events += self._capture_entries(t)
            resting = all(tr.speed() < self.cfg["still_speed"]
                          for tr in self.tracks.values() if not tr.missed)
            # wait until every missing ball has passed the debounce
            pending = any(tr.missed and not self._gone(tr, t) for tr in self.tracks.values())
            if resting:
                self.still_since = self.still_since or t
                if t - self.still_since >= self.cfg["settle_s"] and not pending:
                    events += self._end_shot(self.still_since, t)
            else:
                self.still_since = None

        if events:
            self.save()
        return events

    def forget(self, *names):
        """Drop balls between shots. They are picked up again under the name the next look gives."""
        for name in names:
            self.tracks.pop(name, None)
            self.rest.pop(name, None)
            self.rests.clear()

    def state(self):
        rack = {k: v for k, v in self.rack.items() if k != "clean_run"}
        rack["number"] = self.rack_no
        rack["balls_remaining"] = [i for i in range(1, 10) if i not in rack["potted"]]
        return dict(schema_version=1, updated=time.time(),
                    live=dict(player=self.player, in_shot=self.shot is not None),
                    rack=rack, stats=self.stats, shots=self.shots[-200:])

    def save(self):
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.state(), f, indent=1)
        try:
            os.replace(self.path + ".tmp", self.path)   # readers never see half a file
        except PermissionError:
            pass                                        # Windows: file busy, next save wins

    # ---------- internals ----------
    def _new_rack(self, active):
        return dict(active=active, shots=0, potted=[], winner=None, win_status=None,
                    break_result=None, break_player=None, break_and_run=False, clean_run=True)

    def _event(self, kind, t, **data):
        return dict(type=kind, t=round(t, 2), **data)

    def _center(self, b):
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2 * self.cfg["aspect"])

    def _ingest(self, detections, t):
        best = {}
        yellow = []
        self.exits = []
        for d in detections:
            if d["conf"] < self.cfg["conf"]:
                continue
            c = self._center(d["bbox"])
            if d["class"] == "pocket":
                if len(self.pocket_samples) < 180:
                    self._add_pocket(c)
                l, top, r, bottom = d["bbox"]
                if self.pockets:
                    closest = min(self.pockets, key=lambda p: math.dist(p, c))
                    if math.dist(closest, c) < 0.025 and r > l and bottom > top:
                        self.mouths[self._pocket_name(closest)] = (
                            (r-l)/2, (bottom-top)*self.cfg["aspect"]/2
                        )
            elif d["class"] in ("1_ball", "9_ball"):
                yellow.append((c, d["conf"], d["class"]))
            elif d["class"] not in best or d["conf"] > best[d["class"]][1]:
                best[d["class"]] = (c, d["conf"])

        # A ball that stays visible inside a pocket cannot start a second track.
        for name in tuple(self.inside):
            positions = [pos for pos, _, label in yellow if label == name]
            if name in best:
                positions.append(best[name][0])
            if positions and not self._inside_pocket(positions[0]):
                self.outside[name] = self.outside.get(name, 0) + 1
            elif positions:
                self.outside[name] = 0
            entered = self.shot and name in self.shot["entries"]
            if self.outside.get(name, 0) >= (self.cfg["exit_samples"] if entered else 1):
                self.inside.discard(name)
                self.outside.pop(name)
                if entered:   # it rolled back out, so it was never potted
                    del self.shot["entries"][name]
                    self.exits.append(name)
            else:
                best.pop(name, None)
                yellow = [item for item in yellow if item[2] != name]

        # Match existing yellow tracks BEFORE collapsing repeated class labels.
        # A second box at the same spot cannot establish a second ball.
        found, used = {}, set()
        pairs = sorted((math.dist(tr.pos, pos), -score, name, i)
                       for name, tr in self.tracks.items()
                       if name in ("1_ball", "9_ball") and not self._gone(tr, t)
                       for i, (pos, score, _) in enumerate(yellow))
        seen = {label for _, _, label in yellow}
        for distance, _, name, i in pairs:
            # The 9 can roll through the spot a moving 1 just left. Only a ball at rest, or one
            # whose own number is not in view, may be matched to the other number by position.
            if yellow[i][2] != name and name in seen \
                    and self.tracks[name].speed() >= self.cfg["still_speed"]:
                continue
            if distance < 0.012 and name not in found and i not in used:
                if all(math.dist(yellow[i][0], v[0]) >= 0.009 for v in found.values()):
                    found[name] = yellow[i]
                    used.add(i)
        for pos, score, name in sorted(yellow, key=lambda y: -y[1]):
            if name not in found and all(math.dist(pos, v[0]) >= 0.009 for v in found.values()):
                found[name] = (pos, score, name)

        # At the break a different ball can cross a track's previous position.
        # Reserve every observed non-yellow identity before updating positions.
        for k, (c, conf) in best.items():
            found[k] = (c, conf, k)

        for name, (c, conf, label) in found.items():
            tr = self.tracks.setdefault(name, Track())
            tr.add(c, t, self.cfg["window_s"])
            tr.votes[label] += conf
        for name, tr in self.tracks.items():
            if name not in found:
                tr.missed += 1

        # if the majority label changed, move the track to that name
        for name, tr in list(self.tracks.items()):
            top = tr.votes.most_common(1)[0][0]
            if top != name and top not in self.tracks:
                self.tracks[top] = self.tracks.pop(name)

    def _add_pocket(self, c):
        self.pocket_samples.append(c)
        groups = []
        for s in self.pocket_samples:
            g = next((g for g in groups if math.dist(g[0], s) < 0.05), None)
            g.append(s) if g else groups.append([s])
        groups = sorted(groups, key=len, reverse=True)[:6]
        self.pockets = [(median(x for x, _ in g), median(y for _, y in g)) for g in groups]

    def _pocket_name(self, p):
        xs, ys = [q[0] for q in self.pockets], [q[1] for q in self.pockets]
        row = "top" if p[1] < (min(ys) + max(ys)) / 2 else "bottom"
        third = (max(xs) - min(xs)) / 4
        col = "left" if p[0] < min(xs) + third else "right" if p[0] > max(xs) - third else "middle"
        return f"{row}_{col}"

    def _pocket_depth(self, pos):
        """(squared ellipse distance, pocket name): 0 is the pocket centre, 1 the edge of the mouth."""
        radius, found = self.cfg["pocket_radius"], (math.inf, None)
        for center in self.pockets:
            label = self._pocket_name(center)
            rx, ry = self.mouths.get(label, (radius * .45, radius * .45))
            dx, dy = pos[0] - center[0], pos[1] - center[1]
            depth = (dx / min(rx, radius))**2 + (dy / min(ry, radius))**2
            found = min(found, (depth, label), key=lambda f: f[0])
        return found

    def _inside_pocket(self, pos):
        """Use the pocket opening, not the wider disappearance search radius."""
        depth, label = self._pocket_depth(pos)
        return label if depth <= 1 else None

    def _dropped(self, name, pos):
        """Pocket name once a ball is clearly down.

        Where a detector draws the mouth decides how deep a ball on the lip seems to be, and
        that differs per model and picture size. Only a clearly deep ball is called down.
        _on_edge reports the doubtful ones.
        A ball that drops out of sight is handled by _near_pocket when the shot ends.
        """
        depth, label = self._pocket_depth(pos)
        recent = self.depths.setdefault(name, deque(maxlen=self.cfg["drop_samples"]))
        recent.append(depth)
        settled = len(recent) == recent.maxlen and sum(recent) / len(recent) <= self.cfg["drop_depth"]
        return label if settled or depth <= self.cfg["sure_depth"] else None

    def _on_edge(self, shot):
        """Balls that rolled to the edge of a pocket in this shot and are still visible there."""
        now, found = self._telemetry(), []
        for name, depths in self.depths.items():
            if name not in now or name in shot["entries"]:
                continue
            was = shot["before"].get(name)
            if median(depths) <= self.cfg["edge_depth"] and not (
                    was and math.dist(was, now[name]) <= 0.012):
                found.append(name)
        return sorted(found)

    def _capture_entries(self, t):
        events = []
        for name, tr in list(self.tracks.items()):
            if tr.missed or name not in OBJECT_BALLS + [CUE]:
                continue
            pocket = self._dropped(name, tr.pos)
            if not pocket or name in self.shot["entries"]:
                continue
            self.shot["entries"][name] = (pocket, t)
            self.inside.add(name)
            del self.tracks[name]
            events.append(self._event("pocket_entry", t, ball=name, pocket=pocket))
        return events

    def _near_pocket(self, tr):
        """Last seen at a pocket, or heading into one when it vanished (fast pots)."""
        vx, vy = tr.velocity()
        for ahead in (0.0, 0.05, 0.1, 0.15):
            p = (tr.pos[0] + vx * ahead, tr.pos[1] + vy * ahead)
            for q in self.pockets:
                if math.dist(p, q) <= self.cfg["pocket_radius"]:
                    return self._pocket_name(q)
        return None

    def _at_rest(self, name, tr, shot):
        """Not on its way anywhere when last seen: untouched in this shot, or already stopped.

        Such a ball may be hidden by a hand or a player, so its absence is no proof of a pot.
        """
        was, a = shot["before"].get(name), self.cfg["aspect"]
        untouched = was and math.dist(was, (tr.pos[0], tr.pos[1] / a)) <= 0.012
        return bool(untouched) or tr.speed() < self.cfg["still_speed"]

    def _passed(self, tr, shot):
        """Another ball came close to where this one was last seen."""
        a = self.cfg["aspect"]
        for name, path in shot["paths"].items():
            line = [shot["before"][name]] if name in shot["before"] else []
            line += [p[1:] for p in path]
            line = [(x, y * a) for x, y in line]
            if any(gap(p, q, tr.pos) < self.cfg["near"] for p, q in zip(line, line[1:])) and \
                    self.tracks.get(name) is not tr:
                return True
        return False

    def _gone(self, tr, t):
        return tr.missed >= self.cfg["gone_frames"] and t - tr.seen >= self.cfg["gone_s"]

    def _is_rack(self):
        balls = [self.tracks[n] for n in OBJECT_BALLS
                 if n in self.tracks and not self.tracks[n].missed]
        nine = self.tracks.get("9_ball")
        if len(balls) < self.cfg["rack_min_balls"] or not nine or nine.missed:
            return False
        return (all(b.speed() < self.cfg["still_speed"] for b in balls)
                and max(math.dist(a.pos, b.pos) for a in balls for b in balls)
                < self.cfg["rack_spread"])

    def _start_shot(self, t):
        events = [] if self.rack["active"] else self.start_rack(t)
        is_break = self.rack["shots"] == 0 and not self.rack["potted"]
        since = None
        if self.settled_at is not None:
            since = round(t - self.settled_at, 2)
        self.shot = dict(id=len(self.shots) + 1, rack=self.rack_no, player=self.player,
                         start=round(t, 2), is_break=is_break, time_before_s=since,
                         before=self.rest, paths={}, first_moved=None, entries={})
        self.fast, self.still_since = 0, None
        self.depths.clear()
        return events + [self._event("shot_start", t, player=self.player, shot=self.shot["id"])]

    def _struck(self, cue):
        """Positions before a hit that stopped the cue ball at once: it moved a little and another ball runs."""
        if not any(tr.speed() > self.cfg["move_speed"] and not tr.missed
                   for n, tr in self.tracks.items() if n in OBJECT_BALLS):
            return None
        a = self.cfg["aspect"]
        for _, rest in self.rests:
            if CUE in rest and math.dist((rest[CUE][0], rest[CUE][1] * a), cue.pos) > self.cfg["push"]:
                return rest
        return None

    def _telemetry(self):
        a = self.cfg["aspect"]
        return {n: [round(tr.pos[0], 4), round(tr.pos[1] / a, 4)]
                for n, tr in self.tracks.items() if not tr.missed}

    def _trace(self, t):
        """Ball paths, and the first object ball to move (local lowest-ball check)."""
        moved = []
        for name, xy in self._telemetry().items():
            path = self.shot["paths"].setdefault(name, [])
            start = self.shot["before"].get(name)
            last = path[-1][1:] if path else start
            if last and math.dist(last, xy) > 0.01:
                path.append([round(t, 2), *xy])
            if name != CUE and start and math.dist(start, xy) > 0.012:
                moved.append(int(name.split("_")[0]))
        if moved and self.shot["first_moved"] is None:
            self.shot["first_moved"] = moved[0] if len(moved) == 1 else 0   # 0 = unclear

    def _end_shot(self, end, t):
        shot, self.shot = self.shot, None
        p, rack, events = shot["player"], self.rack, []
        st = self.stats[p]
        potted, scratch = [], False

        shot["edge"] = self._on_edge(shot)
        shot["lost"] = []   # went out of sight without a clear way into a pocket: down, or hidden
        entries = dict(shot["entries"])
        for name, tr in list(self.tracks.items()):
            if tr.missed:
                pocket = self._near_pocket(tr)
                if name not in entries and (bool(pocket) == self._at_rest(name, tr, shot)
                                            or not pocket and self._passed(tr, shot)):
                    # At rest near a pocket: down, or hidden. On the run elsewhere, or gone as another
                    # ball came by: too fast to follow.
                    shot["lost"].append(name)
                    pocket = None
                entries.setdefault(name, (pocket, tr.seen))
                del self.tracks[name]
        for name, (pocket, seen) in entries.items():
            if not pocket:
                events.append(self._event("ball_lost", seen, ball=name))
            elif name == CUE:
                scratch = True
                events.append(self._event("scratch", seen, player=p, pocket=pocket))
            elif int(name.split("_")[0]) not in rack["potted"]:
                num = int(name.split("_")[0])
                potted.append(dict(ball=num, pocket=pocket, t=round(seen, 2)))
                events.append(self._event("pot", seen, player=p, ball=num, pocket=pocket))

        nums = [x["ball"] for x in potted]
        rack["shots"] += 1
        rack["potted"] += [n for n in nums if not (n == 9 and scratch)]  # 9 gets spotted

        st["shots"] += 1
        st["pot_shots"] += bool(nums)
        st["pot_pct"] = round(100 * st["pot_shots"] / st["shots"], 1)
        st["fouls"] += scratch
        st["balls_potted"] += 0 if scratch else len(nums)
        st["current_run"] = 0 if scratch or not nums else st["current_run"] + len(nums)
        st["best_run"] = max(st["best_run"], st["current_run"])
        for other in PLAYERS:
            if other != p:
                self.stats[other]["current_run"] = 0
        if shot["time_before_s"] is not None:
            self.times[p].append(shot["time_before_s"])
            st["avg_shot_s"] = round(sum(self.times[p]) / len(self.times[p]), 1)

        if shot["is_break"]:
            rack["break_player"] = p
            rack["break_result"] = "scratch" if scratch else "made" if nums else "dry"
            st["dry_breaks"] += not nums
        if scratch or not nums or p != rack["break_player"]:
            rack["clean_run"] = False

        if 9 in nums and not scratch:
            # provisional until Phase 2 confirms the lowest ball was hit first
            rack.update(active=False, winner=p, win_status="provisional")
            st["racks_won"] += 1
            rack["break_and_run"] = rack["clean_run"]
            st["break_and_runs"] += rack["clean_run"]
            events.append(self._event("rack_end", end, winner=p,
                                      break_and_run=rack["break_and_run"]))

        shot.update(end=round(end, 2), potted=potted, scratch=scratch,
                    after=self._telemetry(), ai=None)
        self.shots.append(shot)
        self.settled_at = end
        events.append(self._event("shot_end", end, shot=shot["id"], player=p, potted=nums))
        if self.on_shot_end:
            self.on_shot_end(shot)
        return events
