"""The shot log. The camera adds shots, the operator corrects them, and everything else is worked out from them.

Nothing derived is stored: racks, score, turns and statistics are recalculated from the shots, so one
correction also puts right whatever came after it. Every change is kept.
"""

import csv
import io
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime

POCKETS = ("top_left", "top_middle", "top_right", "bottom_left", "bottom_middle", "bottom_right")
FOULS = ("Scratch", "No ball hit", "Wrong ball first", "No rail", "Ball off the table", "Double hit", "Touched ball", "Other foul")
RESULTS = ("miss", "safety")
FIELDS = {"player", "pots", "foul", "result", "note", "checked", "deleted", "rack_end"}
BALLS = list(range(1, 10))
TABLES = """
create table if not exists placement_reset (id integer primary key, cutoff integer);
create table if not exists match (id text primary key, started text, setup text);
create table if not exists shot (id integer primary key autoincrement, match text, pos real, source text, camera text, now text);
create table if not exists change (id integer primary key autoincrement, match text, shot integer, at text, kind text, before text, after text, undone integer default 0);
create index if not exists by_match on shot (match, pos);
"""


class Review(ValueError):
    """The change would move later shots to another rack. Nothing was written: the operator has to agree first."""

    def __init__(self, effects):
        super().__init__(f"This moves {len(effects['moved'])} later shot(s) to another rack")
        self.effects = effects


def whole(value, low, high):
    return type(value) is int and low <= value <= high


def text(value, longest):
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:longest]


def check(change, players):
    """Refuse a correction that cannot be true, before anything is written."""
    if not isinstance(change, dict) or not change or set(change) - FIELDS:
        raise ValueError("Unknown correction")
    change = dict(change)
    if change.get("player") is not None and not whole(change["player"], 0, players - 1):
        raise ValueError("Choose a player of this match")
    if "pots" in change:
        pots = change["pots"]
        if not isinstance(pots, list) or not all(
            isinstance(p, dict) and whole(p.get("ball"), 1, 9) and p.get("pocket") in (None, *POCKETS) for p in pots
        ) or len({p["ball"] for p in pots}) != len(pots):
            raise ValueError("Choose each potted ball once, from 1 to 9")
        change["pots"] = [dict(ball=p["ball"], pocket=p.get("pocket")) for p in pots]
    if change.get("foul") not in (None, *FOULS):
        raise ValueError("Choose a foul from the list")
    if change.get("result") not in (None, *RESULTS):
        raise ValueError("Choose miss or safety")
    if "note" in change:
        change["note"] = text(change["note"], 300)
    if change.get("rack_end") is not None:
        end = change["rack_end"]
        if not isinstance(end, dict) or set(end) != {"winner"} or not (end["winner"] is None or whole(end["winner"], 0, 1)):
            raise ValueError("Choose the team that won the rack")
    for k in ("checked", "deleted"):
        if k in change and type(change[k]) is not bool:
            raise ValueError("Use yes or no")
    return change


class Book:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock, self.last = threading.RLock(), (None, None)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("pragma synchronous=full")  # a finished shot survives a power cut
        self.db.executescript(TABLES)

    def close(self):
        self.db.close()

    # ------------------------------------------------------------ writing

    def start(self, setup):
        players = setup.get("players") or []
        if len(players) not in (2, 4):
            raise ValueError("Choose two players, or four for doubles")
        clean = []
        for p in players:
            name = text(p.get("name"), 60)
            if not name:
                raise ValueError("Every player needs a name")
            clean.append(dict(id=text(p.get("id"), 40), name=name, shirt=text(p.get("shirt"), 30).lower()))
            if p.get("secondary"):
                clean[-1]["secondary"] = text(p["secondary"], 30).lower()
        ids = [p["id"] for p in clean if p["id"]]
        if len(set(ids)) != len(ids):
            raise ValueError("Choose different players")
        race = setup.get("race", 5)
        order, breaks, first = setup.get("order", "turns"), setup.get("breaks", "winner"), setup.get("first")
        if not whole(race, 1, 50) or order not in ("turns", "shots") or breaks not in ("winner", "alternate", "loser"):
            raise ValueError("Check the race, the playing order and the break rule")
        if first is not None and not whole(first, 0, len(clean) - 1):
            raise ValueError("Choose who breaks first")
        transitions, on_table = setup.get("transitions", "confirm"), setup.get("on_table")
        if transitions not in ("confirm", "auto"):
            raise ValueError("Choose who confirms the end of a rack")
        if on_table is not None and (not isinstance(on_table, list) or not on_table or not all(whole(b, 1, 9) for b in on_table)
                                     or len(set(on_table)) != len(on_table)):
            raise ValueError("Choose the balls that are on the table")
        key = uuid.uuid4().hex
        setup = dict(players=clean, race=race, order=order, breaks=breaks, first=first, transitions=transitions,
                     on_table=on_table and sorted(on_table))
        with self.lock, self.db:
            self.db.execute("insert into match values (?,?,?)", (key, datetime.now().isoformat(timespec="seconds"), json.dumps(setup)))
        return key

    def add_camera(self, match, facts, call):
        """facts: the finished shot from arena_capture. call: who the camera saw, or why not."""
        event = facts.get("capture_id")
        if event and (known := self.known(match, event)):
            return known  # the same message again
        entries = facts.get("pocket_entries") or {}
        now = dict(
            player=call["player"], team=call.get("team"), score=call.get("score", 0), why=call.get("why", ""),
            pots=[dict(ball=b, pocket=(entries.get(f"{b}_ball") or [None])[0]) for b in facts.get("pots", [])],
            foul="Scratch" if facts.get("scratch") else None, result=None, note="", checked=False, deleted=False, again=[],
        )
        if facts.get("review"):
            now["pending"] = True
        keep = ("time", "duration", "seconds", "aim", "first", "edge", "lost", "unsure_yellow", "rails", "clip", "clip_times",
                "confidence", "paths", "rest", "who", "review", "pickup", "hand", "posture", "cue_stroke", "no_contact",
                "safety", "auto_safety")
        return self.insert(match, "camera", now, {k: facts[k] for k in keep if facts.get(k) is not None} | ({"event": event} if event else {}))

    def known(self, match, event):
        with self.lock:
            row = self.db.execute("select id from shot where match=? and json_extract(camera, '$.facts.event')=?", (match, event)).fetchone()
        return row and row[0]

    def add_manual(self, match, data, sure=True):
        data = dict(data)
        after, time = data.pop("after", None), data.pop("time", None)
        if time is not None and (type(time) not in (int, float) or not 0 <= time < 1e7):
            raise ValueError("Check the time")
        players = len(self.setup(match)["players"])
        now = dict(player=None, team=None, score=1, why="", pots=[], foul=None, result=None, note="", checked=True,
                   deleted=False, again=[]) | check(data or dict(note=""), players)
        return self.insert(match, "operator", now, {} if time is None else dict(time=float(time)), after, sure)

    @contextmanager
    def writing(self, match, sure=True):
        """One change, written completely or not at all. Without "sure" it is refused when later shots change rack."""
        with self.lock, self.db:
            before = None if sure else self.view(match)
            yield
            if before and (effects := compare(before, self.view(match)))["moved"]:
                raise Review(effects)

    def insert(self, match, source, now, facts, after=None, sure=True):
        with self.writing(match, sure):
            self.setup(match)
            spots = [(i, p) for i, p in self.db.execute("select id, pos from shot where match=? order by pos", (match,))]
            pos = spots[-1][1] + 1 if spots else 1.0
            if after is not None:
                at = next((k for k, (i, _) in enumerate(spots) if i == after), None)
                if at is None:
                    raise ValueError("Unknown shot")
                if at + 1 < len(spots):
                    pos = (spots[at][1] + spots[at + 1][1]) / 2
            shot = self.db.execute("insert into shot (match,pos,source,camera,now) values (?,?,?,?,?)",
                                   (match, pos, source, json.dumps(dict(facts=facts, first=now)), json.dumps(now))).lastrowid
            if source == "operator":
                self.log(match, shot, "add", now | dict(deleted=True), now)
        return shot

    def log(self, match, shot, kind, before, after):
        self.db.execute("insert into change (match,shot,at,kind,before,after) values (?,?,?,?,?,?)",
                        (match, shot, datetime.now().isoformat(timespec="seconds"), kind, json.dumps(before), json.dumps(after)))

    def match_of(self, shot):
        with self.lock:
            row = self.db.execute("select match from shot where id=?", (shot,)).fetchone()
        if not row:
            raise ValueError("Unknown shot")
        return row[0]

    def safety_examples(self):
        with self.lock:
            rows = self.db.execute("""select json_extract(camera,'$.facts.safety.features'),
                json_extract(now,'$.safety_label') from shot
                where json_extract(now,'$.safety_label') is not null and not json_extract(now,'$.deleted')
                and json_extract(now,'$.foul') is null and json_array_length(now,'$.pots')=0""")
            return [(json.loads(features), label) for features, label in rows if features]

    def mark_safety(self, shot, label, automatic=False):
        if label not in ("safety", "miss"):
            raise ValueError("Choose Safety or Miss")
        match = self.match_of(shot)
        with self.writing(match):
            current = next((s for s in self.view(match)["shots"] if s["id"] == shot), None)
            if not current or current["result"] not in ("safety", "miss") or current["break"] or current["ends_rack"]:
                raise ValueError("Choose a non-scoring shot during a rack")
            before = json.loads(self.db.execute("select now from shot where id=?", (shot,)).fetchone()[0])
            if automatic and not current["safety_review"]:
                return match
            after = before | dict(result=label, safety_label=None if automatic else label)
            if after != before:
                self.write(match, shot, "edit", before, after)
        return match

    def edit(self, shot, change, sure=True, kind="edit", automatic=False):
        with self.writing(self.match_of(shot), sure):
            row = self.db.execute("select match, now from shot where id=?", (shot,)).fetchone()
            change = check(change, len(self.setup(row[0])["players"]))
            before = json.loads(row[1])
            if automatic and before["checked"]:
                return row[0]
            if not automatic and change.get("checked") and "player" not in change and not before.get("pending"):
                current = next((s for s in self.view(row[0])["shots"] if s["id"] == shot), None)
                if current and current["player"] != before["player"]:
                    change["player"] = current["player"]
            after = before | change
            if automatic:
                after["auto_review"] = True
            elif "player" in change or change.get("checked"):
                after.pop("auto_review", None)
            if "result" in change and change["result"] != before.get("result"):
                after["safety_label"] = change["result"]
            if "checked" not in change and set(change) & {"player", "pots", "foul", "result"}:
                after["checked"] = after["player"] is not None
            if change.get("player") is not None:
                after["team"] = None
            if after != before:  # pressing twice changes nothing
                self.write(row[0], shot, kind, before, after)
        return row[0]

    # ------------------------------------------------------------ racks

    def rack_shot(self, match, shot):
        shots = self.view(match)["shots"]
        found = shots[-1] if shot is None and shots else next((s for s in shots if s["id"] == shot), None)
        if not found:
            raise ValueError("Unknown shot")
        return found

    def auto_score(self, match, shot):
        """Recheck the winning shot under the write lock. Repeated requests are harmless."""
        with self.writing(match):
            s = self.rack_shot(match, shot)
            if not s.get("can_score"):
                return
            before = json.loads(self.db.execute("select now from shot where id=?", (shot,)).fetchone()[0])
            self.write(match, shot, "auto_score", before, before | dict(auto_score=True))

    def close_rack(self, match, winner, shot=None, sure=True, kind="rack"):
        """The rack ended with this shot (default: the last one). winner: a team, or None when nobody knows yet."""
        with self.lock:
            s, setup = self.rack_shot(match, shot), self.setup(match)
            change = dict(rack_end=dict(winner=winner))
            if winner is not None and s["player"] is None and 9 in [p["ball"] for p in s["pots"]] and not s["foul"] and len(setup["players"]) == 2:
                change["player"] = winner  # who made the 9 is who won
            return self.edit(s["id"], change, sure, kind)

    def reject_rack(self, match, shot=None, sure=True):
        """The rack did not end with this shot: the 9 is not down."""
        with self.lock:
            s = self.rack_shot(match, shot)
            change = dict(rack_end=None)
            if s["ends_rack"] and 9 in [p["ball"] for p in s["pots"]] and not s["foul"]:
                change["pots"] = [p for p in s["pots"] if p["ball"] != 9]
            return self.edit(s["id"], change, sure, "rack")

    def pickup_foul(self, match, shot):
        """Amend only the latest untouched stroke. Keep the original shooter."""
        with self.writing(match):
            row = self.db.execute("select id,now,camera from shot where match=? order by pos desc limit 1",
                                  (match,)).fetchone()
            if not row or row[0] != shot:
                return False
            before, camera = json.loads(row[1]), json.loads(row[2])
            if (before != camera["first"] or not camera["facts"].get("no_contact")
                    or before.get("pending") or before["foul"] or before["pots"]):
                return False
            self.write(match, shot, "pickup_foul", before, before | dict(foul="No ball hit", pickup_foul=True))
            return True

    def delayed(self, match, shot, ball, pocket=None, reason=None, decision=None, sure=False):
        with self.writing(match, sure):
            row = self.db.execute("select now,camera from shot where id=? and match=?", (shot, match)).fetchone()
            before = json.loads(row[0]) if row else {}
            if not before or before["deleted"] or before.get("pending"):
                return
            waiting = dict(before.get("falls", {}))
            key = str(ball)
            if decision is not None:
                if key not in waiting or decision not in ("count", "leave"):
                    raise ValueError("Choose a pending pocket decision")
                pocket = waiting.pop(key)["pocket"]
            elif before.get("rack_end") or (before["checked"] and any(
                    before[k] != json.loads(row[1])["first"][k] for k in ("pots","foul","result"))):
                reason = reason or "Shot already reviewed"
            elif self.db.execute("select 1 from shot where match=? and id>? and not json_extract(now,'$.deleted')",
                                 (match,shot)).fetchone():
                reason = "Another shot was already logged"
            after = before | dict(falls=waiting)
            if reason:
                waiting[key] = dict(pocket=pocket, reason=reason)
            elif decision == "leave":
                after["held_up"] = [*before.get("held_up", []), ball]
            else:
                if ball == 0:
                    after["foul"] = "Scratch"
                elif not any(p["ball"] == ball for p in before["pots"]):
                    after["pots"] = before["pots"] + [dict(ball=ball, pocket=pocket)]
                after.update(result=None, safety_label=None, delayed=True)
            if before != after:
                self.write(match, shot, "edit" if decision else "delayed", before, after)

    def write(self, match, shot, kind, before, after):
        self.db.execute("update shot set now=? where id=?", (json.dumps(after), shot))
        self.log(match, shot, kind, before, after)

    def undo(self, match, sure=True):
        with self.writing(match, sure):
            row = self.db.execute("select id, shot, before, kind from change where match=? and kind in ('edit','add','rack','false_shot','valid_shot','delayed','pickup_foul','auto_score') and undone=0 "
                                  "order by id desc limit 1", (match,)).fetchone()
            if not row:
                raise ValueError("There is nothing to undo")
            now = json.loads(self.db.execute("select now from shot where id=?", (row[1],)).fetchone()[0])
            self.db.execute("update change set undone=1 where id=?", (row[0],))
            restored = json.loads(row[2])
            if row[3] == "auto_score":
                restored["score_manually"] = True
            self.write(match, row[1], "undo", now, restored)

    def seen_again(self, match, ball):
        """The camera still sees a ball that was logged as potted: ask about the shot that potted it."""
        with self.lock, self.db:
            view = self.view(match)
            for s in reversed(view["shots"]):
                just_ended = s is view["shots"][-1] and s["ends_rack"] and s["rack_end"] is None
                if (s["rack"] == view["rack"] or just_ended) and ball in [p["ball"] for p in s["pots"]]:
                    before = json.loads(self.db.execute("select now from shot where id=?", (s["id"],)).fetchone()[0])
                    self.write(match, s["id"], "camera", before, before | dict(checked=False, again=[*before["again"], ball]))
                    return

    # ------------------------------------------------------------ reading

    def setup(self, match):
        with self.lock:
            row = self.db.execute("select setup from match where id=?", (match,)).fetchone()
        if not row:
            raise ValueError("Unknown match")
        return json.loads(row[0])

    def matches(self):
        with self.lock:
            rows = self.db.execute("select m.id, m.started, m.setup, count(s.id) from match m left join shot s on s.match=m.id "
                                   "group by m.id order by m.started desc, m.rowid desc").fetchall()
        return [dict(id=i, started=at, players=[p["name"] for p in json.loads(s)["players"]], shots=n) for i, at, s, n in rows]

    def changes(self, match):
        with self.lock:
            rows = self.db.execute("select id,shot,at,kind,before,after,undone from change where match=? order by id", (match,)).fetchall()
        return [dict(id=i, shot=s, at=at, kind=k, undone=bool(u), before=json.loads(b), after=json.loads(a)) for i, s, at, k, b, a, u in rows]

    def resolve_motion(self, match, shot, valid):
        with self.lock, self.db:
            row = self.db.execute("select now from shot where id=? and match=?", (shot, match)).fetchone()
            before = json.loads(row[0]) if row else {}
            if not before.get("pending"):
                raise ValueError("This movement is no longer waiting for review")
            self.write(match, shot, "valid_shot" if valid else "false_shot", before,
                       before | dict(pending=False, deleted=not valid))

    def reset_examples(self):
        with self.lock, self.db:
            self.db.execute("insert or replace into placement_reset select 1,coalesce(max(id),0) from change")

    def false_examples(self):
        from shotlog.placement import signature
        with self.lock:
            rows = self.db.execute("select s.camera from change c join shot s on s.id=c.shot "
                                   "where c.id > coalesce((select cutoff from placement_reset where id=1),0) "
                                   "and c.kind='false_shot' and c.undone=0 order by c.id desc limit 200").fetchall()
        return [sig for row in rows if (sig := signature(json.loads(row[0])["facts"]))]

    def facts(self, shot):
        with self.lock:
            row = self.db.execute("select camera from shot where id=?", (shot,)).fetchone()
        if not row:
            raise ValueError("Unknown shot")
        return json.loads(row[0])["facts"]

    def revision(self, match):
        with self.lock:
            return self.db.execute("select (select count(*) from shot where match=?) || '.' || (select count(*) from change where match=?)",
                                   (match, match)).fetchone()[0]

    def view(self, match):
        """The whole match, worked out from its shots. Read it, do not change it: the same answer is given until something is written."""
        with self.lock:
            now = match, self.revision(match)
            if self.last[0] == now and not self.db.in_transaction:
                return self.last[1]
            setup = self.setup(match)
            started = self.db.execute("select started from match where id=?", (match,)).fetchone()[0]
            rows = self.db.execute("select id, source, camera, now from shot where match=? order by pos", (match,)).fetchall()
            view = dict(id=match, started=started, revision=now[1], **setup,
                        **replay(setup, [(i, s, json.loads(c), json.loads(n)) for i, s, c, n in rows]))
            if not self.db.in_transaction:  # a change that is refused later must not be remembered
                self.last = now, view
            return view

    def table(self, view):
        """The shots as rows, the same for every kind of file. New columns come last."""
        yield ["Shot", "Rack", "Time", "Player", "Suggested player", "Result", "Balls", "Pockets", "Foul", "First ball hit",
               "Shot seconds", "Seconds before", "Camera score", "Added by", "To check", "Note",
               "Rack shot", "Shot ID", "Break", "Confirmed", "Rack winner", "Why unknown"]
        winners = {r["last"]: "open" if r["winner"] is None else " and ".join(p["name"] for p in view["players"][r["winner"]::2])
                   for r in view["racks"] if r["state"] in ("candidate", "closed")}
        for s in view["shots"]:
            name = lambda k: "" if s[k] is None else view["players"][s[k]]["name"]
            yield [safe(v) for v in (
                s["n"], s["rack"], clock(s["time"]), name("player"), name("suggested"), s["result"], " ".join(str(p["ball"]) for p in s["pots"]),
                " ".join(p["pocket"] or "?" for p in s["pots"]), s["foul"] or "", s["first"] or "", s["duration"] or "", s["thinking"] or "",
                s["score"], s["by"], "; ".join(s["check"]), s["note"], s["rack_shot"], s["id"], "yes" if s["break"] else "",
                "yes" if s["confirmed"] is not None else "", winners.get(s["id"], ""), (s["who"].get("why") or "") if s["player"] is None else "")]

    def csv(self, match):
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(self.table(self.view(match)))
        return out.getvalue()

    def excel(self, match):
        from openpyxl import Workbook

        view, file, out = self.view(match), Workbook(), io.BytesIO()
        name = lambda k: "" if k is None else safe(view["players"][k]["name"])
        shots = file.active
        shots.title = "Shots"
        for row in self.table(view):
            shots.append(row)
        racks = file.create_sheet("Racks")
        racks.append(["Rack", "State", "Winner", "Shots", "Breaker", "Break", "Balls on the break", "Ends with shot ID"])
        for r in view["racks"]:
            b = r["break_shot"] or {}
            won = "" if r["winner"] is None else safe(" and ".join(p["name"] for p in view["players"][r["winner"]::2]))
            racks.append([r["rack"], r["state"], won, r["shots"], name(b.get("player")), b.get("outcome", ""),
                          " ".join(map(str, b.get("balls", []))), r["last"] if r["state"] != "open" else None])
        players = file.create_sheet("Players")
        keys = [k for k in view["stats"][0] if k != "name"]
        players.append(["Player", *(k.replace("_", " ").capitalize() for k in keys)])
        for s in view["stats"]:
            players.append([safe(s["name"]), *(s[k] for k in keys)])
        for sheet in file:
            sheet.freeze_panes = "A2"
        file.save(out)
        return out.getvalue()

    def export(self, match):
        """Everything about one match, for another program."""
        with self.lock:
            return dict(self.view(match), format="sharks-shotlog-2", changes=self.changes(match))


def safe(v):
    """A name such as =cmd() must stay text in a spreadsheet."""
    return "'" + v if isinstance(v, str) and v[:1] in tuple("=+-@\t\r") else v


def compare(before, after):
    """What a change does to the shots after it."""
    was = {s["id"]: (s["n"], s["rack"]) for s in before["shots"]}
    return dict(moved=[was[s["id"]][0] for s in after["shots"] if s["id"] in was and was[s["id"]][1] != s["rack"]],
                racks_before=before["rack"], racks_after=after["rack"], score_before=before["score"], score_after=after["score"])


def clock(t):
    return "" if t is None else f"{int(t) // 3600}:{int(t) // 60 % 60:02}:{int(t) % 60:02}"


def questions(now, facts, left, expected, names):
    """Everything about this shot that a person should look at."""
    asks = []
    if facts.get("no_contact") and not now["foul"]:
        asks.append("No object ball contact was detected. Check for a foul.")
    if now["player"] is None:
        asks.append("Who played? " + now["why"] if now["why"] else "Who played?")
    elif expected is not None and now["player"] != expected and not (facts.get("who") or {}).get("strong_override"):
        asks.append(f"{names[expected]} was expected to play")
    down = [p["ball"] for p in now["pots"]]
    asks += [f"The {b} was already down" for b in down if b not in left]
    first = facts.get("first")
    if first and first != left[0] and not now["foul"]:
        asks.append(f"The {first} was hit first, but the {left[0]} was lowest")
    asks += [f"The {b} is at the edge of a pocket" for b in facts.get("edge", []) if b not in down and b not in now.get("held_up", []) and not (b == 0 and now["foul"])]
    asks += [f"The {b} disappeared near a pocket" for b in facts.get("lost", []) if b not in down]
    if facts.get("unsure_yellow"):
        asks.append("The picture was too unclear to tell the 1 or the 9")
    asks += [f"The {b} is still on the table" for b in now["again"]]
    return asks


def replay(setup, rows):
    names = [p["name"] for p in setup["players"]]
    count = len(names)
    stats = [dict(name=n, shots=0, pot_shots=0, balls=0, misses=0, safeties=0, fouls=0, breaks=0, racks=0, best_run=0, times=[]) for n in names]
    on_table = setup.get("on_table")  # the logger joined in the middle of a rack
    slot, left, score, waiting, shots = [0, 0], (on_table or BALLS)[:], [0, 0], [], []
    rack, breaking, winner, run = 1, not on_table, None, (None, 0)
    begin = lambda: dict(rack=rack, state="open", winner=None, suggested_winner=None, shots=0, first=None, last=None, by=None,
                         started=None, ended=None, break_shot=None, score_after=None)
    racks = [begin()]
    expected = opener = setup["first"]
    if expected is not None:
        slot[expected % 2] = expected // 2
    for s in stats:
        s.update(successful_safeties=0, failed_safeties=0, safety_escapes=0, forced_fouls=0, re_safeties=0)
    movements = []
    for shot, source, camera, now in rows:
        if now["deleted"]:
            continue
        if now.get("pending"):
            facts = camera["facts"]
            movements.append(dict(id=shot, time=facts["time"], reason=facts["review"], player=now["player"],
                                  expected=expected, clip=len(facts.get("clip_times") or []) if facts.get("clip") else 0))
            continue
        facts, player, foul = camera["facts"], now["player"], now["foul"]
        # Recompute inferred turns after an earlier correction. Respect explicit edits.
        who = facts.get("who") or {}
        confirmed = now["checked"] and not now.get("auto_review")
        if (count == 2 and expected is not None and not confirmed and source == "camera"
                and (who.get("turn_order") or who.get("layout") or who.get("code") == "turn" or who.get("strong_override"))):
            player = expected
            now = now | dict(player=player)
            if who.get("camera_player", camera["first"]["player"]) != expected:
                who = dict(who, code="turn", why="Assigned by turn order", sample=None)
                facts = facts | dict(who=who)
                now = now | dict(score=0)
        asks = questions(now, facts, left, expected, names)
        if now["checked"]:
            asks = []
        falls = now.get("falls", {})
        asks.extend(f"{v['reason']} · {'cue ball' if k == '0' else 'ball ' + k}" for k, v in falls.items())
        suggested, reason = None, ""
        if player is None:
            suggested = expected
            reason = "turn order"
            if not breaking and shots and count == 2:
                previous = shots[-1]
                reason = ("successful break" if previous["break"] else "previous pot") if previous["result"] == "pot" else (
                    "dry break" if previous["break"] and previous["result"] == "miss" else "previous " + previous["result"])
            if now["team"] is not None and (expected is None or expected % 2 != now["team"]):
                suggested = now["team"] + 2 * slot[now["team"]] if count == 4 else now["team"]
                reason = "team shirt"
            lean = (facts.get("who") or {}).get("lean")
            if count == 2 and lean in (0, 1) and now["team"] is None:
                if suggested is None:
                    suggested, reason = lean, "camera evidence"
                elif suggested == lean:
                    reason += " + camera evidence"
                else:
                    reason += " · camera disagrees"
        potted = [p["ball"] for p in now["pots"] if p["ball"] in left]
        result = "foul" if foul else "pot" if potted else now["result"] or "miss"
        analysis = None if now.get("delayed") else facts.get("safety")
        if analysis and analysis["low"] != next((n for n in left if n not in potted), None):
            analysis = None
        eligible = bool(analysis and not breaking and not now.get("rack_end") and not foul and not now["pots"])
        review = False
        if eligible and facts.get("auto_safety") and not now["result"] and not facts.get("no_contact"):
            if analysis["score"] >= 60:
                result = "safety"
            elif analysis["score"] >= 35:
                review = True
                asks.append("Possible safety. Was the difficult leave intentional?")
        shots.append(dict(
            falls=falls, delayed=bool(now.get("delayed")),
            identity_conflict=not now["checked"] and not (facts.get("who") or {}).get("strong_override") and (expected is not None and player is not None and player != expected
                              or (facts.get("who") or {}).get("code") == "conflict" or "camera disagrees" in reason),
            safety=analysis, safety_review=review,
            id=shot, n=len(shots) + 1, match_shot=len(shots) + 1, rack=rack, rack_shot=racks[-1]["shots"] + 1, time=facts.get("time"), player=player, name=None if player is None else names[player],
            team=player % 2 if player is not None else now["team"], suggested=suggested, estimate_reason=reason if suggested is not None and not now["checked"] else "",
            score=now["score"], result=result, pots=now["pots"],
            foul=foul, first=facts.get("first"), duration=facts.get("duration"), thinking=facts.get("seconds"), check=asks, note=now["note"],
            source=source, by="camera" if source == "camera" and (same(now, camera["first"]) or
                now.get("auto_review") or (who.get("code") == "turn" and not confirmed) or
                (now.get("pickup_foul") and not now["checked"])) else "operator",
            clip=len(facts.get("clip_times") or []) if facts.get("clip") else 0, clip_times=facts.get("clip_times") or [],
            original=camera["first"], has_path=bool(facts.get("paths")), expected=expected, seen=who.get("camera_player", camera["first"]["player"]) if source == "camera" else None,
            confirmed=player if confirmed else None, who={k: v for k, v in who.items() if k != "sample"},
            can_learn=bool((facts.get("who") or {}).get("sample")), rack_end=now.get("rack_end"), ends_rack=False, **{"break": breaking}))
        acting = player if player is not None else suggested
        if opener is None and breaking and rack == 1:
            opener = player
        if player is not None:
            s = stats[player]
            s["shots"] += 1
            s["breaks"] += breaking
            s["fouls"] += bool(foul)
            s["pot_shots"] += result == "pot"
            s["misses"] += result == "miss"
            s["safeties"] += result == "safety"
            if result == "safety" and analysis:
                s["successful_safeties" if analysis["score"] >= 60 else "failed_safeties"] += 1
            if len(shots) > 1:
                prior = shots[-2]
                if (prior["rack"] == rack and prior["result"] == "safety" and prior["player"] is not None
                        and prior["team"] != player % 2):
                    if foul:
                        stats[prior["player"]]["forced_fouls"] += 1
                    elif not asks:
                        s["safety_escapes"] += 1
                        s["re_safeties"] += result == "safety"
            s["balls"] += len(potted) if not foul else 0
            if facts.get("seconds"):
                s["times"].append(facts["seconds"])
        run = (player, (run[1] if run[0] == player else 0) + len(potted)) if result == "pot" and player is not None else (None, 0)
        if player is not None:
            stats[player]["best_run"] = max(stats[player]["best_run"], run[1])
        left = [b for b in left if b not in potted or (b == 9 and foul)]
        this = racks[-1]
        this.update(shots=this["shots"] + 1, first=this["first"] or shot, last=shot, ended=facts.get("time"))
        if this["shots"] == 1:
            this["started"] = facts.get("time")
        if breaking:
            this["break_shot"] = dict(shot=shot, player=player, time=facts.get("time"), balls=potted, scratch=foul == "Scratch", remaining=left[:],
                                      outcome="scratch" if foul == "Scratch" else "foul" if foul else "pot" if potted else "dry",
                                      speed=None)  # needs a measured table, which this camera does not have
        breaking = False
        if acting is None:
            expected = None
        else:
            team = acting % 2
            if count == 4:
                slot[team] = acting // 2
                if setup["order"] == "shots" or result != "pot":
                    slot[team] ^= 1
            team = team if result == "pot" else 1 - team
            expected = team + 2 * slot[team]
        end = now.get("rack_end")
        if 9 in potted and not foul or end:
            shots[-1]["ends_rack"] = True
            clear = now["checked"] or source == "operator" or facts.get("first") is not None  # it was seen which ball was hit first
            guess = player % 2 if player is not None else None
            won = end["winner"] if end else None
            if not end and setup.get("transitions", "auto") == "auto" and not asks and clear:
                won = guess
            if (not end and won is None and winner is None and guess is not None and not asks
                    and not now.get("score_manually") and not falls and not now["again"]
                    and not facts.get("unsure_yellow") and not shots[-1]["identity_conflict"]):
                if now.get("auto_score"):
                    won = guess
                else:
                    shots[-1]["can_score"] = True
            if won is None:
                waiting.append(rack)
            elif winner is None:
                score[won] += 1
                winner = won if score[won] >= setup["race"] else None
                if count == 2 or guess == won:
                    stats[won if count == 2 else player]["racks"] += 1
            this.update(state="candidate" if won is None else "closed", winner=won, suggested_winner=guess, score_after=score[:],
                        by=None if won is None else "operator" if end else "camera")
            rack, breaking, left, run = rack + 1, True, BALLS[:], (None, 0)
            if setup["breaks"] == "alternate":
                expected = None if opener is None else (opener + rack - 1) % count
            elif won is None:
                expected = None
            else:
                team = won if setup["breaks"] == "winner" else 1 - won
                expected = team + 2 * slot[team]
            racks.append(begin())
    for s in stats:
        rated = s["successful_safeties"] + s["failed_safeties"]
        s["safety_success_pct"] = round(100 * s["successful_safeties"] / rated) if rated else None
        tries, times = s["pot_shots"] + s["misses"], s.pop("times")
        s["pot_share"] = round(100 * s["pot_shots"] / tries) if tries else None
        s["average_seconds"] = round(sum(times) / len(times), 1) if times else None
    ended = bool(shots) and shots[-1]["ends_rack"]
    stage = "match_complete" if winner is not None else "playing" if not ended else "end_candidate" if waiting[-1:] == [rack - 1] else "rack_closed"
    return dict(shots=shots, racks=racks, stage=stage, stats=stats, score=score, rack=rack, remaining=left, breaking=breaking, next=expected, winner=winner,
                movements=movements, waiting_racks=waiting, to_check=len(movements) + sum(bool(s["check"]) for s in shots),
                unknown_shots=sum(s["player"] is None for s in shots))


def same(now, first):
    return all(now[k] == first[k] for k in ("player", "pots", "foul", "result", "checked"))
