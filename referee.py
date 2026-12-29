"""Sharks 9-ball. Replay the match ledger after each observation or edit."""

RACE = 13  # racks to win, unless the match says otherwise

FOULS = [
    "Scratch",
    "Wrong first ball",
    "No rail",
    "Illegal break",
    "No contact",
    "Other foul",
]


def score(match):
    race = match.get("race_to", RACE)
    players = match["players"]
    stats = [
        dict(
            shots=0,
            balls=0,
            pots=0,
            pot_pct=0,
            misses=0,
            fouls=0,
            safeties=0,
            breaks=0,
            successful_breaks=0,
            golden_breaks=0,
            break_runs=0,
            combos=0,
            best_run=0,
            racks=0,
            avg_seconds=None,
            avg_aim=None,
        )
        for p in players
    ]
    times = [[] for p in players]
    aims = [[] for p in players]
    wins = [0, 0]
    streak = [0, 0]
    runs = [0] * len(players)
    next_up = [0, 1]
    turn = 0
    rack = 1
    left = set(range(1, 10))
    rows = []
    racks = []
    hand = push = choice = False
    breaking = match.get("break_start", True)
    clean = breaking
    broke = None  # the team that broke this rack
    winner = None
    for event_index, e in enumerate(match["events"]):
        if winner is not None:
            break
        if "turn" in e:
            turn = e["turn"] % 2
            next_up[turn] = e["turn"]
            choice = False
            continue
        if e.get("pass"):
            if choice:
                turn = 1 - turn
                choice = False
            continue
        p = e.get("player", next_up[turn])
        entries = e.get("pocket_entries", {})
        details = ", ".join(
            f"{name.replace('_ball', '')} – {location.replace('_', ' ')} ({ts:.2f}s)"
            for name, (location, ts) in entries.items()
        )
        if e.get("pending"):
            rows.append(
                dict(
                    number=len(rows) + 1,
                    event_index=event_index,
                    score_before=f"{wins[0]} - {wins[1]}",
                    recorded_at=e.get("recorded_at"),
                    slot=p,
                    team="AB"[p % 2],
                    rack=rack,
                    player=players[p]["name"],
                    id=players[p]["id"],
                    time=e["time"],
                    shot="Break" if breaking else "Auto",
                    lowest=min(left),
                    foul="",
                    balls=", ".join(
                        str(n) for n in sorted(left) if f"{n}_ball" in entries
                    ),
                    pocket_details=details,
                    respot=False,
                    result="Unconfirmed",
                    review="Awaiting outcome",
                    source="Camera",
                    aim=e.get("aim"),
                    capture_id=e["capture_id"],
                )
            )
            continue
        team = p % 2
        if breaking:
            broke = team
        if team != turn or team != broke:
            clean = False
        st = stats[p]
        pots = sorted(set(e.get("pots", [])) & left)
        low = min(left)
        first = e.get("first")
        rail = e.get("rails")
        kind = e.get("kind", "Auto")
        out = kind == "Push-out" and push
        if kind == "Push-out" and not push:
            raise ValueError("Push-out only after a legal break")
        foul = kind if kind in FOULS else ""
        uncertain = []
        if e.get("scratch"):
            foul = "Scratch"
        if not foul and not out and kind != "Legal":
            if first == -1:
                foul = "No contact"
            elif first and first != low:
                foul = "Wrong first ball"
            elif not first:
                uncertain.append("contact")
            if not pots and not foul:
                if rail is None:
                    uncertain.append("rails")
                elif breaking and rail < 4:
                    foul = "Illegal break"
                elif not breaking and not rail:
                    foul = "No rail"
        if e.get("estimated") and kind == "Auto" and not foul:
            uncertain.append("estimated contact")
        if (
            e.get("estimated")
            and foul in ("Wrong first ball", "No rail", "Illegal break")
            and kind == "Auto"
        ):
            uncertain.append("estimated contact")
        if (
            e.get("source") not in ("Manual", "Manual review")
            and e.get("source")
            and rail is not None
            and not pots
        ):
            uncertain.append("estimated rails")
        if e.get("mismatch"):
            uncertain.append("turn order")
        legal = not foul and not out
        made = legal and bool(pots)
        respot = 9 in pots and not legal
        left.difference_update(pots)
        if respot:
            left.add(9)
        if not out:
            st["shots"] += 1
            st["pots"] += int(made)
            st["balls"] += len(pots) if made else 0
            st["misses"] += int(not made and not foul and kind != "Safety")
            st["pot_pct"] = round(st["pots"] * 100 / st["shots"], 1)
            st["safeties"] += int(kind == "Safety" and not foul)
            st["combos"] += int(
                made and bool(first) and any(b != first for b in pots) and not breaking
            )
            for key, arr, target in [
                ("seconds", times, "avg_seconds"),
                ("aim", aims, "avg_aim"),
            ]:
                if e.get(key) is not None:
                    arr[p].append(e[key])
                    st[target] = round(sum(arr[p]) / len(arr[p]), 2)
        if breaking:
            st["breaks"] += 1
            st["successful_breaks"] += int(made)
        st["fouls"] += int(bool(foul))
        streak[team] = streak[team] + 1 if foul else 0
        for j in range(len(players)):
            if j % 2 != team or not made:
                runs[j] = 0
        if made:
            runs[p] += len(pots)
            st["best_run"] = max(runs[p], st["best_run"])
        clean = clean and made
        win = 1 - team if streak[team] >= 3 else team if legal and 9 in pots else None
        reason = (
            "Three fouls"
            if streak[team] >= 3
            else "Golden break"
            if breaking and win is not None
            else "Legal nine"
            if win is not None
            else ""
        )
        rows.append(
            dict(
                rack=rack,
                number=len(rows) + 1,
                event_index=event_index,
                score_before=f"{wins[0]} - {wins[1]}",
                recorded_at=e.get("recorded_at"),
                slot=p,
                team="AB"[p % 2],
                player=players[p]["name"],
                id=players[p]["id"],
                time=e.get("time"),
                shot="Break" if breaking else kind,
                lowest=low,
                first=first,
                rails=rail,
                balls=", ".join(map(str, pots)),
                pocket_details=details,
                foul=foul,
                respot=respot,
                result=reason
                or foul
                or (
                    "Push-out"
                    if out
                    else "Pot"
                    if made
                    else kind
                    if kind == "Safety"
                    else "Miss"
                ),
                review="" if e.get("reviewed") else ", ".join(uncertain),
                reviewed=bool(e.get("reviewed")),
                duration=e.get("duration"),
                confidence=e.get("confidence"),
                clip=e.get("clip"),
                clip_times=e.get("clip_times", []),
                paths=e.get("paths", {}),
                source=e.get("source", "Manual"),
                seconds=e.get("seconds"),
                aim=e.get("aim"),
            )
        )
        next_up[team] = (p + 2) % len(players)
        turn = team if made else 1 - team
        hand = bool(foul)
        push = breaking and legal
        choice = out and not foul
        breaking = False
        if win is not None:
            wins[win] += 1
            for j in range(win, len(players), 2):
                stats[j]["racks"] += 1
                stats[j]["break_runs"] += int(clean)
            st["golden_breaks"] += int(reason == "Golden break")
            racks.append(
                dict(
                    rack=rack,
                    winner="AB"[win],
                    result=reason,
                    score=f"{wins[0]} - {wins[1]}",
                    break_run=clean,
                )
            )
            if wins[win] >= race:
                winner = win
            else:
                rack += 1
            turn = win
            hand = push = choice = False
            breaking = clean = True
            left = set(range(1, 10))
            streak = [0, 0]
            runs = [0] * len(players)
        rows[-1].update(
            score_after=f"{wins[0]} - {wins[1]}",
            next_player=players[next_up[turn]]["name"] if winner is None else "",
            ball_in_hand=hand,
        )
    for row in rows:
        player = players[row.pop("slot")]
        row.update(
            photo=player.get("photo", ""),
            jersey=player.get("kit", ""),
            identifier=player.get("identifier", ""),
        )
    return dict(
        stats=stats,
        score=wins,
        current=next_up[turn],
        rack=rack,
        remaining=sorted(left),
        shots=rows,
        racks=racks,
        hand=hand,
        push=push,
        choice=choice,
        streak=streak,
        winner=winner,
        race_to=race,
        breaking=breaking,
    )
