"""Compare current detections with the shot ledger. This observer never awards a pot."""

from collections import deque

WINDOW = 0.8  # seconds of recent stationary evidence
MIN_SPAN = 0.4


class Inventory:
    def __init__(self):
        self.history = deque(maxlen=60)
        self.key = self.current = None

    def update(self, now, remaining, rack, moving=False):
        if not now or not now["ready"]:
            self.history.clear()
            self.current = None
            return
        t = now["t"]
        seen = frozenset(n for n, *_ in now["balls"] if n in range(10))
        pockets = now["pockets"]
        expected = frozenset(remaining) | {0}
        key = rack, expected
        history = self.history
        if self.key != key or (history and not 0 < t - history[-1][0] <= WINDOW):
            history.clear()
        self.key = key
        while history and t - history[0][0] > WINDOW:
            history.popleft()
        review = set(now.get("uncertain", []))
        if review & {1, 9}:
            review.update((1, 9))
        if moving or now["moving"] or pockets != 6:
            history.clear()
        else:
            history.append((t, seen, review))
        stable = len(history) >= 3 and t - history[0][0] >= MIN_SPAN
        missing, extra = set(), set()
        if stable:
            # Only flag an identity that was absent (or extra) throughout.
            missing = expected.difference(*(s | u for _, s, u in history))
            extra = set(seen) - expected
            for _, observed, unclear in history:
                extra.intersection_update(observed - unclear)
        self.current = dict(time=round(t, 2), visible=sorted(seen), pockets=pockets,
                            uncertain=sorted(review), stable=stable,
                            missing=sorted(missing), extra=sorted(extra))
