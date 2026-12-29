"""Start the Sharks player recognition and shot logger. Only this computer can open it. See docs/shotlog/README.md."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5030)
    parser.add_argument("--practice", action="store_true", help="add a drawn practice table, with separate records")
    parser.add_argument("--data", help="folder for the shot log (default: .local/shotlog in this project)")
    parser.add_argument("--videos", help="folder with recordings (default: videos in this project)")
    parser.add_argument("--players", help="registered players: a profiles.json, or the desk on this computer such as "
                                          "http://127.0.0.1:5020 (default: the desk's own file in this project)")
    return parser.parse_args(argv)


def main():
    args = arguments()
    if args.port in (5000, 5015, 5020):
        raise SystemExit("Ports 5000, 5015 and 5020 belong to the desk. Choose another port.")
    from run_desk import claim, cloud_only, cloud_warning, free

    data = Path(args.data).expanduser().resolve() if args.data else ROOT / ".local" / "shotlog"
    data = data / ("practice" if args.practice else "matches")
    videos = Path(args.videos).expanduser().resolve() if args.videos else ROOT / "videos"
    lock = claim(data)
    free("127.0.0.1", args.port)
    os.chdir(ROOT)  # the models are found from here
    import venue_server
    from shotlog.server import create

    app = create(data, videos, args.players or ROOT / ".local" / "matches" / "profiles.json", args.practice)
    print(f"Shot logger: http://127.0.0.1:{args.port}/" + ("  (practice)" if args.practice else ""))
    print(f"Shot log: {data}")
    if "onedrive" in str(data).lower() and not args.practice:
        print("Warning: this folder syncs to OneDrive. Use --data with a folder that does not sync.")
    if warning := cloud_warning(cloud_only({str(ROOT / "models"), str(Path(sys.prefix))})):
        print(warning)
    try:
        venue_server.server(app, "127.0.0.1", args.port).run()
    finally:
        app.live.stop()
        lock.close()


if __name__ == "__main__":
    main()
