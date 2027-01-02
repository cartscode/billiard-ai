"""Look at a part of a recording again. The result is only compared with the log; the operator chooses what changes."""

import math
import threading
import traceback

from shotlog.book import BALLS
from shotlog.shooter import Shooter

NEAR_S = 2.0  # a shot found again may start this much earlier or later


class Recheck:
    def __init__(self, live):
        self.live, self.halt, self.thread = live, threading.Event(), None
        self.clear()

    def clear(self):
        self.halt.set()
        self.part, self.found, self.rows, self.at, self.problem, self.match = None, [], None, 0, "", None

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def state(self):
        if not self.part:
            return None
        a, b = self.part
        return dict(start=a, end=b, running=self.running, done=round(max(0, min(1, (self.at - a) / (b - a))), 2), problem=self.problem, rows=self.rows)

    def start(self, a, b):
        live = self.live
        with live.lock:
            old = live.config
            if not live.recording or old.get("live"):
                raise ValueError("Only a recording can be checked again. Show it first.")
            if live.running and not old.get("frozen"):
                raise ValueError("Let the recording stand still first")
            if self.running:
                raise ValueError("A part is being checked already")
            if not all(type(v) in (int, float) and math.isfinite(v) for v in (a, b)) or not 0 <= a < b <= a + 900:
                raise ValueError("Choose a part of up to 15 minutes")
            self.clear()
            self.part, self.at, self.match, self.halt = (a, b), a, live.match, threading.Event()
            self.halt.wait = lambda timeout=None: self.halt.is_set()  # as fast as possible
            s = live.shooter
            again = Shooter(s.shirts, s.finder, s.names, s.layout)
            again.reader, again.areas, again.find_areas = s.reader, s.areas, lambda shape: s.areas
            again.unsure = True  # nothing is learned from looking twice
            start = max(0, a - 5)
            shots = live.book.view(live.match)["shots"]
            earlier = [x for x in shots if x["time"] is not None and x["time"] < a]
            rack = [] if not earlier or earlier[-1]["ends_rack"] else [x for x in earlier if x["rack"] == earlier[-1]["rack"]]
            left = [n for n in BALLS if n not in [p["ball"] for x in rack for p in x["pots"]]]
            self.config = dict(live=False, start=start, sources=old["sources"], settings=old["settings"] | dict(replay="off"), phase="playing", recognise=again,
                               labels=dict(clean=True), stance_weights=old.get("stance_weights"), layout=old.get("layout"), remaining=tuple(left), breaking=not rack, outside=old.get("outside"))
            self.thread = threading.Thread(target=self.work, args=(self.config, again, self.halt, (a, b)), daemon=True, name="recheck")
            self.thread.start()

    def work(self, config, shooter, halt, part):
        from shotlog.live import nothing_hit, run, stroke

        start = config["start"]

        def publish(picture, crops, aim, t, moving):
            shooter.rack_table(config.get("table_now") or dict(t=t, balls=[], moving=True))
            self.at = t
            if t >= part[1] and not moving or t >= part[1] + 20:
                halt.set()

        def record(e):
            if e.get("pending"):
                shooter.hold(e["time"] - start)
            elif e.get("kind") and part[0] <= e["time"] < part[1] and not (config["breaking"] and nothing_hit(e)):
                call = self.live.name(shooter.decide(e["time"] - start, stroke(e)))
                shooter.held = None
                self.found.append((e, call))
                over = 9 in e["pots"] and not e["scratch"]
                config.update(breaking=over, remaining=tuple(BALLS) if over else tuple(n for n in config["remaining"] if n not in e["pots"]))

        try:
            run(config, halt, publish, record)
        except EOFError:
            pass
        except Exception as exc:
            traceback.print_exc()
            self.problem = str(exc)[:200] or type(exc).__name__
        if not self.problem:
            self.rows = self.differences()
            self.at = part[1]

    def differences(self):
        live, (a, b) = self.live, self.part
        names = [p["name"] for p in live.book.setup(self.match)["players"]]
        old = [s for s in live.book.view(self.match)["shots"] if s["source"] == "camera" and s["time"] is not None and a <= s["time"] < b]
        rows = []
        for k, (e, call) in enumerate(self.found):
            s = min((s for s in old if abs(s["time"] - e["time"]) <= NEAR_S), key=lambda s: abs(s["time"] - e["time"]), default=None)
            now = dict(player=names[call["player"]] if call["player"] is not None else None, balls=sorted(e["pots"]), foul="Scratch" if e["scratch"] else None)
            if not s:
                rows.append(dict(key=f"add{k}", kind="add", time=e["time"], n=None, was=None, now=now, locked=False))
                continue
            old.remove(s)
            was = dict(player=s["name"], balls=sorted(p["ball"] for p in s["pots"]), foul=s["foul"])
            if now["player"] is None:
                now["player"] = was["player"]  # seeing less than before is no reason to change
            if now != was:
                rows.append(dict(key=f"change{k}", kind="change", time=s["time"], n=s["n"], id=s["id"], was=was, now=now, locked=s["by"] == "operator"))
        for s in old:
            was = dict(player=s["name"], balls=sorted(p["ball"] for p in s["pots"]), foul=s["foul"])
            rows.append(dict(key=f"remove{s['id']}", kind="remove", time=s["time"], n=s["n"], id=s["id"], was=was, now=None, locked=s["by"] == "operator"))
        return sorted(rows, key=lambda r: r["time"])

    def apply(self, keys, sure=False):
        """Do the chosen changes as one. What the operator corrected by hand is never touched."""
        live = self.live
        chosen = [r for r in self.rows or [] if r["key"] in (keys or ())]
        if not chosen or len(chosen) != len(set(keys)) or self.match != live.match or any(r["locked"] for r in chosen):
            raise ValueError("Choose changes from the list. Shots that you corrected yourself stay as they are.")

        def work():
            for r in chosen:
                if r["kind"] == "remove":
                    live.book.edit(r["id"], dict(deleted=True))
                    continue
                e, call = self.found[int(r["key"].removeprefix(r["kind"]))]
                if r["kind"] == "add":
                    live.book.add_again(self.match, dict(e, who=call["who"]) | live.origin(), call)
                else:
                    entries = e.get("pocket_entries") or {}
                    change = dict(pots=[dict(ball=n, pocket=(entries.get(f"{n}_ball") or [None])[0]) for n in e["pots"]], foul=r["now"]["foul"])
                    if call["player"] is not None:
                        change["player"] = call["player"]
                    live.book.edit(r["id"], change)

        live.book.batch(self.match, work, sure)
        self.rows = [r for r in self.rows if r not in chosen]


