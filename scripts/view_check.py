"""View checks for the two fixed Sharks camera framings, including hard cuts."""

import cv2
import numpy as np


def view(frame):
    # Compare the central cloth with the left and right thirds. On the top
    # camera these patches are all felt. From the end rail the outer ones
    # are predominantly floor. Reject dark, blank or ambiguous frames.
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
    v = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(float)
    center = np.median(v[30:61, 63:97])
    outer = np.median(np.concatenate((v[31:59, :14], v[31:59, -14:])))
    if center < 55 or center - outer < 18:
        return "unknown"
    wings = [np.median(v[31:59, x : x + 12]) / center for x in (35, 113)]
    if min(wings) > 0.72 and max(wings) < 1.35:
        return "top"
    if max(wings) < 0.70:
        return "side"
    return "unknown"


class ViewGate:
    """Never carry ball positions across a change of view or a stalled stream."""

    def __init__(self):
        self.last = None
        self.count = 0
        self.time = None

    def step(self, label, seconds):
        reset = self.last != label or self.time is None or seconds - self.time > 0.55
        self.count = 1 if reset else self.count + 1
        self.last, self.time = label, seconds
        return reset, self.count >= 3 and label == "top"
