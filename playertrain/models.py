"""Propose boxes, train a candidate, test it against the original model, and choose what the shot logger uses.

The weights in models/ are only ever read. A candidate stays in the work folder; the shot logger finds it through POINTER.
"""

import platform
import statistics
import time
from pathlib import Path

from playertrain import corrections, machine
from playertrain.store import ROOT, VIEWS, named, now, person, picture, read, sha, write

STANCE, GENERAL = ROOT / "models" / "arena-stance.pt", ROOT / "yolo26n.pt"
SIDE = ROOT / "models" / "arena-stance-side.pt"  # in use for every camera that is not straight above
POINTER = ROOT / ".local" / "shotlog" / "player_model.json"  # read by the shot logger
SEED, MOST_EPOCHS, PATIENCE = 42, 60, 8
SURE = 0.5  # the shot logger's usual "Aiming confidence"
COUNTS = ("person found", "partial found", "aiming right", "aiming found", "staff called player", "screen called player", "no aiming answer")


def predictor(weights, classes=None, sure=0.25):
    """A function that gives [(box, confidence, class)] for a picture."""
    machine.quiet()
    import torch
    from ultralytics import YOLO

    net, device = YOLO(str(weights)), 0 if torch.cuda.is_available() else "cpu"
    return lambda image: [(r[:4], r[4], int(r[5])) for r in net.predict(
        image, device=device, imgsz=machine.SIZE, conf=sure, classes=classes, verbose=False)[0].boxes.data.tolist()]


def shared(a, b):
    """Overlap of two boxes, 0 to 1."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    both = max(w, 0) * max(h, 0)
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def proposer():
    """First boxes for the review: the posture model, and the general person model for people it does not know."""
    posture, people = predictor(STANCE), predictor(GENERAL, classes=[0])

    def guess(image):
        height, width = image.shape[:2]
        rows = [(box, "nonplayer" if kind == 2 else "person", "yes" if kind == 1 else "no") for box, _, kind in posture(image)]
        rows += [(box, "person", "unclear") for box, _, _ in people(image) if all(shared(box, r[0]) < 0.5 for r in rows)]
        out = []
        for (l, u, r, b), label, aiming in rows:
            box = [max(0, round(l)), max(0, round(u)), min(width, round(r)), min(height, round(b))]
            if box[0] < box[2] and box[1] < box[3]:
                out.append(dict(box=box, label=label, player="none", aiming=aiming, shooter=False))
        return out[:50]

    return guess


# ------------------------------------------------------------ training

def run_training(plan, folder):
    machine.quiet()
    from ultralytics import YOLO
    from ultralytics.utils import SETTINGS

    # Player pictures stay here: switch off every reporting service, for this run only.
    dict.update(SETTINGS, {k: False for k in ("clearml", "comet", "dvc", "hub", "mlflow", "neptune", "raytune", "wandb") if k in SETTINGS})
    # Small colour changes only, because shirts matter. Mirroring both ways is right for a camera that looks straight down.
    YOLO(str(STANCE)).train(
        data=str(plan["folder"] / "data.yaml"), project=str(folder.parent), name=folder.name, exist_ok=True, epochs=plan["epochs"],
        patience=PATIENCE, imgsz=plan["size"], batch=plan["batch"], device=plan["device"], workers=plan["workers"], seed=SEED,
        deterministic=True, cache=False, optimizer="AdamW", lr0=0.0002, freeze=8, warmup_epochs=2, mosaic=0, close_mosaic=0, scale=0.15,
        translate=0.06, hsv_h=0.006, hsv_s=0.25, hsv_v=0.3, fliplr=0.5, flipud=0.5, degrees=1, plots=False, verbose=False)


def train(store, version, approve=False, name=None, batch=None, epochs=None, workers=2):
    data = store.version(version)
    if approve:
        corrections.refresh(store)
    facts = machine.look(store.work)
    plan = dict(machine.suggest(facts["vram"]), workers=workers, folder=data["folder"])
    plan.update({k: v for k, v in dict(batch=batch, epochs=epochs).items() if v})
    plan["epochs"] = min(plan["epochs"], MOST_EPOCHS)
    name = named(name or f"{data['name'][:20]}-{now()[2:16].replace(':', '').lower()}", "candidate")
    folder = store.work / "candidates" / name
    if folder.exists():
        raise ValueError(f"{name} already exists. Choose another --name.")
    for split in ("train", "val"):
        print(f"{split:<6} " + "; ".join(f"{m}: {n['used for YOLO']} pictures" for m, n in data["counts"][split].items() if n["used for YOLO"]))
    print(f"Start from {STANCE.name}, batch {plan['batch']}, size {plan['size']}, at most {plan['epochs']} epochs "
          f"(stops after {PATIENCE} without progress), device {plan['device']}, seed {SEED}\nResult in {folder}")
    if gone := corrections.taken_back(store, data["name"]):
        print(f"Warning: {len(gone)} correction(s) in {data['name']} were taken back in the shot logger. Freeze a new version: promote will refuse this one.")
    if not approve:
        print("Nothing was trained. Add --approve to start.")
        return None
    if not facts["torch"]:
        raise ValueError("PyTorch is not installed. Run setup_training.bat first.")
    # A correction in a test match, or with an unclear pose, is in the version but teaches nothing.
    learned = sorted({u for r in read(data["folder"] / "labels.json") if r["split"] != "test" and r["taught"] for u in r.get("corrections", [])})
    row = dict({k: v for k, v in plan.items() if k != "folder"}, status="started", started=now(), version=data["name"], data_hash=data["data_hash"],
               matches=sorted({m for s in ("train", "val") for m in data["counts"][s]}), seed=SEED, patience=PATIENCE, base=sha(STANCE),
               versions=dict(python=platform.python_version(), torch=facts["torch"], ultralytics=facts.get("ultralytics")), gpu=facts.get("gpu"),
               corrections=learned)
    write(folder / "candidate.json", row)
    run_training(plan, folder)
    row.update(status="done", finished=now(), weights="weights/best.pt", sha256=sha(folder / "weights" / "best.pt"))
    write(folder / "candidate.json", row)
    corrections.tell(store, learned, "trained", f"candidate {name}")
    print(f"Candidate {name} is ready. Next: evaluate --model {name} --data {data['name']}")
    return row


def candidate(store, name):
    folder = store.work / "candidates" / named(name, "candidate")
    row = read(folder / "candidate.json")
    if not row or row["status"] != "done":
        raise ValueError(f"There is no finished candidate {name}")
    weights = folder / row["weights"]
    if not weights.is_file() or sha(weights) != row["sha256"]:
        raise ValueError(f"The weights of {name} are missing or changed since training")
    return row | dict(name=folder.name, path=weights)


# ------------------------------------------------------------ evaluation

def compare(truth, seen):
    """Counts [right, of] for one picture. A person is found when the boxes overlap by half; every box is used once."""
    n = {k: [0, 0] for k in COUNTS}
    pairs = sorted(((shared(t["box"], s[0]), i, k) for i, t in enumerate(truth) for k, s in enumerate(seen)), reverse=True)
    match = {}
    for part, i, k in pairs:
        if part >= 0.5 and i not in match and k not in match.values():
            match[i] = k
    aims = {k for k, (_, conf, kind) in enumerate(seen) if kind == 1 and conf >= SURE}
    unclear = set()
    for i, t in enumerate(truth):
        k = match.get(i)
        player = k is not None and seen[k][2] != 2
        if t["label"] in ("nonplayer", "screen"):
            key = "staff called player" if t["label"] == "nonplayer" else "screen called player"
            n[key] = [n[key][0] + player, n[key][1] + 1]
            continue
        for key in ("person found", *["partial found"] * (t["label"] == "partial")):
            n[key][0] += player
            n[key][1] += 1
        if t["aiming"] == "yes":
            n["aiming found"][0] += k in aims
            n["aiming found"][1] += 1
        elif t["aiming"] == "unclear":
            unclear.add(k)
        n["aiming right"][0] += t["aiming"] == "yes" and k in aims
    n["aiming right"][1] = len(aims - unclear)
    if n["aiming found"][1]:
        n["no aiming answer"] = [int(not aims), 1]
    return n


def measure(guess, rows, folder):
    matches, views, times = {}, {}, []
    for i, r in enumerate(rows):
        image = picture(folder / "images" / "test" / f"{r['id']}.jpg")
        if i == 0:
            guess(image)  # the first picture is slow because the network is still loading
        start = time.perf_counter()
        seen = guess(image)
        times.append(1000 * (time.perf_counter() - start))
        counts = compare(r["boxes"], seen)
        for group, name in ((matches, r["match"]), (views, r.get("view", VIEWS[0]))):
            total = group.setdefault(name, {k: [0, 0] for k in COUNTS})
            for key, (a, b) in counts.items():
                total[key] = [total[key][0] + a, total[key][1] + b]
    return dict(all={k: [sum(m[k][i] for m in matches.values()) for i in (0, 1)] for k in COUNTS}, matches=matches, views=views,
                ms_median=round(statistics.median(times), 2), ms_slowest=round(max(times), 2), fps=round(1000 / max(statistics.mean(times), 1e-6), 1))


def part(pair):
    return f"{pair[0]}/{pair[1]}" + (f" ({100 * pair[0] / pair[1]:.1f} %)" if pair[1] else "")


def evaluate(store, name, version):
    new, data = candidate(store, name), store.version(version)
    rows = [r for r in read(data["folder"] / "labels.json") if r["split"] == "test"]
    if both := {r["match"] for r in rows} & set(new["matches"]):
        raise ValueError(f"{name} was trained on {', '.join(sorted(both))}, which is a test match in {version}")
    e = dict(name=new["name"], sha256=new["sha256"], baseline_sha256=sha(STANCE), version=data["name"], data_hash=data["data_hash"], at=now(),
             pictures=len(rows), baseline=measure(predictor(STANCE), rows, data["folder"]),
             side_sha256=sha(SIDE), side=measure(predictor(SIDE), rows, data["folder"]),
             candidate=measure(predictor(new["path"]), rows, data["folder"]))
    lines = [f"# {new['name']} on {data['name']}", "",
             f"{len(rows)} test pictures from {len(e['candidate']['matches'])} match(es) that were not used for training. "
             "**This is not the accuracy of naming the shooter.** It counts people and poses in single pictures. "
             "Compare a shot log with a truth sheet (`score`) for that.", ""]
    for title, pick in [("All matches", lambda m: m["all"])] + [(k, lambda m, k=k: m["matches"][k]) for k in e["candidate"]["matches"]] \
            + [(f"View: {k}", lambda m, k=k: m["views"][k]) for k in e["candidate"]["views"]]:
        lines += [f"## {title}", "", "| Count | Original | Side cameras | Candidate |", "|---|---|---|---|"]
        lines += [f"| {k} | {part(pick(e['baseline'])[k])} | {part(pick(e['side'])[k])} | {part(pick(e['candidate'])[k])} |" for k in COUNTS] + [""]
    lines += ["person found: players in view that were found and not called staff. aiming right: aiming answers that were right. "
              "aiming found: aiming players that were found. "
              "screen called player: figures on a screen or poster that were taken for a player. no aiming answer: pictures with an aiming player and no answer.", "",
              *(f"{t}: {m['ms_median']} ms per picture (slowest {m['ms_slowest']} ms), {m['fps']} pictures per second"
                for t, m in (("Original", e["baseline"]), ("Side cameras", e["side"]), ("Candidate", e["candidate"])))]
    base = store.work / "evaluations" / f"{new['name']}--{data['name']}"
    write(base.with_suffix(".json"), e)
    base.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines) + f"\n\nSaved as {base}.json and .md")
    return e


# ------------------------------------------------------------ which model the shot logger uses

def worse(e, key, than):
    (a, b), (c, d) = e["candidate"]["all"][key], e[than]["all"][key]
    return not b or bool(d) and a * d < c * b


def promote(store, name, approved_by, fewer=False, withdrawn=False):
    approved_by, new = person(approved_by, "approves this model"), candidate(store, name)
    corrections.refresh(store)
    if (gone := corrections.taken_back(store, new["version"], new.get("corrections", []))) and not withdrawn:
        raise ValueError(f"{len(gone)} correction(s) in {new['version']} were taken back in the shot logger after {name} was trained on it. Check the pictures "
                         "again, freeze a new version and train again. Add --accept-withdrawn only if you know that they do no harm.")
    tests = [e for e in (read(p) for p in sorted((store.work / "evaluations").glob("*.json")))
             if e["sha256"] == new["sha256"] and e["baseline_sha256"] == sha(STANCE) and e.get("side_sha256") == sha(SIDE)]
    if not tests:
        raise ValueError(f"First evaluate {name}: there is no test of exactly these weights against the models in use")
    # Every test counts, not only the best one. The new model is then used for all cameras, so it is compared with both it replaces.
    for e, (than, title) in ((e, t) for e in tests for t in (("baseline", "original"), ("side", "model for side cameras"))):
        both = lambda key: f"{part(e['candidate']['all'][key])}, {title} {part(e[than]['all'][key])}"
        for key in ("person found", "aiming right"):
            if worse(e, key, than):
                raise ValueError(f"It must be measured and not worse than the {title}. On {e['version']}, {key}: {both(key)}")
        if worse(e, "aiming found", than) and not fewer:
            raise ValueError(f"It finds fewer aiming players on {e['version']}: {both('aiming found')}. "
                             "More shots may stay unknown. Add --accept-fewer-aiming if that is wanted.")
    old = read(POINTER)
    if old and old["sha256"] == new["sha256"]:
        raise ValueError(f"The shot logger already uses {name}")
    history = [*old.pop("history", []), old] if old else []
    row = dict(weights=str(new["path"]), sha256=new["sha256"], approved_by=approved_by, at=now(), history=history)
    write(POINTER, row)
    corrections.tell(store, new.get("corrections", []), "in use", f"candidate {new['name']}")
    return row


def rollback():
    """Back to the model before this one. None: the original model."""
    old = read(POINTER)
    if not old:
        raise ValueError("The shot logger already uses the original model")
    history = old.get("history", [])
    while history:
        last = history.pop()
        if Path(last["weights"]).is_file() and sha(last["weights"]) == last["sha256"]:
            write(POINTER, last | dict(history=history))
            return last
        print(f"Skipped {last['weights']}: missing or changed")
    POINTER.unlink()
    return None
