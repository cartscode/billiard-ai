"""Corrections from the shot logger: shots that an operator put right, as pictures that a person still has to check.

The shot log keeps the state of every correction, but the files in the work folder decide: a shot log that is gone stops nothing.
"""

import math
import sqlite3
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from playertrain.store import now, read, write

BEFORE = 0.3  # seconds before the stroke: the player is still behind the cue ball
USED = ("in dataset", "trained", "in use")
GOOD = ("approved", *USED)


def links(store):
    return read(store.work / "corrections.json", [])


def keep(store, rows):
    write(store.work / "corrections.json", rows)


@contextmanager
def opened(path):
    """The shot log. Whatever is wrong with it becomes one plain sentence."""
    from shotlog.book import ACTOR, Book

    if not Path(path).is_file():  # Book would make a new, empty one
        raise ValueError(f"There is no shot log {path}")
    book, actor = None, ACTOR.set("playertrain")
    try:
        book = Book(Path(path))
        yield book
    except sqlite3.Error as exc:
        raise ValueError(f"The shot log {path} cannot be opened or changed ({exc})") from None
    finally:
        ACTOR.reset(actor)
        if book:
            book.close()


def every_log(rows, work):
    for log in sorted({r["log"] for r in rows}):
        try:
            with opened(log) as book:
                work(book, {s["uid"]: s for s in book.samples()})
        except ValueError as exc:
            print(f"Warning: {exc}. The work goes on with the training files.", file=sys.stderr)


def holders(store, row):
    """Every frozen version and trained candidate that contains this correction or its picture."""
    versions = [i["name"] for i in (read(p) for p in sorted((store.work / "versions").glob("*/version.json")))
                if row["uid"] in i.get("corrections", []) or any(Path(f).stem == row["picture"] for f in i["files"])]
    trained = [p.parent.name for p in sorted((store.work / "candidates").glob("*/candidate.json")) if read(p).get("version") in versions]
    return [f"version {v}" for v in versions] + [f"candidate {c}" for c in trained]


def compare(store, book, samples, rows):
    """Follow what happened in the shot log since the last time. Done once for each change, so a new review by a person stays."""
    for r in rows:
        s = samples.get(r["uid"])
        if not s or (s["state"] in GOOD) == (not r.get("withdrawn")):
            continue
        if s["state"] in GOOD:
            del r["withdrawn"]
            keep(store, rows)
            print(f"{r['picture']}: the correction is approved again")
            continue
        label = store.label(r["picture"])
        if label and label["verified"]:
            write(store.work / "labels" / f"{r['picture']}.json", label | dict(verified=False, verified_by=None, saved_at=now()))
        r["withdrawn"] = True
        keep(store, rows)
        print(f"{r['picture']}: the correction was taken back. Check this picture again. It is in: {', '.join(holders(store, r)) or 'no version'}")
        if s["state"] in ("withdrawn", "rejected") and any(h["state"] in USED for h in s["history"]):
            book.set_state(r["uid"], "check again", "Taken back after it was put in a dataset")


def refresh(store):
    rows = links(store)
    every_log(rows, lambda book, samples: compare(store, book, samples, rows))


def tell(store, uids, state, note):
    """Write in the shot log how far a correction came. One that was taken back keeps saying so."""
    def work(book, samples):
        for r in rows:
            s = samples.get(r["uid"])
            if s and s["state"] in GOOD and not any((h["state"], h["note"]) == (state, note) for h in s["history"]):
                book.set_state(r["uid"], state, note)

    rows = [r for r in links(store) if r["uid"] in uids and not r.get("withdrawn")]
    every_log(rows, work)


def taken_back(store, version, uids=()):
    """The corrections of a version that are no longer valid."""
    inside = {*uids, *read(store.work / "versions" / version / "version.json", {}).get("corrections", [])}
    return [r["uid"] for r in links(store) if r["uid"] in inside and r.get("withdrawn")]


def bring(store, folder, match, only=None):
    """Pictures and events of the approved corrections of one match. Nothing here is verified, and no box comes from the logger."""
    videos, log = {}, Path(folder).expanduser().resolve() / "shotlog.db"
    for v in store.videos(match):
        videos.setdefault(Path(v["path"]).name.casefold(), []).append(v)
    with opened(log) as book:
        players, samples, rows = {m["id"]: m["players"] for m in book.matches()}, {s["uid"]: s for s in book.samples()}, links(store)
        if only and only not in players:
            raise ValueError(f"The shot log has no match {only}")
        for r in rows:
            if r["uid"] in samples:
                r["log"] = str(log)  # it may have been moved
        if rows:
            keep(store, rows)
        compare(store, book, samples, rows)
    known, same, skipped, done = {r["uid"]: r for r in rows}, {}, Counter(), dict(new=0, kept=0)
    for s in samples.values():
        old, facts = known.get(s["uid"]), s["facts"]
        if s["state"] != "approved" or only and s["match"] != only:
            continue
        if old and any((store.work / "frames").glob(f"*/{old['picture']}.jpg")):
            done["kept"] += 1
            continue
        name, time = facts.get("recording"), facts.get("time")
        found = videos.get(Path(str(name)).name.casefold(), []) if name else []
        if len(found) != 1:
            skipped[f"{name} is the name of two recordings of this match" if found else f"{name} is not a recording of this match" if name
                    else "from a live camera, without a recording"] += 1
            continue
        v = found[0]
        if type(time) not in (int, float) or not math.isfinite(time) or not 0 <= time <= v["duration"]:
            skipped[f"no usable time in {name}"] += 1
            continue
        if v["sha256"] not in same:
            same[v["sha256"]] = store.unchanged(v)
        path = store.take(v, max(0, time - BEFORE)) if same[v["sha256"]] else None
        if not path:
            skipped[f"{name} cannot be read here" if same[v["sha256"]] else f"{name} is missing or changed since the import"] += 1
            continue
        if old:
            done["kept"] += 1
            continue
        time = round(time, 3)
        if not any(e["video"] == v["sha256"] and e["type"] == "cue-ball onset" and e["time"] == time for e in store.events()):
            store.mark(path.stem, time, "cue-ball onset", True, next(h["actor"] for h in reversed(s["history"]) if h["state"] == "approved") or "operator")
        rows.append(dict(uid=s["uid"], log=str(log), match=v["match"], picture=path.stem, time=time, player=players[s["match"]][s["player"]]))
        keep(store, rows)
        done["new"] += 1
    return done | dict(skipped=dict(skipped))
