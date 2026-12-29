"""python -m playertrain COMMAND. See docs/shotlog/training.md."""

import argparse
import json
import sys
from pathlib import Path

from playertrain import corrections, machine, models, score
from playertrain.store import ROOT, SPLITS, VIEWS, Store, sha, write


def arguments(argv):
    work = argparse.ArgumentParser(add_help=False)
    work.add_argument("--work", default=argparse.SUPPRESS, help="work folder (default: .local/playertrain in this project)")
    parser = argparse.ArgumentParser(prog="python -m playertrain", description="Prepare, train and test a player model for the shot logger. "
                                     "docs/shotlog/training.md explains every step.", parents=[work])
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    add = lambda name, words: commands.add_parser(name, help=words, description=words, parents=[work])
    add("doctor", "check this computer")
    add("status", "show matches, pictures and how many are verified")
    add("inventory", "show the views of every match, and if there is enough to justify training (exit code 0: ready)")
    p = add("import", "register a recording; the video itself is not copied")
    p.add_argument("video")
    p.add_argument("--match", required=True)
    p.add_argument("--split", required=True, choices=SPLITS)
    p.add_argument("--view", choices=VIEWS, default=VIEWS[0], help="where the camera is (default: overhead). opposite: overhead from the other end. "
                   "switched: a program that changes views")
    p.add_argument("--approved-by", required=True, help="who allowed the use of this recording")
    p = add("extract", "take pictures out of the recordings of a match")
    p.add_argument("--match", required=True)
    p.add_argument("--every", required=True, type=float, metavar="SECONDS")
    p.add_argument("--from", dest="start", type=score.seconds, default=0.0, metavar="TIME", help="seconds, 3:05 or 1:02:03")
    p.add_argument("--to", dest="end", type=score.seconds, metavar="TIME")
    p = add("corrections", "bring in the approved corrections of the shot logger, as pictures that a person must still check")
    p.add_argument("--log", required=True, metavar="FOLDER", help="the data folder of the shot logger, with shotlog.db")
    p.add_argument("--match", required=True, help="the match here, with its recordings already imported")
    p.add_argument("--shotlog-match", metavar="ID", help="only this match of the shot logger")
    p = add("candidates", "let the existing models propose boxes; a person must check them")
    p.add_argument("--match", required=True)
    p = add("review", "open the page for checking boxes, on this computer only")
    p.add_argument("--port", type=int, default=5035)
    p = add("version", "freeze the verified pictures into a dataset that never changes")
    p.add_argument("name")
    p.add_argument("--leave-out-unverified", action="store_true")
    p = add("train", "show the training plan; with --approve, train")
    p.add_argument("--data", required=True, metavar="VERSION")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--name", help="name of the result")
    p.add_argument("--batch", type=int, choices=range(1, 33), metavar="1-32")
    p.add_argument("--epochs", type=int, choices=range(1, 1000), metavar="N", help=f"never more than {models.MOST_EPOCHS}")
    p.add_argument("--workers", type=int, choices=range(5), default=2, metavar="0-4")
    p = add("evaluate", "compare a candidate with the original model on the test pictures")
    p.add_argument("--model", required=True, metavar="CANDIDATE")
    p.add_argument("--data", required=True, metavar="VERSION")
    p = add("score", "compare a shot log with a truth sheet: was the right player named?")
    p.add_argument("--log", required=True, metavar="EXPORT.json")
    p.add_argument("--truth", required=True, metavar="TRUTH.csv")
    p.add_argument("--tolerance", type=float, default=2.0, metavar="SECONDS")
    p.add_argument("--offset", type=float, default=0.0, metavar="SECONDS", help="added to the times of the log")
    p.add_argument("--as-corrected", action="store_true", help="judge the log after the operator's corrections")
    p = add("promote", "let the shot logger use a candidate")
    p.add_argument("--model", required=True, metavar="CANDIDATE")
    p.add_argument("--approved-by", required=True)
    p.add_argument("--accept-fewer-aiming", action="store_true")
    p.add_argument("--accept-withdrawn", action="store_true", help="also if a correction in its dataset was taken back later")
    p = add("rollback", "go back to the model before this one")
    p.add_argument("--show", action="store_true", help="only say which model is used now")
    return parser.parse_args(argv)


def review(store, port):
    import logging

    from werkzeug.serving import make_server

    from playertrain.review import create
    from run_desk import free

    if port in (5000, 5015, 5020, 5030):
        raise ValueError("That port belongs to the desk or the shot logger. Choose another one.")
    free("127.0.0.1", port)
    server = make_server("127.0.0.1", port, create(store), threaded=True)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)  # no line for every picture
    print(f"Open http://127.0.0.1:{port}/ and press Ctrl+C here to stop.", flush=True)
    server.serve_forever()


def count(n):
    return f"{n['recordings']} recording(s), {n['pictures']} pictures, {n['verified']} verified"


def inventory(found):
    for match, r in found["matches"].items():
        for view, n in r["views"].items():
            print(f"{match} ({r['split']}), {view}: {count(n)}")
    print("\nVerified pictures per view:")
    for view in VIEWS:
        n = found["views"].get(view)
        print(f"  {view}: " + (", ".join(f"{n[s]} {s}" for s in SPLITS) if n else "no recording"))
    if found["missing"]:
        print("\nNot ready to train. Missing:\n" + "\n".join(f"  {m}" for m in found["missing"]))
    else:
        print("\nReady: there are enough checked pictures to try training. First use score to see if training is the right answer.")
    print("These limits are a sensible start. They were not measured.")
    return 1 if found["missing"] else 0


def execute(a):
    if a.command == "rollback":
        if a.show:
            print(f"The shot logger uses: {(models.read(models.POINTER) or {}).get('weights', 'the original model')}")
        else:
            print(f"The shot logger now uses: {(models.rollback() or {}).get('weights', 'the original model')}\nRestart the shot logger.")
        return 0
    store = Store(getattr(a, "work", None) or ROOT / ".local" / "playertrain")
    if "onedrive" in str(store.work).lower():
        print("Warning: this folder syncs to OneDrive. Player pictures should stay on this computer: use --work.", file=sys.stderr)
    if a.command == "doctor":
        return 0 if machine.doctor(store.work) else 1
    if a.command == "status":
        for match, n in store.status().items():
            print(f"{match}: {n['split']}, {count(n)}")
            for view, m in n["views"].items():
                print(f"  {view}: {count(m)}")
        print(f"Work folder: {store.work}")
    elif a.command == "inventory":
        return inventory(store.inventory())
    elif a.command == "import":
        v = store.add(a.video, a.match, a.split, a.approved_by, a.view)
        print(f"{v['match']} ({v['split']}, {v['view']}): {v['width']}x{v['height']}, {v['fps']} pictures per second, {v['duration']} seconds. The video was not copied.")
    elif a.command == "extract":
        n = store.extract(a.match, a.every, a.start, a.end)
        print(f"{n['new']} new pictures, {n['kept']} were already there, {n['unreadable']} could not be read")
    elif a.command == "corrections":
        n = corrections.bring(store, a.log, a.match, a.shotlog_match)
        print(f"{n['new']} new corrections, {n['kept']} were already there. None of the pictures is verified by this: open review.")
        for why, number in n["skipped"].items():
            print(f"Skipped {number}: {why}")
    elif a.command == "candidates":
        store.videos(a.match)  # a wrong name is told before the models load
        n = store.propose(a.match, models.proposer(), sha(models.STANCE))
        print(f"{n['proposed']} pictures have proposed boxes, {n['kept']} were left as a person saved them. None of the proposals is verified.")
    elif a.command == "review":
        review(store, a.port)
    elif a.command == "version":
        v = store.freeze(a.name, a.leave_out_unverified)
        print(json.dumps(v["counts"], indent=1))
        print(f"{v['name']} is frozen. Data hash {v['data_hash'][:16]}. Left out as not verified: {v['left_out_unverified']}. "
              f"Corrections from the shot logger: {len(v['corrections'])}")
    elif a.command == "train":
        models.train(store, a.data, a.approve, a.name, a.batch, a.epochs, a.workers)
    elif a.command == "evaluate":
        models.evaluate(store, a.model, a.data)
    elif a.command == "score":
        result = score.score(a.log, a.truth, a.tolerance, a.offset, a.as_corrected)
        base = store.work / "scores" / f"{Path(a.log).stem}--{Path(a.truth).stem}"
        write(f"{base}.json", result)
        Path(f"{base}.md").write_text(score.report(result) + "\n", encoding="utf8")
        print(score.report(result) + f"\nEvery shot: {base}.json")
    elif a.command == "promote":
        print(f"The shot logger will use {models.promote(store, a.model, a.approved_by, a.accept_fewer_aiming, a.accept_withdrawn)['weights']} after a restart.")
    return 0


def main(argv=None):
    a = arguments(argv)
    try:
        return execute(a)
    except (ValueError, OSError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as exc:
        print(f"Stopped: {exc.name} is not installed. Run setup_training.bat first.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
