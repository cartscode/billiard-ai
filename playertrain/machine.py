"""Looks at this computer: can it train, and with which settings?"""

import importlib.util
import os
import platform
import shutil
import sys
from pathlib import Path

from playertrain.store import ROOT

SIZE = 640  # the shot logger looks at pictures in this size, so the model must learn in it
NEEDED = ("models/arena-stance.pt", "models/arena-stance-side.pt", "yolo26n.pt")


def quiet():
    """No downloads, installs or usage reports by ultralytics. Must run before it is imported."""
    os.environ.update(YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false")
    os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / ".local"))


def look(folder):
    """Every fact, or None where it cannot be found out."""
    found = dict(python=platform.python_version(), torch=None, ultralytics=None, cuda=False, gpu=None, vram=None, ram=None, problem="", missing=False)
    quiet()
    try:
        import torch

        found["torch"] = torch.__version__
        if torch.cuda.is_available():
            free, total = torch.cuda.mem_get_info()
            found.update(cuda=True, gpu=torch.cuda.get_device_name(0), vram=round(total / 2**30, 1), vram_free=round(free / 2**30, 1))
    except Exception as exc:  # a broken install must not stop the check
        found["missing"] = isinstance(exc, ModuleNotFoundError)
        found["problem"] = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
    try:
        from importlib.metadata import version

        found["ultralytics"] = version("ultralytics")
    except Exception:
        pass
    try:
        import psutil

        found["ram"] = round(psutil.virtual_memory().total / 2**30, 1)
    except Exception:
        pass
    place = next(p for p in (Path(folder), *Path(folder).parents) if p.exists())
    found["disk"] = round(shutil.disk_usage(place).free / 2**30, 1)
    return found


def suggest(vram):
    """Settings that leave room for the desktop and other programs. The posture model is small (2.5 million weights)."""
    batch = 2 if vram is None or vram < 3.5 else 4 if vram < 5.5 else 8 if vram < 10 else 16
    return dict(batch=batch, size=SIZE, epochs=40 if vram else 10, device=0 if vram else "cpu")


def doctor(folder):
    """Print what was found. True when training is possible."""
    m = look(folder)
    show = lambda name, value: print(f"{name:<12} {'not found' if value is None else value}")
    show("Python", m["python"])
    show("PyTorch", m["torch"])
    show("Ultralytics", m["ultralytics"])
    show("CUDA", "yes" if m["cuda"] else "no")
    show("GPU", m["gpu"] and f"{m['gpu']}, {m['vram']} GB ({m['vram_free']} GB free)")
    show("Memory", m["ram"] and f"{m['ram']} GB")
    show("Free disk", f"{m['disk']} GB at {folder}")
    stop = []
    if sys.version_info < (3, 11):
        stop.append("Python is too old. Use Python 3.12.")
    if not m["torch"]:
        stop.append("PyTorch is not installed." if m["missing"] else f"PyTorch does not start: {m['problem']}")
    if not m["ultralytics"]:
        stop.append("Ultralytics is not installed.")
    stop += [f"{name} is not installed." for name, module in (("OpenCV", "cv2"), ("Flask", "flask")) if not importlib.util.find_spec(module)]
    stop += [f"{name} is missing." for name in NEEDED if not (ROOT / name).is_file()]
    if m["disk"] < 5:
        stop.append("Less than 5 GB of disk space is free.")
    s = suggest(m["vram"])
    print(f"\nSuggested    batch {s['batch']}, size {s['size']}, at most {s['epochs']} epochs, on {'the GPU' if m['vram'] else 'the processor'}")
    if m["ram"] and m["ram"] < 12:
        print("Note         little memory: close other programs first")
    if m["vram"] and m["vram_free"] < m["vram"] / 2:
        print("Note         another program uses much of the GPU: close it before training")
    if stop:
        print("\nNOT READY\n  " + "\n  ".join(stop) + "\n  setup_training.bat shows the commands that fix missing programs.")
    elif not m["vram"]:
        print("\nREADY, BUT SLOW: no usable NVIDIA GPU. Labels, versions and score work normally; training can take many hours.")
    else:
        print("\nREADY")
    return not stop
