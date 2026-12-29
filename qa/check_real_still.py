"""Run the setup check with the real networks on one still, shown as if it were a 30-a-second camera.

python qa/check_real_still.py STILL.jpg     Opens no camera and writes nothing.
"""
import sys
import threading
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import arena_capture
from desk_config import DEFAULTS, PRESETS

still = cv2.imread(sys.argv[1])


class Camera:
    failed = None

    def __init__(self, *a):
        self.began = time.monotonic()

    @property
    def last(self):
        now = time.monotonic()
        return round((now - self.began) * 30), now, still

    def close(self):
        pass


arena_capture.Camera = Camera
for preset in PRESETS:
    config = dict(live=True, diagnostic=True, sources=["0"], start=0, settings=DEFAULTS | preset["settings"])
    arena_capture.run(config, threading.Event(), lambda *a: None, lambda e: None)
    report = config["checker"].report()
    print(f"{preset['name']}: {report['level']}, offers {report['offer']}, {config['metrics']['device']}")
    for x in report["lines"]:
        print(f"   {x['level']:6}{x['name']}: {x['text']}", flush=True)
