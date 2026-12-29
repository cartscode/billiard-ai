"""What a correction teaches. The match profile improves at once, but only from a clear picture of the right person.

Training data is something else: a sample waits for a review, and nothing here trains a model. A prediction is never
learned from. Only shots that the operator confirmed are used.
"""

import json
import threading
from datetime import datetime

import numpy as np

ALIKE = 0.2  # two shirts this close look the same
KEPT = 5  # old jerseys per player


def apart(a, b):
    return float(np.sqrt(((np.asarray(a, float) - np.asarray(b, float)) ** 2).sum() / 2))


class Lessons:
    def __init__(self, live, file):
        self.live, self.file, self.last, self.lock = live, file, None, threading.Lock()
        try:
            self.jerseys = json.loads(file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            self.jerseys = []

    # ------------------------------------------------------------ one correction

    def shot(self, shot):
        match = self.live.book.match_of(shot)
        return match, next((s for s in self.live.book.view(match)["shots"] if s["id"] == shot), None)

    def corrected(self, shot):
        """The operator said who played. Returns what was learned from it, or why nothing was."""
        match, s = self.shot(shot)
        self.drop(match, shot, s and s["confirmed"])
        self.last = None
        if not s or s["confirmed"] is None or s["source"] != "camera" or match != self.live.match:
            return None
        facts = self.live.book.facts(shot)
        who, player = facts.get("who") or {}, s["confirmed"]
        name = self.live.book.setup(match)["players"][player]["name"]
        self.last = dict(shot=shot, player=player, used=False, region=bool(s["clip"]), similar=self.similar(shot))
        fits = self.fits(who, player)
        if not who.get("sample"):
            why = "The camera had no clear picture of one person for this shot"
        elif fits is False:
            why = f"The picture that was used shows somebody else, not {name}. It was not learned"
        elif fits is None and not who.get("line") and s["seen"] is None:
            why = "It is not clear whether that picture shows the right person. It was not learned"
        else:
            uid, _ = self.live.book.add_sample(match, shot, player, "shot", who["sample"], self.facts(s, facts), self.live.book.last_change(shot))
            used = self.add(uid, player, who["sample"], who.get("layout"))
            self.last.update(used=used, region=False)
            why = f"{name}'s shirt was learned from this shot" if used else "Kept for the review. The camera now has another angle, so this match does not use it"
        self.last["why"] = why
        return self.last

    def fits(self, who, player):
        return self.live.shooter.shirts.fits(self.live.group[player], who["sample"]) if who.get("sample") else None

    def add(self, uid, player, row, layout):
        live = self.live
        if layout != live.shooter.shirts.view or live.shooter.unsure:
            return False
        with live.shooter.lock:
            live.shooter.shirts.add(uid, live.group[player], row)
        live.learned(True)
        return True

    def drop(self, match, shot, player):
        """The shot now has another player, so its old samples say something wrong."""
        gone = [s["uid"] for s in self.live.book.samples(match) if s["shot"] == shot and s["player"] != player and s["state"] != "withdrawn"]
        for uid in gone:
            self.live.book.set_state(uid, "withdrawn", "The player was corrected again")
        self.withdraw(gone)

    def withdraw(self, uids):
        if uids:
            with self.live.shooter.lock:
                for uid in uids:
                    self.live.shooter.shirts.withdraw(uid)
            self.live.learned(True)

    @staticmethod
    def facts(s, facts):
        who = facts.get("who") or {}
        return dict(time=facts.get("time"), recording=facts.get("recording"), session=facts.get("session"), layout=who.get("layout"), rack=s["rack"],
                    rack_shot=s["rack_shot"], n=s["n"], event=facts.get("event"), track=who.get("track"), box=who.get("box"), line=who.get("line"),
                    seen=s["seen"], marks=facts.get("marks") or {}, replay=bool(facts.get("clip")))

    def region(self, shot, picture, region, player):
        """The right person, marked by hand in the replay of this shot."""
        import cv2

        from shotlog.shirts import look, usable

        match, s = self.shot(shot)
        facts = self.live.book.facts(shot)
        if match != self.live.match or not s or s["confirmed"] != player:
            raise ValueError("First say who played this shot")
        file = self.live.folder / "replays" / str(facts.get("clip")) / f"{int(picture)}.jpg"
        frame = cv2.imread(str(file)) if facts.get("clip") and file.is_file() else None
        if frame is None:
            raise ValueError("The replay of this shot was not recorded, so there is no picture to mark")
        h, w = frame.shape[:2]
        box = [region[0] * w, region[1] * h, region[2] * w, region[3] * h]
        if bad := usable(frame, box, "marked"):
            raise ValueError(f"That part of the picture cannot be used: {bad}. Mark only the shirt.")
        row = look(frame, box, "marked")
        if self.live.shooter.shirts.fits(self.live.group[player], row) is False:
            raise ValueError("That shirt looks like another player's, or like nobody's in this match. Mark the right person")
        more = self.facts(s, facts) | dict(picture=int(picture), region=[round(float(v), 4) for v in region])
        uid, _ = self.live.book.add_sample(match, shot, player, "region", row, more, self.live.book.last_change(shot))
        used = self.add(uid, player, row, (facts.get("who") or {}).get("layout"))
        self.last = dict(shot=shot, player=player, used=used, region=False, similar=[], why="The marked shirt was learned" if used else "Kept for the review")
        return self.last

    # ------------------------------------------------------------ the same mistake in other shots

    def similar(self, shot):
        """Other shots whose picture shows the same shirt, but with no player or another one. The operator decides about them."""
        match, s = self.shot(shot)
        who = self.live.book.facts(shot).get("who") or {}
        if not s or s["confirmed"] is None or not who.get("sample") or self.fits(who, s["confirmed"]) is False:
            return []
        out = []
        for o in self.live.book.view(match)["shots"]:
            if o["id"] == shot or o["confirmed"] is not None or o["source"] != "camera" or o["player"] == s["confirmed"]:
                continue
            other = self.live.book.facts(o["id"]).get("who") or {}
            if other.get("sample") and other.get("layout") == who.get("layout") and apart(other["sample"], who["sample"]) < ALIKE:
                out.append(dict(id=o["id"], n=o["n"], rack=o["rack"], rack_shot=o["rack_shot"], now=o["name"]))
        return out

    def apply(self, shot, others, sure):
        """Give the chosen shots the same player, as one change that one undo takes back."""
        match, s = self.shot(shot)
        allowed = {o["id"] for o in self.similar(shot)}
        if not others or not set(others) <= allowed:
            raise ValueError("Choose shots from the list")
        self.live.book.batch(match, lambda: [self.live.book.edit(o, dict(player=s["confirmed"])) for o in others], sure)
        for o in others:
            self.corrected(o)

    # ------------------------------------------------------------ the end of a rack or a match

    def stage(self):
        """Put the confirmed shots with a clear picture in line for the review. Never twice, and never a prediction."""
        live = self.live
        if not live.match:
            return 0
        done, n = {s["shot"] for s in live.book.samples(live.match)}, 0
        for s in live.book.view(live.match)["shots"]:
            if s["confirmed"] is None or s["source"] != "camera" or s["id"] in done:
                continue
            facts = live.book.facts(s["id"])
            who = facts.get("who") or {}
            if who.get("sample") and self.fits(who, s["confirmed"]):
                n += live.book.add_sample(live.match, s["id"], s["confirmed"], "shot", who["sample"], self.facts(s, facts), live.book.last_change(s["id"]))[1]
        self.remember()
        return n

    # ------------------------------------------------------------ the same player in the next match

    def remember(self):
        """Keep the jerseys of this match as a version of their own."""
        live, shirts = self.live, self.live.shooter.shirts
        if not live.match or not shirts.ready() or shirts.taught != shirts.view:
            return
        with self.lock:
            for i, p in enumerate(live.book.setup(live.match)["players"]):
                row = dict(who=p.get("id") or p["name"].lower(), name=p["name"], shirt=p["shirt"], match=live.match, layout=shirts.taught,
                           at=datetime.now().isoformat(timespec="seconds"), rows=[np.round(r, 4).tolist() for r in shirts.rows[live.group[i]]],
                           spots=list(map(str, shirts.spots.get(live.group[i], []))))
                mine = [j for j in self.jerseys if j["who"] == row["who"]]
                self.jerseys = [j for j in self.jerseys if j["who"] != row["who"]] + [j for j in mine if (j["match"], j["layout"]) != (live.match, shirts.taught)][-KEPT + 1 :] + [row]
            part = self.file.with_suffix(".tmp")
            part.write_text(json.dumps(self.jerseys), encoding="utf8")
            part.replace(self.file)

    def offers(self):
        """Jerseys from earlier matches that may fit. They are used only after a look at the picture and one click."""
        live, out = self.live, []
        if not live.running or live.mode not in ("preview", "lag"):
            return out
        shirts, players = live.shooter.shirts, live.book.setup(live.match)["players"]
        for i, p in enumerate(players):
            old = [j for j in self.jerseys if j["who"] == (p.get("id") or p["name"].lower()) and j["match"] != live.match and j["layout"] == shirts.view]
            if not old or shirts.rows.get(live.group[i]):
                continue
            j, why = old[-1], ""
            if j["shirt"].strip().lower() != p["shirt"].strip().lower():
                why = f"It was {j['shirt'] or 'another shirt'} then"
            elif not any(q["look"] is not None and min(apart(r, q["look"]) for r in j["rows"]) < 0.3 for q in live.shooter.people):
                why = "Nobody in the picture wears it now"
            out.append(dict(player=i, name=p["name"], shirt=j["shirt"], at=j["at"][:10], fits=not why, why=why))
        return out

    def use(self, player):
        offer = next((o for o in self.offers() if o["player"] == player), None)
        if not offer or not offer["fits"]:
            raise ValueError(offer["why"] if offer else "There is no earlier jersey for this player and this camera")
        live, players = self.live, self.live.book.setup(self.live.match)["players"]
        who = players[player].get("id") or players[player]["name"].lower()
        j = [j for j in self.jerseys if j["who"] == who and j["match"] != live.match and j["layout"] == live.shooter.shirts.view][-1]
        with live.shooter.lock:
            live.shooter.shirts.rows[live.group[player]] = [np.asarray(r, float) for r in j["rows"]]
            live.shooter.shirts.spots[live.group[player]] = list(j["spots"])
        live.learned(True)
