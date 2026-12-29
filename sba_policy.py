"""Operator-approved 1.2 procedure. Evidence is distinct from adjudication."""

PROFILE = "SBA-1.2"


def direct_contact(shot, frames, remaining):
    """Conservative proximity test for an isolated impact on a fixed overhead feed."""
    import math

    target = shot.get("first_moved")
    if not target or not remaining or target != min(remaining):
        return False
    name = f"{target}_ball"
    expected = {"cue_ball", *(f"{n}_ball" for n in remaining)}
    before = shot["before"]
    if set(before) != expected:
        return False

    def dist(a, b):
        return math.hypot(a[0] - b[0], (a[1] - b[1]) * 9 / 16)

    previous = before
    stamp = shot["start"]
    for t, now in frames:
        if set(now) != expected or t - stamp > 0.10:
            return False
        if any(dist(now[k], before[k]) > 0.007 for k in expected - {name, "cue_ball"}):
            return False
        cue = previous["cue_ball"]
        if any(dist(cue, previous[k]) < 0.025 for k in expected - {name, "cue_ball"}):
            return False
        if dist(now[name], before[name]) > 0.008:
            return (
                0.011 <= dist(cue, previous[name]) <= 0.021
                and dist(now[name], cue) > dist(previous[name], cue)
                and dist(cue, before["cue_ball"]) > 0.02
            )
        previous, stamp = now, t
    return False


def reasons(event, breaking):
    if event.get("reviewed") or not event.get("camera"):
        return []
    flags = ["verify turn after earlier review"] if event.get("queued") else []
    if event.get("mismatch") or "player" not in event:
        flags.append("verify shooter")
    if event.get("scratch"):
        flags.append("scratch and foul")
    elif not event.get("cue_safe"):
        flags.append("cue ball unknown")
    if event.get("lost"):
        flags.append("lost " + ", ".join(event["lost"]))
    if event.get("rebound"):
        flags.append("possible rebound")
    if event.get("fallback"):
        flags.append("camera fallback")
    pots = event.get("pots", [])
    if not pots and not event.get("scratch"):
        flags.append("break outcome" if breaking else "safety or miss")
    if not event.get("contact_verified"):
        flags.append("first contact unverified")
    if pots and not event.get("verified_entries"):
        flags.append("check pocket evidence")
    if 9 in pots and flags:
        flags.append("hold rack result")
    return flags


def adjudicate(original, decision, player, balls):
    if decision not in (
        "Legal",
        "Safety",
        "Miss",
        "Scratch",
        "Other foul",
        "Foul and respot 9",
        "Scratch and respot 9",
        "No attempt",
    ):
        raise ValueError("Select a referee decision")
    if (
        not isinstance(balls, list)
        or any(type(x) != int or not 1 <= x <= 9 for x in balls)
        or len(set(balls)) != len(balls)
    ):
        raise ValueError("Check pocketed balls")
    if decision in ("Miss", "Safety", "No attempt") and balls:
        raise ValueError("Clear pocketed balls for this call")
    if decision == "Legal" and not balls:
        raise ValueError("Choose a no-pocket outcome")
    if decision in ("Scratch", "Other foul") and 9 in balls:
        raise ValueError("Confirm the referee's 9-ball disposition explicitly")
    if "respot" in decision and 9 not in balls:
        raise ValueError("No 9-ball selected")
    kind = (
        "Scratch"
        if decision.startswith("Scratch")
        else "Other foul"
        if "respot" in decision
        else decision
    )
    return dict(
        original,
        reviewed=True,
        player=player,
        kind=kind,
        scratch=kind == "Scratch",
        pots=balls,
        decision=decision,
    )


def timeline(row, event):
    labels = ["BREAK_SHOT" if row["shot"] == "Break" else "SHOT_STARTED"]
    for n in event.get("pots", []):
        labels.append("NINE_BALL_POCKETED" if n == 9 else f"BALL_{n}_POCKETED")
    if event.get("scratch") or event.get("kind") == "Scratch":
        labels.append("CUE_BALL_SCRATCH")
    if row.get("blocked"):
        return labels + ["PENDING_REVIEW"]
    if row["foul"]:
        labels += ["FOUL_CONFIRMED", "BALL_IN_HAND_AWARDED"]
    if row["result"] == "Safety":
        labels += ["LEGAL_SHOT_NO_POCKET", "SAFETY_CONFIRMED"]
    if row["result"] == "Golden break":
        labels.append("GOLDEN_BREAK_CONFIRMED")
    if row["result"] in ("Golden break", "Legal nine"):
        labels.append("RACK_COMPLETED")
    return labels
