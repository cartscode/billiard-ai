"""Run identical simulated input through another version of the desk and through this one.

python qa/compare.py <folder of the version to test>

Nobody acts as operator, so any public score, pot or foul was decided by the camera alone.
"""

import importlib.util
import json
import random
import sys
import tempfile
import threading
import types
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def scene_module():
    spec = importlib.util.spec_from_file_location("simulation", HERE / "simulation.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["simulation"] = module
    spec.loader.exec_module(module)
    return module


def networks():
    """Import-only stand-ins, for computers where PyTorch cannot load. They never run a model."""
    torch, nn, functional, yolo = (types.ModuleType(n) for n in
                                   ("torch", "torch.nn", "torch.nn.functional", "ultralytics"))
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    torch.inference_mode = lambda *a: lambda f: f
    nn.Module, nn.functional, torch.nn, yolo.YOLO = object, functional, nn, lambda *a: None
    sys.modules.update({"torch": torch, "torch.nn": nn, "torch.nn.functional": functional, "ultralytics": yolo})


class NoWait(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


def main(root):
    simulation = scene_module()
    networks()
    sys.path.insert(0, str(root))
    import arena_capture
    import matchdesk as desk

    assert Path(desk.__file__).resolve().parent == root
    arena_capture.Jerseys = lambda *a: None
    arena_capture.classify = lambda *a: ([], None)
    desk.STORE = Path(tempfile.mkdtemp())
    desk.stop = NoWait()

    def match(**extra):
        key = "%032x" % random.getrandbits(128)
        m = dict(key=key, date="2026-12-29 00:00", events=[], edits=[], phase="playing", settings=dict(desk.DEFAULTS),
                 players=[dict(name="A", id="1", kit="lime"), dict(name="B", id="2", kit="red")], **extra)
        desk.active_config = dict(key=key)
        desk.persist(m)
        return key

    def result(key):
        m = desk.load(key)
        s = desk.score(m)
        done = [r for r in s["shots"] if r["result"] != "Unconfirmed"]
        waiting = [p for p in m.get("proposals", []) if not p.get("pending")]
        return dict(
            public_score="-".join(map(str, s["score"])),
            public_shots=len(done),
            public_pots=sorted(int(b) for r in done for b in r["balls"].split(", ") if b),
            public_fouls=[r["foul"] for r in done if r["foul"]],
            waiting_shots=len(waiting),
            waiting_pots=[n for p in waiting for n in p["pots"]],
        )

    report = {}
    for name in simulation.SCENES:
        key = match(break_start=name == simulation.CLEAN)
        source = simulation.Source(name)
        arena_capture.Detector = lambda *a, **k: source
        arena_capture.Clip = lambda *a: source
        config = dict(live=False, start=0, sources=[name], key=key, phase="playing",
                      settings=dict(desk.DEFAULTS, replay="off"), remaining=tuple(range(1, 10)), watched={})
        desk.active_config = config
        desk.stop.clear()
        sys.stderr, keep = open(tempfile.mktemp(), "w"), sys.stderr
        desk.capture(config, key)
        sys.stderr = keep
        report[name] = result(key)

    def events(name, shots, **extra):
        key = match(**extra)
        for i, shot in enumerate(shots):
            for e in (dict(pending=True), dict(kind="Auto", estimated=True, rails=None, **shot)):
                m = desk.load(key)
                m["phase"] = "playing"
                desk.camera_event(m, dict(e, capture_id=f"c{i}", time=i, source="Camera"))
        report[name] = result(key)

    events("Audit probe P1: uncertain 9", [dict(pots=[9], first=None)])
    events("Audit probe P3: three guessed fouls", [dict(pots=[], first=5, player=0)] * 3, break_start=False)
    events("Audit probe P4: thirteen uncertain nines", [dict(pots=[9], first=1)] * 13)
    print(json.dumps(report, indent=1))


main(Path(sys.argv[1]).resolve())
