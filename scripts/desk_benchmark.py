"""Measure actual desk publish rate for each selectable target on a local clip."""

import argparse
import json
import threading
import time
from pathlib import Path
from statistics import median

from arena_capture import run
from desk_config import settings


def benchmark(source, rate, count):
    stop = threading.Event()
    times = []
    cfg = dict(
        live=False,
        sources=[str(source)],
        start=197,
        settings=settings({"fps": rate, "replay": "off"}),
        labels={},
    )

    def publish(*args):
        times.append(time.perf_counter())
        if len(times) >= count + 11:
            stop.set()

    run(cfg, stop, publish, lambda _: None)
    if len(times) < count + 11:
        raise RuntimeError("Recording too short")
    samples = times[10:]
    intervals = sorted(b - a for a, b in zip(samples, samples[1:]))
    return dict(
        requested=rate,
        target=round(cfg["metrics"]["target"], 3),
        delivered=round(count / (samples[-1] - samples[0]), 2),
        median_ms=round(1000 * median(intervals), 1),
        p95_ms=round(1000 * intervals[int(0.95 * count)], 1),
        intervals=count,
        device=cfg["metrics"]["device"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source", type=Path, default=Path("videos/20260708 Hadley vs Dennis.mp4")
    )
    parser.add_argument(
        "--out", type=Path, default=Path("runs/wizard30/benchmark.json")
    )
    args = parser.parse_args()
    rows = []
    for fps in [5, 10, 15, 20, 30, 60]:
        rows.append(benchmark(args.source, fps, 60))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, indent=2))
        print(rows[-1], flush=True)
