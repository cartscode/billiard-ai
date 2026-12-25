"""Build the standalone offline arena check from the current worktree."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build(path, player_weights=None):
    # Keep the package small and do not include recordings, captures or credentials.
    files = ["yolo26n.pt","test_arena_live.py","results/arena-paired.json","results/arena-timing.json",
             "results/arena-live.json","models/arena-shirts.npz"]
    files += [f"scripts/{n}.py" for n in ("__init__", "detector", "yellow", "arena_players",
              "player_tracks", "arena_crops", "fuse_players", "shirt_color", "stance_players",
              "live_players", "arena_live", "arena_timing")]
    files += [f"models/{n}.pt" for n in ("9ball-racks","yellow","arena-players",
                                         "arena-stance","arena-joint")]
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as z:
        for name in files:
            src = player_weights if name=="models/arena-players.pt" and player_weights else ROOT/name
            z.write(src,name)
        z.write(ROOT/"results/arena-live.md","README.md")
        z.writestr("requirements.txt","torch==2.9.1\ntorchvision==0.24.1\nultralytics==8.4.253\n"
                                      "opencv-python==4.13.0.92\nnumpy==2.5.5\n")
    with ZipFile(path) as z:
        if z.testzip() is not None:
            raise IOError("ZIP verification failed")
    print(path,path.stat().st_size,"bytes")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("path",type=Path)
    p.add_argument("--player-weights",type=Path,help="Package a specific fine-tuned player head")
    build(**vars(p.parse_args()))
