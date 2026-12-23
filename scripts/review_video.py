"""Inspect proposed frames, then merge an explicit list of accepted IDs into a training copy."""
import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from video_candidates import LIMIT, ROOT, SIZE, TRAIN, photo


def montage(queue, items):
    labels = {int(p.name.split("_")[1]): p for p in (TRAIN / "labels").glob("*.txt")}
    pairs = []
    for i, item in enumerate(items):
        if i % 12 == 0:
            sheet = Image.new("RGB", (1440, 4 * 292), "#132a31")
            draw = ImageDraw.Draw(sheet)
        stem = item["stem"]
        im = cv2.imread(str(queue / "images" / (stem + ".jpg")))
        ref = labels[item["anchor"]]
        src = photo(ref)
        a = np.loadtxt(ref, ndmin=2)
        original = {int(r[0]): r[1:] * SIZE for r in a if r[0] < 10}
        b = np.loadtxt(queue / "labels" / (stem + ".txt"), ndmin=2)
        tile = Image.fromarray(im[:, :, ::-1]).resize((476, 268))
        d = ImageDraw.Draw(tile)
        for row in b:
            k = int(row[0])
            if k == 10:
                continue
            x, y, w, h = row[1:] * SIZE
            color = "#ffca45" if k in item["moved"] else "white"
            d.text((x/1920*476-3, y/1080*268-17), str(k+1) if k < 9 else "C",
                   fill=color, stroke_width=1, stroke_fill="black")
            if k in item["moved"] or np.linalg.norm(original[k][:2] - [x, y]) > 4:
                pairs.append((i, k, cv2.getRectSubPix(src, (42,42), tuple(original[k][:2])),
                              cv2.getRectSubPix(im, (42,42), (float(x),float(y)))))
        left, top = i % 3 * 480, i % 12 // 3 * 292
        sheet.paste(tile, (left, top))
        draw.text((left + 8, top + 270), f"#{i}   {stem}   from {item['anchor']}", fill="white")
        if i % 12 == 11 or i == len(items)-1:
            sheet.save(queue / f"tables-{i//12}.jpg", quality=93)
    for i, (idx, k, src, dst) in enumerate(pairs):
        if i % 80 == 0:
            sheet = Image.new("RGB", (8*146, 10*92), "#132a31")
            draw = ImageDraw.Draw(sheet)
        x, y = i % 8 * 146, i % 80 // 8 * 92
        for j, crop in enumerate((src, dst)):
            sheet.paste(Image.fromarray(crop[:, :, ::-1]).resize((70,70)), (x+j*71,y))
        draw.text((x, y+71), f"#{idx}   {k+1 if k<9 else 'cue'}", fill="white")
        if i % 80 == 79 or i == len(pairs)-1:
            sheet.save(queue / f"pairs-{i//80}.jpg", quality=95)
    print(len(items), "frames and", len(pairs), "moved ball comparisons")


def merge(queue, items, accepted):
    out = ROOT / "dataset/expanded"
    if out.exists():
        raise FileExistsError(out)
    keep = {int(s) for s in accepted.split(",")}
    if not keep or not keep <= set(range(len(items))):
        raise ValueError("Use only inspected IDs from the montage")
    reviewed = ROOT / "dataset/reviewed"
    hashes = {hashlib.sha256(p.read_bytes()).digest() for p in reviewed.glob("*/images/*.jpg")}
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "expanded"
        shutil.copytree(TRAIN, stage / "train", ignore=shutil.ignore_patterns("*.cache"))
        manifest = []
        for idx in sorted(keep):
            item = items[idx]
            n, anchor, stem = item["frame"], item["anchor"], item["stem"]
            if not 0 <= anchor < n < LIMIT or n - anchor not in (170, 355) or stem != f"training_{n:06d}":
                raise ValueError(item)
            image = queue / "images" / (stem + ".jpg")
            label = queue / "labels" / (stem + ".txt")
            digest = hashlib.sha256(image.read_bytes()).digest()
            if digest in hashes:
                raise ValueError("Duplicate image")
            hashes.add(digest)
            a = np.loadtxt(label, ndmin=2)
            if not (np.isfinite(a).all() and sum(a[:, 0] == 10) == 6 and
                    (a[:, 3:] > 0).all() and (a[:, 1:3] >= a[:, 3:]/2).all() and
                    (a[:, 1:3] + a[:, 3:]/2 <= 1).all()):
                raise ValueError(label)
            shutil.copy2(image, stage / "train/images" / image.name)
            shutil.copy2(label, stage / "train/labels" / label.name)
            manifest.append(dict(item, review_index=idx, sha256=digest.hex()))
        config = (TRAIN.parent / "data.yaml").read_text().replace(
            (TRAIN / "images").as_posix(), (out / "train/images").as_posix())
        (stage / "data.yaml").write_text(config)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2))
        stage.rename(out)
    print(len(keep), "reviewed new frames added")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, default=ROOT / "runs/video_review")
    parser.add_argument("--accept", help="Comma-separated indices of visually reviewed frames")
    args = parser.parse_args()
    frames = json.loads((args.queue / "queue.json").read_text())["frames"]
    if args.accept:
        merge(args.queue, frames, args.accept)
    else:
        montage(args.queue, frames)
