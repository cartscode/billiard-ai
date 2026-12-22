"""Make a portable, read-only label viewer next to the local dataset."""
from pathlib import Path
from urllib.parse import quote
import json


def build(folder):
    entries = []
    for split in ("train", "valid", "test"):
        for image in sorted((folder / split / "images").glob("*.jpg")):
            label = folder / split / "labels" / (image.stem + ".txt")
            boxes = [list(map(float, r.split())) for r in label.read_text().splitlines() if r.strip()]
            frame = image.stem.split("_jpg.rf.")[0].split("_")[-1]
            ids = [b[0] for b in boxes]
            review = (0 in ids and 8 not in ids and frame != "064680") or frame == "134211"
            entries.append(dict(split=split, id=frame, boxes=boxes, flag=review,
                                src=quote(image.relative_to(folder).as_posix()),
                                label=quote(label.relative_to(folder).as_posix())))
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    if not entries:
        raise ValueError("No images found. Run local.py prepare first.")
    (folder / "review.html").write_text(
        template.replace("/*FRAMES*/[]", json.dumps(entries).replace("<", r"\u003c")), encoding="utf-8")
    print(f"Viewer: {len(entries)} frames, {sum(x['flag'] for x in entries)} for yellow-ball review.")


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1] / "dataset")
