"""Transfer reviewed rack layouts within the training interval of the same fixed-camera match."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import cv2
import numpy as np

from video_candidates import read_frame, SIZE, ROOT

# Center the nine using a small template from the ensuing stationary rack.
GROUPS = {
    1617: [937, 1277, 1447],
    42581: [42071, 42241, 42411],
    56056: [55376, 55546, 55716],
    105105: [104255, 104595, 104765],
    130438: [129843, 130013, 130183],
    141218: [140623, 140878, 141048],
}


def build(video):
    data = ROOT / "dataset/expanded"
    out = ROOT / "dataset/racks"
    if out.exists():
        raise FileExistsError(out)
    cap = cv2.VideoCapture(str(video))
    tiles, records = [], {}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "racks"
        shutil.copytree(data / "train", stage / "train", ignore=shutil.ignore_patterns("*.cache"))
        for anchor, samples in GROUPS.items():
            label = next((data / "train/labels").glob(f"*_{anchor:06d}_*.txt"))
            rows = np.loadtxt(label)
            rows[:, 1:] *= SIZE
            ref = read_frame(cap, anchor)
            x, y = rows[rows[:, 0] == 8, 1:3][0].round().astype(int)
            tile = ref[y-19:y+20, x-28:x+29]
            for n in samples:
                if not 0 < anchor - n < 1100 or anchor > 142835:
                    raise ValueError(n)
                im = read_frame(cap, n)
                roi = im[y-35:y+36, x-44:x+45]
                match = cv2.matchTemplate(roi, tile, cv2.TM_CCOEFF_NORMED)
                _, score, _, loc = cv2.minMaxLoc(match)
                shift = np.array(loc) - 16
                boxes = rows.copy()
                boxes[boxes[:, 0] < 9, 1:3] += shift
                # Find the bright isolated cue ball to the right of the rack.
                gray = cv2.cvtColor(im[242:835, 725:1550], cv2.COLOR_BGR2GRAY)
                peak, pos = cv2.minMaxLoc(cv2.GaussianBlur(gray, (23, 23), 6))[1::2]
                cue = np.array(pos) + [725, 242]
                boxes[boxes[:, 0] == 9, 1:3] = cue
                stem = f"rack_{n:06d}"
                cv2.imwrite(str(stage / f"train/images/{stem}.jpg"), im, [1, 95])
                visual = im.copy()
                for k, a, b, w, h in boxes:
                    cv2.circle(visual, (round(a), round(b)), 13, (0,255,255), 1)
                    cv2.putText(visual, str(int(k)+1), (round(a)-4,round(b)+4), 0, .38, (255,255,255), 1)
                a,b = cue
                panel = visual[460:624, 536:754].copy()
                cv2.putText(panel, str(n), (3,16), 0, .43, (255,255,255), 1)
                panel[:44,-44:] = visual[b-22:b+22,a-22:a+22]
                tiles.append(panel)
                records[n] = dict(anchor=anchor, shift=shift.tolist(), score=round(score, 3), cue=cue.tolist())
                boxes[:, 1:] /= SIZE
                np.savetxt(stage / f"train/labels/{stem}.txt", boxes, fmt="%d %.8f %.8f %.8f %.8f")
        cap.release()
        config = (data / "data.yaml").read_text().splitlines()
        config[1] = "train: " + json.dumps((out / "train/images").as_posix())
        (stage / "data.yaml").write_text("\n".join(config) + "\n")
        (stage / "racks.json").write_text(json.dumps(records, indent=2))
        cv2.imwrite(str(stage / "review.jpg"), np.vstack([np.hstack(tiles[i:i+6]) for i in range(0,len(tiles),6)]))
        stage.rename(out)
    print("Review dataset/racks/review.jpg before training.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    build(parser.parse_args().video)
