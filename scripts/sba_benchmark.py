"""Time the production multi-scale detector on identical local replay samples."""

import json
import time

import cv2
import torch

from scripts.detector import EARLY, RACKS, REVIEWED, ROOT, Detector


def main():
    files = sorted((ROOT / "runs/sba-v1.1/overhead01/images").glob("*.jpg"))[::12]
    if not files:
        raise ValueError("Prepare overhead01 first")
    frames = [cv2.imread(str(f)) for f in files]
    results = []
    for model in (RACKS, REVIEWED, EARLY):
        detector = Detector(model)
        detector.predict(frames[0])
        for cycle in range(1, 4):
            start = time.perf_counter()
            for frame in frames:
                detector.predict(frame)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            results.append(
                dict(
                    model=model.name,
                    cycle=cycle,
                    frames=len(frames),
                    fps=round(len(frames) / (time.perf_counter() - start), 2),
                    device=torch.cuda.get_device_name()
                    if torch.cuda.is_available()
                    else "CPU",
                )
            )
            print(results[-1], flush=True)
    (ROOT / "runs/sba-speed.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
