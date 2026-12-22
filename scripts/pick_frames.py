import shutil
from pathlib import Path

SRC = Path("dataset/frames")
DST = Path("dataset/to_label")
EVERY_N = 4  # copy 1 frame out of every 4

DST.mkdir(parents=True, exist_ok=True)

frames = sorted(SRC.glob("*.jpg"))
picked = frames[::EVERY_N]

for f in picked:
    shutil.copy2(f, DST / f.name)

print(f"Found {len(frames)} frames, copied {len(picked)} to {DST}")