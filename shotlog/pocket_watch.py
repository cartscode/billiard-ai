"""Watch balls that came to rest at a pocket. All times are video seconds."""
import math
from scripts.first_contact import ball_size


class PocketWatch:
    @classmethod
    def verify(cls, event, frames):
        """Recover a moved ball lost at the mouth during the settling interval."""
        if not event.get("lost") or not frames or event.get("unsure_yellow"):
            return
        end = event["time"] + (event.get("duration") or 0)
        for n in list(event["lost"]):
            name = f"{n}_ball" if n else "cue_ball"
            missing = []
            for frame, boxes in reversed(frames):
                if frame["t"] < max(event["time"], end - .5):
                    break
                seen = [(x,y) for k,x,y in frame["balls"] if k == n]
                if not seen:
                    missing.append((frame, boxes))
                    continue
                if len(seen) != 1 or len(missing) < 5 or not frame["ready"]:
                    break
                watch = cls()
                watch.start(None, dict(event, after={name: seen[0]}, edge=[]))
                if n not in watch.items:
                    break
                watch.last = frame["t"]
                found = []
                for now, people in reversed(missing):
                    watch.update(dict(now, moving=False), people, lambda *args: found.append(args))
                if found and not found[0][3]:
                    event["lost"].remove(n)
                    if n:
                        event.setdefault("pots", []).append(n)
                    else:
                        event["scratch"] = True
                    event.setdefault("pocket_entries", {})[name] = [found[0][2], missing[-1][0]["t"]]
                break

    def __init__(self):
        self.items = {}
        self.shot = None

    def start(self, shot, event):
        self.items.clear()
        self.shot = shot
        pockets = event.get("table_pockets") or []
        if len(pockets) != 6 or event.get("review"):
            return
        self.diameter = ball_size(pockets)
        self.end = event["time"] + (event.get("duration") or 0)
        self.last = self.end
        ordered = sorted(pockets, key=lambda p: p[1])
        ordered = sorted(ordered[:3]) + sorted(ordered[3:])
        for name, pos in (event.get("after") or {}).items():
            n = 0 if name == "cue_ball" else int(name.split("_")[0])
            if n in event.get("pots", []) or (not n and event.get("scratch")):
                continue
            before = (event.get("rest") or {}).get(name)
            if n not in (event.get("edge") or []) and (not before or self.distance(before, pos) < .65):
                continue
            i = min(range(6), key=lambda k: self.distance(pos, ordered[k]))
            gap = self.distance(pos, ordered[i])
            if gap <= 1.5:
                pocket = ("top_" if i < 3 else "bottom_") + ("left","middle","right")[i%3]
                self.items[n] = dict(center=ordered[i], pocket=pocket, gap=gap, missing=0, blocked=False)

    def distance(self, a, b):
        return math.hypot(a[0]-b[0], (a[1]-b[1])*9/16) / self.diameter

    def update(self, now, people, report):
        t = now["t"]
        if not self.items:
            return
        if t < self.last or now["moving"]:
            self.items.clear()
            return
        gap, self.last = t-self.last, t
        for n, item in list(self.items.items()):
            center = item["center"]
            positions = [(x,y) for k,x,y in now["balls"] if k == n]
            if positions:
                dist = min(self.distance(p, center) for p in positions)
                if dist > 2:
                    del self.items[n]
                else:
                    item.update(gap=dist, missing=0, blocked=False)
                continue
            covered = any(l-.015 <= center[0] <= r+.015 and u-.025 <= center[1] <= b+.025 for l,u,r,b in people)
            mouth = any(self.distance(p,center) < .9 for p in now.get("mouths", []))
            hidden = any(self.distance((x,y),center) < 1.5 for _,x,y in now["balls"])
            if gap > .65 or covered or hidden or not mouth or not now["ready"] or now["pockets"] < 4:
                item.update(missing=0, blocked=True)
                continue
            if not item["missing"]:
                item["since"] = t
            item["missing"] += 1
            if item["missing"] < 5:
                continue
            reason = None
            if item["since"] - self.end > 5:
                reason = "Late fall after five seconds"
            elif item["blocked"] or item["gap"] > 1.25:
                reason = "Pocket view uncertain"
            report(self.shot, n, item["pocket"], reason)
            del self.items[n]
