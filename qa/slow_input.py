"""What reaches the operator when the desk analyses fewer frames per second. Simulated input only.

python qa/slow_input.py     (needs no neural networks)
"""

import json
import random
import sys
import tempfile
import threading
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import matchdesk as desk
import simulation


class NoWait(threading.Event):
    def wait(self, timeout=None):
        return self.is_set()


desk.STORE, desk.stop = Path(tempfile.mkdtemp()), NoWait()
report = {}
for rate in (10, 5, 3, 2, 1):
    for scene in (simulation.CLEAN, simulation.DISPUTED):
        key = "%032x" % random.getrandbits(128)
        m = dict(key=key, date="2026-12-29 00:00", events=[], edits=[], phase="playing", settings=dict(desk.DEFAULTS),
                 break_start=scene == simulation.CLEAN, simulation=True,
                 players=[dict(name="A", id="1", kit="lime"), dict(name="B", id="2", kit="red")])
        source = simulation.Source(scene)
        source.fps = rate
        config = dict(live=False, start=0, sources=[scene], key=key, phase="playing", simulation=source,
                      settings=dict(desk.DEFAULTS), remaining=tuple(range(1, 10)), watched={})
        desk.active_config = config
        desk.persist(m)
        desk.stop.clear()
        desk.capture(config, key)
        m = desk.load(key)
        report.setdefault(f"{rate} frames/s", {})[scene] = dict(
            status=desk.session["status"], public_score="-".join(map(str, desk.score(m)["score"])),
            proposed_pots=[p.get("pots") for p in m.get("proposals", [])])
print(json.dumps(report, indent=1))
