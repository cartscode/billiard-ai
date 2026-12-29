"""SBA 1.2 rules for singles. A match uses them only when the operator chose them at setup.

What differs from the usual rules: no push-out, three fouls in a row do not lose the rack, only a
declared miss counts as a miss, and the camera never guesses a foul. These rules are not official yet:
see configs/sba_v1_1.json.
"""

PROFILE = "SBA-1.2"
NO_POT = ["Miss", "Safety", "No attempt"]  # what the operator chooses from when no ball went down


def check(kind, pots, breaking, fouls, respot):
    """Refuse a decision that these rules do not allow, or that leaves something open."""
    if kind == "Safety" and breaking:
        raise ValueError("A break cannot be a safety. Choose miss or no attempt.")
    if kind in NO_POT and pots:
        raise ValueError(f"Clear the potted balls first, or choose another result than {kind.lower()}.")
    if kind not in fouls + NO_POT and not pots:
        raise ValueError("No ball went down. Choose " + ("miss" if breaking else "miss, safety") + " or no attempt.")
    if kind in fouls and 9 in pots and respot is not True:
        raise ValueError("The 9 went down on a foul. Confirm that it goes back on the table.")


def reasons(event, breaking):
    """Why the sba/v1.2 desk held a call back. Only for reading matches which that desk saved.

    That desk kept undecided camera calls inside the ledger, marked with camera=True.
    This desk keeps them outside it, so nothing it saves is ever held here.
    """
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
