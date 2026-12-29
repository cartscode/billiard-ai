"""The shot log. The camera adds shots, the operator corrects them, and everything else is worked out from them.

Nothing derived is stored: racks, score, turns and statistics are recalculated from the shots, so one
correction also puts right whatever came after it. Every change is kept.

Four answers to "who played" are kept apart: what the camera saw, whom the rules expect, what is only
predicted, and what the operator confirmed. Only the first and the last count for the statistics.
"""

import csv
import io
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

SAME_S = 0.5  # two reports of one source this close together are one stroke
POCKETS = ("top_left", "top_middle", "top_right", "bottom_left", "bottom_middle", "bottom_right")
FOULS = ("Scratch", "Wrong ball first", "No rail", "Ball off the table", "Double hit", "Touched ball", "Other foul")
RESULTS = ("miss", "safety", "push")  # push: a push-out after the break, then the opponent chooses who plays
FIELDS = {"player", "pots", "foul", "result", "note", "checked", "deleted", "rack_end"}
BALLS = list(range(1, 10))
TABLES = """
create table if not exists match (id text primary key, started text, setup text);
create table if not exists shot (id integer primary key autoincrement, match text, pos real, source text, camera text, now text);
create table if not exists change (id integer primary key autoincrement, match text, shot integer, at text, kind text, before text, after text, undone integer default 0);
create index if not exists by_match on shot (match, pos);
create table if not exists moment (id integer primary key autoincrement, match text, at text, kind text, data text, actor text);
create table if not exists sample (uid text primary key, match text, shot integer, change text, player integer, origin text, at text, look text, facts text);
create table if not exists sample_state (id integer primary key autoincrement, sample text, at text, actor text, state text, note text);
create index if not exists by_sample on sample_state (sample, id);
"""
VERSION = 2
NEW = ("uid", "actor", "reason", "context", "batch")  # columns that version 2 adds to every change
ACTOR, REASON = ContextVar("actor", default="operator"), ContextVar("reason", default="")  # who is changing something now, and why
# A sample waits for a review, and only an approved one may be used for training. The last state counts.
STATES = ("waiting", "approved", "rejected", "withdrawn", "in dataset", "trained", "in use", "check again")


class Review(ValueError):
    """The change would move later shots to another rack. Nothing was written: the operator has to agree first."""

    def __init__(self, effects):
        moved = len(effects["moved"])
        super().__init__(f"This moves {moved} later shot(s) to another rack" if moved else "Look at the result first")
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
        raise ValueError("Choose miss, safety or push out")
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
        self.batch_id = None
        try:
            self.migrate(path)
        except BaseException:
            self.db.close()
            raise

    def migrate(self, path):
        """Older logs get the new tables. A copy of the old file is kept next to it, so going back is possible."""
        have, old = self.db.execute("pragma user_version").fetchone()[0], self.db.execute("select 1 from sqlite_master where name='match'").fetchone()
        if have > VERSION:
            raise ValueError("This shot log was written by a newer version of the logger")
        copy = path.with_name(f"{path.stem}.version-{have or 1}{path.suffix}")
        if old and have < VERSION and not copy.exists():
            with sqlite3.connect(copy) as to:
                self.db.backup(to)
            to.close()
        self.db.executescript(TABLES)
        with self.db:
            columns = {r[1] for r in self.db.execute("pragma table_info(change)")}
            for name in NEW:
                if name not in columns:
                    self.db.execute(f"alter table change add column {name} text")
            self.db.execute(f"pragma user_version={VERSION}")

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
        opening = setup.get("opening")
        if opening not in (None, "lag") or opening and (first is not None or on_table):
            raise ValueError("A lag decides who breaks first, so leave the first breaker and the balls on the table open")
        key = uuid.uuid4().hex
        setup = dict(players=clean, race=race, order=order, breaks=breaks, first=first, transitions=transitions,
                     on_table=on_table and sorted(on_table), opening=opening)
        with self.lock, self.db:
            self.db.execute("insert into match values (?,?,?)", (key, datetime.now().isoformat(timespec="seconds"), json.dumps(setup)))
        return key

    def add_camera(self, match, facts, call):
        """facts: the finished shot from arena_capture. call: who the camera saw, or why not."""
        event = facts.get("capture_id")
        if known := self.known(match, event, facts):
            return known  # the same message again, or the same stroke seen by another camera
        entries = facts.get("pocket_entries") or {}
        now = dict(
            player=call["player"], team=call.get("team"), score=call.get("score", 0), why=call.get("why", ""),
            pots=[dict(ball=b, pocket=(entries.get(f"{b}_ball") or [None])[0]) for b in facts.get("pots", [])],
            foul="Scratch" if facts.get("scratch") else None, result=None, note="", checked=False, deleted=False, again=[],
        )
        keep = ("time", "duration", "seconds", "aim", "first", "edge", "lost", "unsure_yellow", "rails", "clip", "clip_times",
                "confidence", "paths", "rest", "who", "session", "recording", "marks", "predicted_first")
        return self.insert(match, "camera", now, {k: facts[k] for k in keep if facts.get(k) is not None} | ({"event": event} if event else {}),
                           self.before(match, facts.get("time"), facts.get("session")))

    def add_again(self, match, facts, call):
        """A camera shot that the operator let in afterwards. It is a change, so it can be undone."""
        shot = self.known(match, facts.get("capture_id"), facts)
        if shot:  # it was in, and was taken back
            self.edit(shot, dict(deleted=False))
        else:
            shot = self.add_camera(match, facts, call)
            now = json.loads(self.db.execute("select now from shot where id=?", (shot,)).fetchone()[0])
            self.log(match, shot, "add", now | dict(deleted=True), now, self.seen(match, shot))
        return shot

    def known(self, match, event, facts={}):
        with self.lock:
            row = event and self.db.execute("select id from shot where match=? and json_extract(camera, '$.facts.event')=?", (match, event)).fetchone()
            if not row and facts.get("session") and facts.get("time") is not None:
                row = self.db.execute("select id from shot where match=? and json_extract(camera, '$.facts.session')=? and "
                                      "abs(json_extract(camera, '$.facts.time')-?)<?", (match, facts["session"], facts["time"], SAME_S)).fetchone()
        return row[0] if row else None

    def before(self, match, time, session=None):
        """The shot that a shot of this time belongs behind: None for the end of the log, 0 for its beginning. Times of another source say nothing."""
        with self.lock:
            rows = self.db.execute("select id, json_extract(camera, '$.facts.time'), json_extract(camera, '$.facts.session') from shot where match=? order by pos", (match,)).fetchall()
        late = next((k for k, (_, t, s) in enumerate(rows) if session and s == session and t is not None and time is not None and t > time), None)
        return None if late is None else rows[late - 1][0] if late else 0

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
        with self.lock, self.whole():
            before = None if sure or self.batch_id else self.view(match)
            yield
            if before and (effects := compare(before, self.view(match)))["moved"]:
                raise Review(effects)

    @contextmanager
    def whole(self):
        """One transaction. Inside a batch, the batch decides when everything is written."""
        if self.batch_id:
            yield
        else:
            with self.db:
                yield

    def insert(self, match, source, now, facts, after=None, sure=True):
        with self.writing(match, sure):
            self.setup(match)
            spots = [(i, p) for i, p in self.db.execute("select id, pos from shot where match=? order by pos", (match,))]
            pos = spots[-1][1] + 1 if spots else 1.0
            if after == 0 and spots:
                pos = spots[0][1] - 1
            elif after:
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

    def log(self, match, shot, kind, before, after, seen=None):
        """seen: the shot as it stood before the change, with everything the camera had said about it."""
        uid = uuid.uuid4().hex
        self.db.execute("insert into change (match,shot,at,kind,before,after,uid,actor,reason,context,batch) values (?,?,?,?,?,?,?,?,?,?,?)",
                        (match, shot, stamp(), kind, json.dumps(before), json.dumps(after), uid, "camera" if kind == "camera" else ACTOR.get(),
                         REASON.get(), json.dumps(seen or {}), self.batch_id))
        return uid

    def seen(self, match, shot):
        """What was known about a shot at this moment, for the correction log."""
        s = next((s for s in self.view(match)["shots"] if s["id"] == shot), None)
        if not s:
            return {}
        facts = self.facts(shot)
        return {k: s[k] for k in ("rack", "rack_shot", "n", "time", "seen", "expected", "predicted", "status", "score", "result", "who")} | dict(
            event=facts.get("event"), session=facts.get("session"), marks=facts.get("marks") or {}, replay=bool(facts.get("clip")))

    def match_of(self, shot):
        with self.lock:
            row = self.db.execute("select match from shot where id=?", (shot,)).fetchone()
        if not row:
            raise ValueError("Unknown shot")
        return row[0]

    def edit(self, shot, change, sure=True, kind="edit"):
        with self.writing(self.match_of(shot), sure):
            row = self.db.execute("select match, now from shot where id=?", (shot,)).fetchone()
            change = check(change, len(self.setup(row[0])["players"]))
            before, seen = json.loads(row[1]), self.seen(row[0], shot)
            after = before | change
            if "checked" not in change and set(change) & {"player", "pots", "foul", "result"}:
                after["checked"] = after["player"] is not None
            if change.get("player") is not None:
                after["team"] = None
            if after != before:  # pressing twice changes nothing
                self.write(row[0], shot, kind, before, after, seen)
        return row[0]

    def batch(self, match, work, sure=False):
        """Several changes as one: work() makes them. Without "sure" they are only tried, to show what they would do."""
        with self.lock:
            before, self.batch_id = self.view(match), uuid.uuid4().hex
            try:
                with self.db:
                    work()
                    if not sure:
                        raise Review(compare(before, self.view(match)))
            finally:
                self.batch_id = None

    # ------------------------------------------------------------ racks

    def rack_shot(self, match, shot):
        shots = self.view(match)["shots"]
        found = shots[-1] if shot is None and shots else next((s for s in shots if s["id"] == shot), None)
        if not found:
            raise ValueError("Unknown shot")
        return found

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

    def write(self, match, shot, kind, before, after, seen=None):
        self.db.execute("update shot set now=? where id=?", (json.dumps(after), shot))
        self.log(match, shot, kind, before, after, seen)

    def undo(self, match, sure=True):
        """Take back the last change, or the whole batch it belongs to. Samples made from it are withdrawn. Returns those."""
        with self.writing(match, sure):
            last = self.db.execute("select id, batch from change where match=? and kind in ('edit','add','rack') and undone=0 "
                                   "order by id desc limit 1", (match,)).fetchone()
            if not last:
                raise ValueError("There is nothing to undo")
            rows = self.db.execute("select id, shot, before, uid from change where match=? and undone=0 and (id=? or batch=?) order by id desc",
                                   (match, *last)).fetchall()
            gone = []
            for number, shot, before, uid in rows:
                now, seen = json.loads(self.db.execute("select now from shot where id=?", (shot,)).fetchone()[0]), self.seen(match, shot)
                self.db.execute("update change set undone=1 where id=?", (number,))
                self.write(match, shot, "undo", now, json.loads(before), seen)
                for (sample,) in self.db.execute("select uid from sample where shot=? and (change=? or change is null)", (shot, uid)).fetchall():
                    gone += self.set_state(sample, "withdrawn", "The correction was taken back")
            return gone

    # ------------------------------------------------------------ moments that are not shots: the lag, and what was left out

    def moment(self, match, kind, data):
        self.setup(match)
        with self.lock, self.whole():
            return self.db.execute("insert into moment (match,at,kind,data,actor) values (?,?,?,?,?)",
                                   (match, stamp(), kind, json.dumps(data), ACTOR.get())).lastrowid

    def moments(self, match, kind=None):
        with self.lock:
            rows = self.db.execute("select id, at, kind, data, actor from moment where match=? order by id", (match,)).fetchall()
        return [dict(id=i, at=at, kind=k, data=json.loads(d), actor=a) for i, at, k, d, a in rows if kind in (None, k)]

    def leave_out(self, match, reason, facts, call):
        """Something moved that was probably not an official shot. It is kept, and the operator can still log it."""
        event = facts.get("capture_id")
        if event and any(m["data"]["facts"].get("capture_id") == event for m in self.moments(match, "left_out")):
            return
        return self.moment(match, "left_out", dict(reason=reason, facts=facts, call=call))

    def left_out(self, match):
        with self.lock:
            here = {i for i, in self.db.execute("select id from shot where match=? and json_extract(now, '$.deleted')=0", (match,))}
        # A stroke that was logged and then taken back waits again.
        done = {m["data"]["ref"] for m in self.moments(match, "left_done") if not m["data"]["logged"] or m["data"].get("shot") in here}
        return [m for m in self.moments(match, "left_out") if m["id"] not in done]

    def settle(self, match, ref, log, sure=True):
        """The operator says about something left out: it was a shot (log=True), or it was not."""
        m = next((m for m in self.left_out(match) if m["id"] == ref), None)
        if not m:
            raise ValueError("That was already answered")
        facts, call, shot = m["data"]["facts"], m["data"]["call"], None
        if log and self.known(match, facts.get("capture_id"), facts):
            shots = {s["id"] for s in self.view(match)["shots"]}
            if self.known(match, facts.get("capture_id"), facts) in shots:
                raise ValueError("This stroke is in the log already")
        with self.writing(match, sure):
            nested, self.batch_id = self.batch_id, self.batch_id or uuid.uuid4().hex
            try:
                if log:
                    shot = self.add_again(match, facts | dict(who=call.get("who")), call)
                self.moment(match, "left_done", dict(ref=ref, logged=log, shot=shot))
            finally:
                self.batch_id = nested

    # ------------------------------------------------------------ samples: what may be learned from a checked shot

    def add_sample(self, match, shot, player, origin, look, facts, change=None):
        """A shirt picture as numbers, with where it comes from. The same one is stored once. Returns (uid, is it new)."""
        row = json.dumps([round(float(v), 4) for v in look])
        with self.lock, self.whole():
            old = self.db.execute("select uid from sample where shot=? and player=? and look=?", (shot, player, row)).fetchone()
            if old:
                again = self.state_of(old[0]) == "withdrawn"
                if again:
                    self.set_state(old[0], "waiting", "Confirmed again")
                return old[0], again
            uid = uuid.uuid4().hex
            self.db.execute("insert into sample values (?,?,?,?,?,?,?,?,?)", (uid, match, shot, change, player, origin, stamp(), row, json.dumps(facts)))
            self.set_state(uid, "waiting", "")
        return uid, True

    def state_of(self, uid):
        row = self.db.execute("select state from sample_state where sample=? order by id desc limit 1", (uid,)).fetchone()
        if not row:
            raise ValueError("Unknown sample")
        return row[0]

    def set_state(self, uid, state, note=""):
        """One more line in the history of a sample. Nothing is overwritten, and the same state is not written twice."""
        if state not in STATES:
            raise ValueError("Unknown state")
        with self.lock, self.whole():
            row = self.db.execute("select state from sample_state where sample=? order by id desc limit 1", (uid,)).fetchone()
            if not row and not self.db.execute("select 1 from sample where uid=?", (uid,)).fetchone():
                raise ValueError("Unknown sample")
            if row and row[0] == state and state not in ("in dataset", "trained", "in use"):
                return []
            self.db.execute("insert into sample_state (sample,at,actor,state,note) values (?,?,?,?,?)", (uid, stamp(), ACTOR.get(), state, note))
        return [uid]

    def samples(self, match=None):
        with self.lock:
            rows = self.db.execute("select uid, match, shot, change, player, origin, at, look, facts from sample where ? is null or match=? "
                                   "order by rowid", (match, match)).fetchall()
            states = {}
            for uid, at, actor, state, note in self.db.execute("select sample, at, actor, state, note from sample_state order by id"):
                states.setdefault(uid, []).append(dict(at=at, actor=actor, state=state, note=note))
        return [dict(uid=u, match=m, shot=s, change=c, player=p, origin=o, at=at, look=json.loads(k), facts=json.loads(f),
                     state=states[u][-1]["state"], history=states[u]) for u, m, s, c, p, o, at, k, f in rows]

    def last_change(self, shot):
        with self.lock:
            row = self.db.execute("select uid from change where shot=? order by id desc limit 1", (shot,)).fetchone()
        return row and row[0]

    def corrections(self, match=None, **wish):
        """The correction log, newest first. wish: text, rack, player, reason, camera, training."""
        with self.lock:
            rows = self.db.execute("select id, match, shot, at, kind, before, after, undone, uid, actor, reason, context, batch from change "
                                   "where (? is null or match=?) and kind<>'camera' order by id desc", (match, match)).fetchall()
            setups = {m["id"]: m for m in self.matches()}
        by_shot = {}
        for s in self.samples(match):
            by_shot.setdefault(s["shot"], []).append(s)
        out = []
        for i, key, shot, at, kind, before, after, undone, uid, actor, reason, context, batch in rows:
            before, after, seen, names = json.loads(before), json.loads(after), json.loads(context or "{}"), setups[key]["players"]
            name = lambda k: None if k is None or not 0 <= k < len(names) else names[k]
            mine = [s for s in by_shot.get(shot, []) if s["change"] in (None, uid) and s["player"] == after["player"]]
            who = seen.get("who") or {}
            predicted = seen.get("predicted") or {}
            row = dict(id=uid or f"old-{i}", match=key, players=names, shot=shot, at=at, by=actor or "operator", kind=reason_of(kind, before, after), note=reason or "",
                       undone=bool(undone), batch=batch, rack=seen.get("rack"), rack_shot=seen.get("rack_shot"), n=seen.get("n"), time=seen.get("time"),
                       event=seen.get("event"), session=seen.get("session"), camera=who.get("layout"), seen=name(seen.get("seen")), expected=name(seen.get("expected")),
                       predicted=name(predicted.get("player")), predicted_from=predicted.get("source"), score=seen.get("score"), was=seen.get("status"),
                       evidence={k: who.get(k) for k in ("code", "why", "shares", "looks", "line", "track", "box", "visible", "method", "guess") if who.get(k) is not None},
                       marks=seen.get("marks") or {}, replay=seen.get("replay", False), player=name(after["player"]),
                       changed={k: [before.get(k), after.get(k)] for k in after if before.get(k) != after.get(k) and k not in ("why", "team")},
                       samples=[{k: s[k] for k in ("uid", "state", "origin", "history")} for s in mine])
            text = " ".join(str(row[k]) for k in ("players", "note", "kind", "player", "seen", "predicted", "by", "id", "camera", "at")).lower()
            if (wish.get("text") or "").lower() in text and all(wish.get(k) in (None, "", row[k]) for k in ("rack", "camera")) \
                    and wish.get("reason") in (None, "", row["kind"]) and wish.get("player") in (None, "", row["player"], row["seen"]) \
                    and (wish.get("training") in (None, "") or wish["training"] in [s["state"] for s in mine] or wish["training"] == "none" and not mine):
                out.append(row)
        return out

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

    def opening(self, match, setup):
        """How the first breaker is decided. The lag itself is only looked at; the operator says who won and who breaks."""
        out = dict(mode=setup.get("opening"), decided=not setup.get("opening"), winner=None, breaker=setup["first"], lag=None)
        for m in self.moments(match):
            if m["kind"] == "lag":
                out["lag"] = m["data"] | dict(id=m["id"])
            elif m["kind"] == "opening":
                out.update(m["data"], decided=not m["data"].get("again"))
                if m["data"].get("again"):
                    out.update(lag=None, winner=None, breaker=None)
        return out

    def open_match(self, match, winner=None, breaker=None, again=False):
        """The operator's word on the lag. again: they lag once more."""
        setup = self.setup(match)
        if winner is not None and not whole(winner, 0, 1) or breaker is not None and not whole(breaker, 0, len(setup["players"]) - 1):
            raise ValueError("Choose a player of this match")
        if self.view(match)["shots"]:
            raise ValueError("The match has begun. Correct the first shot instead.")
        self.moment(match, "opening", dict(again=True) if again else dict(winner=winner, breaker=breaker))

    def matches(self):
        with self.lock:
            rows = self.db.execute("select m.id, m.started, m.setup, count(s.id) from match m left join shot s on s.match=m.id "
                                   "group by m.id order by m.started desc, m.rowid desc").fetchall()
        return [dict(id=i, started=at, players=[p["name"] for p in json.loads(s)["players"]], shots=n) for i, at, s, n in rows]

    def changes(self, match):
        with self.lock:
            rows = self.db.execute("select id,shot,at,kind,before,after,undone,uid,actor,reason,batch from change where match=? order by id", (match,)).fetchall()
        return [dict(id=i, shot=s, at=at, kind=k, undone=bool(u), before=json.loads(b), after=json.loads(a), uid=uid, by=by, reason=r, batch=g)
                for i, s, at, k, b, a, u, uid, by, r, g in rows]

    def facts(self, shot):
        with self.lock:
            row = self.db.execute("select camera from shot where id=?", (shot,)).fetchone()
        if not row:
            raise ValueError("Unknown shot")
        return json.loads(row[0])["facts"]

    def revision(self, match):
        with self.lock:
            return self.db.execute("select (select count(*) from shot where match=?) || '.' || (select count(*) from change where match=?) || '.' || "
                                   "(select count(*) from moment where match=?)", (match,) * 3).fetchone()[0]

    def view(self, match):
        """The whole match, worked out from its shots. Read it, do not change it: the same answer is given until something is written."""
        with self.lock:
            now = match, self.revision(match)
            if self.last[0] == now and not self.db.in_transaction:
                return self.last[1]
            setup = self.setup(match)
            started = self.db.execute("select started from match where id=?", (match,)).fetchone()[0]
            rows = self.db.execute("select id, source, camera, now from shot where match=? order by pos", (match,)).fetchall()
            opening = self.opening(match, setup)
            setup["first"] = opening["breaker"]
            left = [dict(id=m["id"], reason=m["data"]["reason"], time=m["data"]["facts"].get("time"), pots=m["data"]["facts"].get("pots") or [],
                         player=m["data"]["call"].get("player")) for m in self.left_out(match)]
            view = dict(id=match, started=started, revision=now[1], **(setup | dict(opening=opening)), left_out=left,
                        **replay(setup, [(i, s, json.loads(c), json.loads(n)) for i, s, c, n in rows]))
            if not self.db.in_transaction:  # a change that is refused later must not be remembered
                self.last = now, view
            return view

    def table(self, view):
        """The shots as rows, the same for every kind of file. New columns come last."""
        yield ["Shot", "Rack", "Time", "Player", "Suggested player", "Result", "Balls", "Pockets", "Foul", "First ball hit",
               "Shot seconds", "Seconds before", "Camera score", "Added by", "To check", "Note",
               "Rack shot", "Shot ID", "Break", "Confirmed", "Rack winner", "Why unknown", "Player status", "Seen by camera", "Expected by rules",
               "Predicted", "Predicted from"]
        winners = {r["last"]: "open" if r["winner"] is None else " and ".join(p["name"] for p in view["players"][r["winner"]::2])
                   for r in view["racks"] if r["state"] in ("candidate", "closed")}
        for s in view["shots"]:
            name = lambda k: "" if s[k] is None else view["players"][s[k]]["name"]
            yield [safe(v) for v in (
                s["n"], s["rack"], clock(s["time"]), name("player"), name("suggested"), s["result"], " ".join(str(p["ball"]) for p in s["pots"]),
                " ".join(p["pocket"] or "?" for p in s["pots"]), s["foul"] or "", s["first"] or "", s["duration"] or "", s["thinking"] or "",
                s["score"], s["by"], "; ".join(s["check"]), s["note"], s["rack_shot"], s["id"], "yes" if s["break"] else "",
                "yes" if s["confirmed"] is not None else "", winners.get(s["id"], ""), (s["who"].get("why") or "") if s["player"] is None else "",
                s["status"], name("seen"), name("expected"), view["players"][s["predicted"]["player"]]["name"] if s["predicted"] else "",
                s["predicted"]["source"] if s["predicted"] else "")]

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


def stamp():
    return datetime.now().isoformat(timespec="seconds")


def reason_of(kind, before, after):
    """What a change was about, in one word for the filter."""
    if kind in ("undo", "add"):
        return {"undo": "taken back", "add": "added"}[kind]
    if before["deleted"] != after["deleted"]:
        return "removed" if after["deleted"] else "added"
    if kind == "rack" or before.get("rack_end") != after.get("rack_end"):
        return "rack"
    for key, word in (("player", "player"), ("pots", "balls"), ("foul", "foul"), ("result", "result"), ("note", "note")):
        if before.get(key) != after.get(key):
            return word
    return "confirmed"


def compare(before, after):
    """What a change does to the shots after it."""
    was = {s["id"]: (s["n"], s["rack"]) for s in before["shots"]}
    return dict(moved=[was[s["id"]][0] for s in after["shots"] if s["id"] in was and was[s["id"]][1] != s["rack"]],
                racks_before=before["rack"], racks_after=after["rack"], score_before=before["score"], score_after=after["score"])


def clock(t):
    return "" if t is None else f"{int(t) // 3600}:{int(t) // 60 % 60:02}:{int(t) % 60:02}"


def questions(now, facts, left, expected, names, clash=None):
    """Everything about this shot that a person should look at."""
    asks = []
    if now["player"] is None:
        asks.append("Who played? " + now["why"] if now["why"] else "Who played?")
        if clash:
            asks.append(clash)
    elif expected is not None and now["player"] != expected:
        asks.append(f"{names[expected]} was expected to play")
    down = [p["ball"] for p in now["pots"]]
    asks += [f"The {b} was already down" for b in down if b not in left]
    first = facts.get("first")
    if first and first != left[0] and not now["foul"]:
        asks.append(f"The {first} was hit first, but the {left[0]} was lowest")
    asks += [f"The {b} is at the edge of a pocket" for b in facts.get("edge", []) if b not in down]
    asks += [f"The {b} disappeared near a pocket" for b in facts.get("lost", []) if b not in down]
    if facts.get("unsure_yellow"):
        asks.append("The picture was too unclear to tell the 1 or the 9")
    asks += [f"The {b} is still on the table" for b in now["again"]]
    return asks


def predict(now, facts, turn, names):
    """Who probably played a shot without a clear picture: (prediction or None, a contradiction in words or None).

    It is shown as "predicted" until the operator agrees. It gives no statistics, no point and no sample.
    """
    if now["player"] is not None or now["checked"]:
        return None, None
    guess, rules = (facts.get("who") or {}).get("guess"), turn["player"] if turn["sure"] else None
    if now["team"] is not None:  # partners in one shirt: the picture gives the team, only the order can give the player
        if rules is None:
            return None, None
        if rules % 2 != now["team"]:
            return None, f"The shirt is of the other team, but {names[rules]} was expected"
        return dict(player=rules, source="combined", why=f"The shirt shows the team. {turn['why']}", support=None), None
    if guess and guess.get("player") is not None:
        if rules is None or rules == guess["player"]:
            both = rules is not None
            return dict(player=guess["player"], source="combined" if both else guess["source"],
                        why=guess["why"] + (f". {turn['why']}" if both else ""), support=guess.get("support")), None
        return None, f"The pictures suggest {names[guess['player']]}, but by turn order it is {names[rules]}"
    if rules is not None:
        return dict(player=rules, source="rules only", why=turn["why"], support=None), None
    return None, None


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
    placed = [count == 2] * 2  # is it known which partner of this team is next?
    if expected is not None:
        slot[expected % 2] = expected // 2
        placed[expected % 2] = True
    turn = dict(player=expected, sure=expected is not None, why="Chosen for the first break" if expected is not None else "")
    for shot, source, camera, now in rows:
        if now["deleted"]:
            continue
        facts, player, foul = camera["facts"], now["player"], now["foul"]
        predicted, clash = predict(now, facts, turn, names)
        asks = questions(now, facts, left, expected, names, clash)
        if now["checked"]:
            asks = []
        suggested = predicted["player"] if predicted else None
        if player is None and not predicted:
            suggested = expected
            if now["team"] is not None and (expected is None or expected % 2 != now["team"]):
                suggested = now["team"] + 2 * slot[now["team"]] if count == 4 else now["team"]
        potted = [p["ball"] for p in now["pots"] if p["ball"] in left]
        result = "foul" if foul else "pot" if potted else now["result"] or "miss"
        shots.append(dict(
            id=shot, n=len(shots) + 1, match_shot=len(shots) + 1, rack=rack, rack_shot=racks[-1]["shots"] + 1, time=facts.get("time"), player=player, name=None if player is None else names[player],
            team=player % 2 if player is not None else now["team"], suggested=suggested, score=now["score"], result=result, pots=now["pots"],
            foul=foul, first=facts.get("first"), duration=facts.get("duration"), thinking=facts.get("seconds"), check=asks, note=now["note"],
            source=source, by="camera" if source == "camera" and same(now, camera["first"]) else "operator",
            clip=len(facts.get("clip_times") or []) if facts.get("clip") else 0, clip_times=facts.get("clip_times") or [],
            original=camera["first"], has_path=bool(facts.get("paths")), expected=expected, seen=camera["first"]["player"] if source == "camera" else None,
            confirmed=player if now["checked"] else None, who={k: v for k, v in (facts.get("who") or {}).items() if k != "sample"},
            predicted=predicted, predicted_first=facts.get("predicted_first"), status=("confirmed" if now["checked"] else "seen") if player is not None else "predicted" if predicted else
            "team" if now["team"] is not None else "unknown",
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
            placed[player % 2] = True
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
        # Only a settled shot says for certain whose turn it is. A guess must not lead to the next guess.
        said = {"pot": "made a ball and goes on", "miss": "missed", "safety": "played safe", "foul": "fouled"}
        if result == "push":  # the opponent chooses who plays
            expected = None
        turn = dict(player=expected, sure=player is not None and not asks and expected is not None and placed[expected % 2],
                    why=f"{names[player]} {said[result]}" if player is not None and result in said else "")
        end = now.get("rack_end")
        if 9 in potted and not foul or end:
            shots[-1]["ends_rack"] = True
            clear = now["checked"] or source == "operator" or facts.get("first") is not None  # it was seen which ball was hit first
            guess = player % 2 if player is not None else None
            won = end["winner"] if end else None
            if not end and setup.get("transitions", "auto") == "auto" and not asks and clear:
                won = guess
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
            turn = dict(player=expected, sure=expected is not None and (won is not None or setup["breaks"] == "alternate") and placed[expected % 2],
                        why={"winner": "The winner breaks", "loser": "The loser breaks", "alternate": "The break alternates"}[setup["breaks"]])
            racks.append(begin())
    for s in stats:
        tries, times = s["pot_shots"] + s["misses"], s.pop("times")
        s["pot_share"] = round(100 * s["pot_shots"] / tries) if tries else None
        s["average_seconds"] = round(sum(times) / len(times), 1) if times else None
    ended = bool(shots) and shots[-1]["ends_rack"]
    stage = "match_complete" if winner is not None else "playing" if not ended else "end_candidate" if waiting[-1:] == [rack - 1] else "rack_closed"
    return dict(shots=shots, racks=racks, stage=stage, stats=stats, score=score, rack=rack, remaining=left, breaking=breaking, next=expected, next_sure=turn["sure"], next_why=turn["why"], winner=winner,
                waiting_racks=waiting, to_check=sum(bool(s["check"]) for s in shots),
                unknown_shots=sum(s["player"] is None for s in shots), predicted_shots=sum(s["status"] == "predicted" for s in shots))


def same(now, first):
    return all(now[k] == first[k] for k in ("player", "pots", "foul", "result", "checked"))
