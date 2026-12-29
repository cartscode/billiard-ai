"""Kill the desk 20 times while shots are being confirmed. No confirmed shot may be lost.

    python -B qa/kill_check.py

A shot counts as confirmed once the desk has answered. Ending the program is not the same as a
power cut: that cannot be tested safely here. Everything runs in a temporary folder on 127.0.0.1.
"""

import json
import random
import sys
import tempfile
import threading
import time

from audit_checks import Checks

ROUNDS = 20


def main():
    random.seed(9)
    lost, damaged, bad_copies, total = 0, 0, 0, 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        desk = Checks(folder)
        desk.boot()
        desk.start(race_to=25, break_start=False)
        desk.halt()
        known = 0  # shots the desk has answered for
        for _ in range(ROUNDS):
            answered = [known]

            def operator():
                while True:
                    try:
                        code, _ = desk.act("shot", kind="Legal", pots=[])
                    except (OSError, ValueError, TypeError, KeyError):
                        return  # the desk is gone
                    if code != 200:
                        return
                    answered[0] += 1

            hand = threading.Thread(target=operator)
            hand.start()
            time.sleep(random.uniform(0.1, 1.0))
            desk.kill()
            hand.join()
            desk.boot()
            state = desk.state
            kept = len(state["match"]["shots"]) if state["match"] else 0
            total += answered[0] - known
            lost += max(0, answered[0] - kept)
            damaged += len(state["damaged"])
            for copy in desk.folder.glob("backups/*/*/*.json"):
                try:
                    json.loads(copy.read_text(encoding="utf8"))
                except ValueError:
                    bad_copies += 1
            known = kept
        desk.kill()
    print(f"{ROUNDS} forced kills, {total} confirmed shots: {lost} lost, {damaged} damaged matches, {bad_copies} damaged copies")
    return bool(lost or damaged or bad_copies or not total)


if __name__ == "__main__":
    sys.exit(main())
