"""Compare a shot log with a truth sheet that a person wrote: who really took each shot, and what did the log say?"""

import csv
import json
import math
from collections import Counter
from pathlib import Path

YES, NO = ("yes", "y", "true", "1"), ("no", "n", "false", "0")


def plain(name):
    return " ".join(str(name or "").split()).casefold()


def seconds(text):
    """12.5, 3:05 or 1:02:03."""
    parts = [float(p) for p in str(text).strip().split(":")]
    if len(parts) > 3 or not all(math.isfinite(p) and p >= 0 for p in parts):
        raise ValueError
    return sum(p * 60**i for i, p in enumerate(reversed(parts)))


def read_truth(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = csv.DictReader(text.splitlines(), delimiter=";" if ";" in text.partition("\n")[0] else ",")
    rows = []
    for line in lines:
        r = {plain(k): (v or "").strip() for k, v in line.items() if isinstance(v, str) or v is None}
        if not any(r.values()):
            continue
        where = f"Truth sheet line {lines.line_num}: "
        try:
            at = seconds(r.get("time", ""))
        except ValueError:
            raise ValueError(where + "write the time as seconds, 3:05 or 1:02:03") from None
        seen = plain(r.get("observable"))
        if seen not in YES + NO:
            raise ValueError(where + "observable must be yes or no")
        if seen in YES and not r.get("player"):
            raise ValueError(where + "an observable shot needs a player")
        rows.append(dict(time=at, player=r.get("player", ""), observable=seen in YES, rack=r.get("rack", "")))
    if not rows:
        raise ValueError("The truth sheet has no shots. It needs the columns time, player, observable, rack")
    if len({bool(r["rack"]) for r in rows}) == 2:
        raise ValueError("Fill in the rack for every shot of the truth sheet, or for none")
    return sorted(rows, key=lambda r: r["time"])


def read_log(path, corrected=False, offset=0.0):
    """Shots as the camera logged them. A correction by the operator is not the camera's work, so it does not count."""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and isinstance(data.get("match"), dict):
        data = data["match"]
    data = dict(shots=data) if isinstance(data, list) else data
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list):
        raise ValueError(f"{path} is not an export of the shot logger")
    names = [p["name"] if isinstance(p, dict) else str(p) for p in data.get("players") or []]

    def who(said):
        value = said["player"] if "player" in said else said.get("name")
        return names[value] if type(value) is int else value or None

    def guessed(s):
        """What was predicted before the operator said anything: "unknown" if an older export does not tell."""
        g = s.get("predicted_first", "unknown")
        if isinstance(g, dict):
            return dict(player=who(g), source=g.get("source") or "not given") if g.get("player") is not None else None
        return g

    shots, note = [], Counter()
    for s in data["shots"]:
        said = s if corrected else s | (s.get("original") or {})
        if s.get("source") == "operator" and not corrected:
            note["added_by_hand"] += 1
        elif corrected and s.get("deleted"):
            note["deleted"] += 1
        elif s.get("time") is None:
            note["without_time"] += 1
        else:
            note["corrected"] += who(said) != who(s)
            reason = (said.get("who") or s.get("who") or {}).get("code") or said.get("why") or "not given"
            shots.append(dict(time=s["time"] + offset, player=who(said), team=said.get("team"), rack=s.get("rack"), reason=reason, predicted=guessed(s)))
    changes, listed = data.get("changes") or [], {s.get("id") for s in data["shots"]}
    gone = {c["shot"] for c in changes if (c.get("after") or {}).get("deleted")} - {c["shot"] for c in changes if c["kind"] == "add"} - listed
    note["deleted"] += len(gone)  # the export does not say when these were
    return names, sorted(shots, key=lambda s: s["time"]), note


def pair(truth, log, tolerance):
    """{truth: log}: as many pairs as possible, each used once and in order, and then the smallest time differences."""
    best = [[(0, 0.0)] * (len(log) + 1) for _ in range(len(truth) + 1)]
    fits = lambda i, k: abs(truth[i] - log[k]) <= tolerance + 1e-9
    both = lambda i, k: (best[i][k][0] + 1, best[i][k][1] - abs(truth[i] - log[k]))
    for i in range(len(truth)):
        for k in range(len(log)):
            best[i + 1][k + 1] = max(best[i][k + 1], best[i + 1][k], both(i, k) if fits(i, k) else (0, 0.0))
    found, i, k = {}, len(truth), len(log)
    while i and k:
        if best[i][k] == best[i - 1][k]:
            i -= 1
        elif best[i][k] == best[i][k - 1]:
            k -= 1
        else:
            i, k = i - 1, k - 1
            found[i] = k
    return found


def racks(truth, log):
    """A new rack begins somewhere between two shots. It is right when both sides put it in the same gap."""
    gaps = lambda rows: [(a[0], b[0]) for a, b in zip(rows, rows[1:]) if str(a[1]) != str(b[1])]
    true, said, found = gaps(truth), gaps(log), 0
    left = true[:]
    for a, b in said:
        if hit := next((g for g in left if max(a, g[0]) < min(b, g[1])), None):
            left.remove(hit)
            found += 1
    return dict(true=len(true), found=found, missed=len(true) - found, false=len(said) - found)


def score(log_path, truth_path, tolerance=2.0, offset=0.0, corrected=False):
    if not 0 < tolerance <= 30:
        raise ValueError("Choose a tolerance between 0 and 30 seconds")
    truth, (names, log, note) = read_truth(truth_path), read_log(log_path, corrected, offset)
    known = {plain(n): i for i, n in enumerate(names)}
    if known and (strange := sorted({t["player"] for t in truth if t["player"] and plain(t["player"]) not in known})):
        raise ValueError(f"The truth sheet names {', '.join(strange)}, but this match has {', '.join(names)}")
    found = pair([t["time"] for t in truth], [s["time"] for s in log], tolerance)
    groups = {seen: Counter() for seen in (True, False)}
    reasons, rows = {True: Counter(), False: Counter()}, []
    for i, t in enumerate(truth):
        n, s = groups[t["observable"]], log[found[i]] if i in found else None
        n.update(["shots", "logged" if s else "missed"])
        if not s:
            result = "missed"
        elif s["player"]:
            n["named"] += 1
            result = "not_judged" if not t["player"] else "correct" if plain(s["player"]) == plain(t["player"]) else "wrong"
            n[result] += 1
        elif s["team"] is not None:
            result = "team_only"
            n[result] += 1
            if t["player"] and known and type(s["team"]) is int:  # partners are players 1 and 3, or 2 and 4
                n["team_right" if known[plain(t["player"])] % 2 == s["team"] else "team_wrong"] += 1
        else:
            result = "abstained"
            n[result] += 1
            reasons[t["observable"]][s["reason"]] += 1
        rows.append(dict(t, result=result, log_time=s and round(s["time"], 2), log_player=s and s["player"], reason=s["reason"] if result == "abstained" else ""))
    place, extra = {k: truth[i]["time"] for i, k in found.items()}, []  # where a logged shot belongs in the truth sheet
    for k in set(range(len(log))) - set(place):
        near = min(truth, key=lambda t: abs(t["time"] - log[k]["time"]))
        if abs(near["time"] - log[k]["time"]) <= tolerance:
            groups[near["observable"]]["duplicates"] += 1
            place[k] = near["time"]
        else:
            extra.append(round(log[k]["time"], 2))
    after = read_log(log_path, True, offset)[1]
    helped = pair([t["time"] for t in truth], [s["time"] for s in after], tolerance)
    known_shots = [i for i, t in enumerate(truth) if t["player"]]
    assisted = dict(right=sum(i in helped and plain(after[helped[i]]["player"]) == plain(truth[i]["player"]) for i in known_shots), total=len(known_shots))
    kinds = ("shots", "logged", "missed", "named", "correct", "wrong", "not_judged", "team_only", "team_right", "team_wrong", "abstained", "duplicates")
    seen, hidden = ({k: groups[g][k] for k in kinds} | dict(reasons=dict(reasons[g].most_common())) for g in (True, False))
    line = sorted((place.get(k, s["time"]), s["rack"]) for k, s in enumerate(log) if s["rack"] is not None)
    return dict(tolerance=tolerance, offset=offset, judged="log as corrected" if corrected else "camera only", observable=seen, unobservable=hidden,
                extra=sorted(extra), racks=racks([(t["time"], t["rack"]) for t in truth], line) if truth[0]["rack"] else None,
                **{k: note[k] for k in ("corrected", "added_by_hand", "without_time", "deleted")},
                predictions=judge(truth, log, found), assisted=assisted,
                close=sum(b["time"] - a["time"] < 2 * tolerance for a, b in zip(truth, truth[1:])), shots=rows)


def judge(truth, log, found):
    """Predictions are guesses for shots the camera did not name. They are counted by source, and never as an answer of the camera."""
    sources = {}
    for i, k in sorted(found.items()):
        if isinstance(g := log[k]["predicted"], dict):
            n = sources.setdefault(g["source"], dict(right=0, total=0, not_judged=0))
            n["total" if truth[i]["player"] else "not_judged"] += 1
            n["right"] += bool(truth[i]["player"]) and plain(g["player"]) == plain(truth[i]["player"])
    return dict(sources=sources, unknown=sum(s["predicted"] == "unknown" for s in log))


def report(r):
    share = lambda a, b: f"{a}/{b}" + (f" ({100 * a / b:.1f} %)" if b else "")
    both = (r["observable"], r["unobservable"])
    row = lambda name, get: f"| {name} | " + " | ".join(get(g) for g in both) + " |"
    lines = [f"Judged: {r['judged']}. Times may differ by {r['tolerance']} s" + (f", {r['offset']} s added to the log." if r["offset"] else "."), "",
             "| | Shooter can be seen | Shooter cannot be seen |", "|---|---|---|",
             row("Real shots", lambda g: str(g["shots"])),
             row("Named a player (coverage)", lambda g: share(g["named"], g["shots"])),
             row("Right, of those named", lambda g: share(g["correct"], g["named"] - g["not_judged"])),
             row("Wrong player", lambda g: str(g["wrong"])),
             row("Named, true player not known", lambda g: str(g["not_judged"])),
             row("Team only", lambda g: str(g["team_only"]) + (f" (right {g['team_right']}, wrong {g['team_wrong']})" if g["team_right"] + g["team_wrong"] else "")),
             row("Left unknown", lambda g: str(g["abstained"]) + "".join(f"<br>{n} x {k}" for k, n in g["reasons"].items())),
             row("Not logged at all", lambda g: str(g["missed"])),
             row("Logged twice", lambda g: str(g["duplicates"])), "",
             f"Logged, but no real shot near: {len(r['extra'])}" + (f" (at {', '.join(map(str, r['extra'][:20]))} s)" if r["extra"] else "")]
    p, a = r["predictions"], r["assisted"]
    told = ", ".join(f"{k} {share(n['right'], n['total'])}"
                     + (f" and {n['not_judged']} not judged" if n["not_judged"] else "") for k, n in p["sources"].items())
    lines += ["", "Predictions, right by source (guesses, not counted in the table): " + (told or "none") if told or not p["unknown"]
              else "Predictions: not in this log",
              f"After the operator, assisted by a person and not the work of the camera: {share(a['right'], a['total'])} real shots with the right player", ""]
    b = r["racks"]
    lines.append(f"New racks: {b['true']} real, {b['found']} found, {b['missed']} missed, {b['false']} false (as the log stands now, after corrections)" if b else "New racks: not in the truth sheet")
    lines += [f"{n} {words}" for n, words in (
        (r["corrected"], "logged shots were corrected by the operator; the camera's first answer was judged"),
        (r["added_by_hand"], "shots were added by hand and do not count for the camera"),
        (r["deleted"], "logged shots were deleted by the operator: probably false or double shots, not counted here"),
        (r["without_time"], "logged shots have no time and were left out"),
        (r["close"], f"pairs of real shots are less than {2 * r['tolerance']} s apart; matching can be wrong there, a smaller --tolerance helps")) if n]
    total = both[0]["shots"] + both[1]["shots"]
    if 2 * (both[0]["logged"] + both[1]["logged"]) < total:
        lines.append("Less than half of the real shots were matched. Check that both files are of the same match and use the same clock (--offset).")
    return "\n".join(lines)
