"""Rebuild a separate split-preserving copy from the reviewed Hadley vs Dennis export."""
from pathlib import Path
from collections import Counter
import csv
import json
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset"
OUT = DATA / "reviewed"
# Visually reviewed frame IDs. 064680 was obscured and is intentionally absent.
NINES = set("""
014553 017787 021021 048510 050666 069531 070070 071148 075999 078155
087857 106722 107800 108339 110495 116963 135828 136367 138523
152537 153615 156310
181643 183799 184338 185955 186494 189728 198891 199969 200508 201047
203203 203742 204820 207515 208054 231231 231770 241472 242550 244167
251174 252252 252791 253869 255486
""".split())
SWAP = "134211"


def prepare():
    if OUT.exists():
        raise SystemExit(f"Preserving existing reviewed copy at {OUT}")
    changes, seen = [], set()
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        stage = Path(tmp) / "reviewed"
        for split in ("train", "valid", "test"):
            shutil.copytree(DATA / split, stage / split, ignore=shutil.ignore_patterns("*.cache"))
            for p in sorted((stage / split / "labels").glob("*.txt")):
                frame = p.name.split("_")[1]
                if frame not in NINES and frame != SWAP:
                    continue
                if not p.name.startswith("20260708-Hadley-vs-Dennis_") or frame in seen:
                    raise ValueError(p)
                seen.add(frame)
                rows = p.read_text().splitlines()
                ids = [r.split()[0] for r in rows]
                if ids.count("0") != 1 or ids.count("8") != int(frame == SWAP):
                    raise ValueError(f"Review changed input at {p}")
                for i, c in enumerate(ids):
                    if c in ("0", "8"):
                        new = "8" if c == "0" else "0"
                        rows[i] = new + rows[i][1:]
                        changes.append([split, frame, p.name, i+1, c, new])
                p.write_text("\n".join(rows)+"\n", newline="\n")
        if seen != NINES | {SWAP} or len(changes) != 49:
            raise ValueError("Unexpected export, no corrections applied")
        config = (DATA / "data.yaml").read_text(encoding="utf-8").splitlines()
        config[0] = "path: " + json.dumps(OUT.as_posix())
        (stage / "data.yaml").write_text("\n".join(config)+"\n", encoding="utf-8")
        with (stage / "changes.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["split", "frame", "filename", "line", "old_class", "new_class"])
            writer.writerows(changes)
        stage.rename(OUT)
    print(len(seen), "reviewed frames.", Counter(r[0] for r in changes), "changed boxes.")


if __name__ == "__main__":
    prepare()
