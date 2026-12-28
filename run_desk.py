"""Start the Sharks desk on this computer only. See docs/m1/setup.md."""

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def store_for(simulation, chosen):
    """Simulated matches never share a folder with real ones."""
    base = Path(chosen).expanduser().resolve() if chosen else ROOT / ".local"
    return base / ("simulation" if simulation else "matches")


def claim(store):
    """Hold a lock file for as long as this desk runs, so two desks cannot write one store."""
    store.mkdir(parents=True, exist_ok=True)
    handle = open(store / "desk.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise SystemExit(f"Another desk is already using {store}. Close it first.") from None
    return handle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--simulation", action="store_true", help="simulated sources, separate records")
    parser.add_argument("--data", help="folder for match records (default: .local in this project)")
    args = parser.parse_args()
    if args.port in (5000, 5015):
        raise SystemExit("Ports 5000 and 5015 belong to the current desk. Choose another port.")
    store = store_for(args.simulation, args.data)
    lock = claim(store)
    import App
    import matchdesk

    matchdesk.STORE, matchdesk.SIMULATION = store, args.simulation
    os.chdir(ROOT)
    print(f"{'SIMULATION' if args.simulation else 'Match'} desk: http://127.0.0.1:{args.port}/")
    print(f"Public score: http://127.0.0.1:{args.port}/desk/broadcast?mode=rotate")
    print(f"Records: {store}")
    if "onedrive" in str(store).lower() and not args.simulation:
        print("Warning: this folder syncs to OneDrive. Use --data with a folder that does not sync.")
    try:
        App.app.run("127.0.0.1", args.port, threaded=True)
    finally:
        lock.close()


if __name__ == "__main__":
    main()
