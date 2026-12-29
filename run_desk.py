"""Start the Sharks desk. Only this computer can use it unless --network is given. See docs/step4/README.md."""

import argparse
import os
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def store_for(simulation, chosen):
    """Simulated matches never share a folder with real ones, nor do SBA trial matches (SBA_PREVIEW=1)."""
    base = Path(chosen).expanduser().resolve() if chosen else ROOT / ".local"
    return base / ("simulation" if simulation else "sba12-preview" if os.getenv("SBA_PREVIEW") == "1" else "matches")


def backup_for(simulation, chosen):
    """The folder for copies, or None for the usual one beside the records."""
    if not chosen:
        return None
    folder = Path(chosen).expanduser().resolve() / ("simulation" if simulation else "matches")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        test = folder / "write.test"
        test.write_text("")
        test.unlink()
    except OSError:
        raise SystemExit(f"Cannot write to the backup folder {folder}. Check the drive, or choose another folder.") from None
    return folder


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


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--simulation", action="store_true", help="simulated sources, separate records")
    parser.add_argument("--data", help="folder for match records (default: .local in this project)")
    parser.add_argument("--backup", help="folder for copies of the records, for example on another drive")
    parser.add_argument("--network", metavar="ADDRESS", help="also open the desk on this venue address of this computer")
    parser.add_argument("--subnet", help="venue network that may connect (default: ADDRESS/24)")
    parser.add_argument("--cert", help="certificate file, to encrypt the venue network")
    parser.add_argument("--key", help="key file of the certificate")
    parser.add_argument("--plain-http", action="store_true",
                        help="no encryption: others on the same network could read the PIN")
    return parser.parse_args(argv)


def free(address, port):
    """Fail early with a clear reason when the desk cannot use an address."""
    with socket.socket() as s:
        try:
            s.bind((address, port))
        except OSError:
            raise SystemExit(f"Cannot use {address}:{port}. Another program uses it, or it is not this computer's address.") from None


def cloud_only(folders):
    """How many files Windows would have to fetch from OneDrive before the desk can read them."""
    count, todo = 0, list(folders)
    while todo:
        for item in os.scandir(todo.pop()):
            if item.is_dir(follow_symlinks=False):
                todo.append(item.path)
            else:
                marks = getattr(item.stat(follow_symlinks=False), "st_file_attributes", 0)
                count += bool(marks & 0x401000)  # recall on data access, or offline
    return count


def cloud_warning(count):
    return count and (
        f"Warning: {count:,} files this desk needs are only in OneDrive. It starts slowly, and without internet it "
        "may not start at all. In Explorer, right-click the project folder and choose Always keep on this device."
    ) or None


def main():
    args = arguments()
    if args.port in (5000, 5015):
        raise SystemExit("Ports 5000 and 5015 belong to the current desk. Choose another port.")
    store = store_for(args.simulation, args.data)
    backup = backup_for(args.simulation, args.backup)
    lock = claim(store)
    import access
    import App
    import matchdesk
    import venue_server

    matchdesk.STORE, matchdesk.SIMULATION, matchdesk.BACKUP = store, args.simulation, backup
    os.chdir(ROOT)
    venue = None
    if args.network:
        venue = venue_server.plan(args.network, args.port, bool(access.load()["operators"]), args.subnet,
                                  args.plain_http, args.cert, args.key)
        free(venue["address"], args.port)
    free("127.0.0.1", args.port)
    print(f"{'SIMULATION' if args.simulation else 'Match'} desk: http://127.0.0.1:{args.port}/")
    print(f"Public score: http://127.0.0.1:{args.port}/desk/broadcast?mode=rotate")
    print(f"Records: {store}")
    print(f"Copies: {matchdesk.backups()}")
    if "onedrive" in str(store).lower() and not args.simulation:
        print("Warning: this folder syncs to OneDrive. Use --data with a folder that does not sync.")
    try:
        if warning := cloud_warning(cloud_only({str(ROOT), str(Path(sys.prefix))})):
            print(warning)
    except OSError:
        pass
    here = venue_server.server(App.app, "127.0.0.1", args.port)
    there = None
    if venue:
        access.network = dict(host=venue["host"], url=venue["url"])
        there = venue_server.server(App.app, venue["address"], args.port, venue["subnet"], venue["cert"], venue["key"])
        threading.Thread(target=there.run, daemon=True, name="venue").start()
        print(f"Venue network: {venue['url']}/ for devices in {venue['subnet']}")
        if args.plain_http:
            print("Warning: not encrypted. Use only a network that spectators cannot join.")
    try:
        here.run()
    finally:
        if there:
            there.should_exit = True
        lock.close()


if __name__ == "__main__":
    main()
