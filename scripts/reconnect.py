"""Bring a lost live camera back, and make sure it still shows the same table.

After a cable is plugged back in, Windows may give the number of this camera to another one.
"""

import math

GONE_S = 3.0  # no new picture for this long: treat the camera as lost, even without an error
RETRY_S = 2.0  # wait between two attempts to open it
OPEN_S = 15.0  # an attempt that brings no picture for this long is given up
SAME = 0.02  # a pocket may sit this far from where it was, in frame widths
LOOKS_SAME, LOOKS_DIFFERENT = 3, 10  # looks in a row before deciding


class Connection:
    """Watches live feeds. reopen(index) makes a new camera, or is None for a feed that is sent to us."""

    def __init__(self, feeds, reopen, now):
        self.feeds, self.reopen = feeds, reopen
        self.tried = [now] * len(feeds)

    def missing(self, now):
        """Feeds without a recent picture."""
        return [
            k for k, f in enumerate(self.feeds)
            if f.failed or not f.last or now - f.last[1] > GONE_S
        ]

    def retry(self, now):
        """Open the missing cameras again, not too often. Returns the ones that were replaced."""
        again = []
        for k in self.missing(now) if self.reopen else []:
            opening = not self.feeds[k].failed and not self.feeds[k].last
            if now - self.tried[k] >= (OPEN_S if opening else RETRY_S):
                self.feeds[k].close()
                self.feeds[k] = self.reopen(k)
                self.tried[k] = now
                again.append(k)
        return again


class SameTable:
    """Compares the pockets seen now with the pockets known before the camera was lost."""

    def __init__(self, known):
        self.known, self.same, self.different = list(known), 0, 0

    def look(self, pockets):
        """True: the same view. False: another view. None: cannot tell yet."""
        if not self.known:  # it was lost before the pockets were learned
            agree, other = len(pockets) == 6, False
        else:
            found = sum(any(math.dist(k, p) <= SAME for p in pockets) for k in self.known)
            agree, other = found >= 4, len(pockets) >= 4 and found < 4
        self.same = self.same + 1 if agree else 0
        self.different = self.different + 1 if other else 0
        if self.same >= LOOKS_SAME:
            return True
        return False if self.different >= LOOKS_DIFFERENT else None
