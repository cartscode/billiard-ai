"""Ten seconds of pictures from a new source, turned into plain green, amber and red lines.

Red means the camera cannot be used for calls. Amber works, with the problem it names.
"""

from collections import Counter

import numpy as np

from desk_config import PRESETS, preset
from scripts.pace import LIMIT, NEEDED
from scripts.yellow_doubt import light

SECONDS, LONGEST, LOOKS = 10, 30, 8
# Measured on ten validation stills at size 960: balls found stayed at 68-69 of 71 with the picture
# shrunk to 960 wide or the table to 85%. At 640 wide, or a smaller table, the 1 and 9 got unclear.
WIDTH = 960
TABLE = 0.55  # distance between the end pockets, in picture widths. The training camera has 0.65
SPOTS = [(0.5, 0.5), (0.35, 0.4), (0.65, 0.4), (0.35, 0.6), (0.65, 0.6)]
LEVELS = ("green", "amber", "red")
LIGHT = {
    "dim": ("too dim", "Turn up the table lights or the camera's exposure."),
    "bright": ("too bright", "Lower the camera's exposure."),
    "colour": ("a different colour than the camera learned", "Set the camera's white balance by hand to match the table lights."),
}


class SetupCheck:
    def __init__(self, live, settings):
        self.live, self.settings = live, settings
        self.views, self.sides, self.light = Counter(), Counter(), Counter()
        self.pockets, self.busy = [], []
        self.size = self.first = self.last = None

    def picture(self, frame, count, t, view, side=None):
        """One picture arrived. count is its number in the source, so skipped ones are noticed."""
        self.size = frame.shape[1], frame.shape[0]
        self.first = self.first or (count, t)
        self.last = count, t
        self.views[view] += 1
        self.sides[side] += side is not None

    def look(self, frame, pockets, busy):
        """The detector looked at an overhead picture. busy: seconds of work it took."""
        self.pockets.append(pockets)
        self.busy.append(busy)
        w, h = self.size
        wrong = Counter(light(frame, x * w, y * h) for x, y in SPOTS)
        wrong.pop(None, None)
        self.light[wrong.most_common(1)[0][0] if wrong.total() >= 2 else None] += 1

    def done(self, t, clock):
        """t: seconds of the source. clock: seconds waited, longer when the computer is slow."""
        return t >= SECONDS or clock >= LONGEST or clock >= SECONDS and len(self.busy) >= LOOKS

    def report(self):
        lines = [self.view()]
        if self.busy:
            lines += [self.table(), self.picture_size(), self.rate(), self.light_level(), self.speed()]
        if self.sides.total():
            ok = self.sides["side"] >= self.sides.total() / 2
            lines.append(line("side", "Players camera", *(("green", "It shows the players") if ok else (
                "amber", "This does not look like a view from the end of the table",
                "Choose another camera for the players, or leave it out."))))
        level = max((x["level"] for x in lines), key=LEVELS.index)
        slow = self.busy and lines[5]["fix"]
        names = [p["name"] for p in PRESETS] + ["Manual"]
        now = preset(self.settings)
        offer = names[names.index(now) + 1] if now in names else "Light"
        return dict(level=level, lines=lines, offer=offer if slow else None)

    def view(self):
        seen, top = self.views.total(), self.views["top"]
        if not seen:
            return line("view", "Overhead view", "red", "No picture arrived", "Check the cable and that no other program is using this camera.")
        if not top:
            return line("view", "Overhead view", "red", "This does not look like the table from above, or the table is too small or too dark",
                        "Choose the overhead camera. The table should fill the picture.")
        if top < 0.9 * seen:
            return line("view", "Overhead view", "amber", f"The table is seen from above {top / seen:.0%} of the time",
                        "Use a camera that does not switch. Camera calls stop while another view is shown.")
        return line("view", "Overhead view", "green", "The table is seen from above")

    def table(self):
        name = "Table and pockets"
        whole = [sorted(p, key=lambda xy: xy[1]) for p in self.pockets if len(p) == 6]
        share = len(whole) / len(self.pockets)
        if share < 0.3:
            return line("table", name, "red", f"All six pockets are visible {share:.0%} of the time",
                        "Move the camera or zoom out until the whole table is in the picture.")
        mid = np.median(whole, axis=0)
        tilt = max(np.ptp(mid[:3, 1]), np.ptp(mid[3:, 1]))
        if tilt > 0.2:
            return line("table", name, "red", "The table is turned", "Turn the picture so the long side runs from left to right.")
        if tilt > 0.08:
            return line("table", name, "amber", "The table is a little crooked, so rail hits cannot be judged", "Straighten the camera.")
        if np.ptp(mid[:, 0]) < TABLE:
            return line("table", name, "amber", "The table is small in the picture", "Zoom in until the table almost fills the width.")
        if share < 0.8:
            return line("table", name, "amber", f"All six pockets are visible {share:.0%} of the time", "Check again with nobody leaning over the table.")
        return line("table", name, "green", "The whole table and all six pockets are visible")

    def picture_size(self):
        w, h = self.size
        text = f"{w} × {h} received"
        if abs(w / h - 16 / 9) > 0.1:
            return line("picture", "Picture size", "red", text + ", which is not widescreen", "Set the camera to 1920 × 1080.")
        if w < WIDTH:
            return line("picture", "Picture size", "amber", text + ". The 1 and 9 are hard to tell apart", "Set the camera to 1920 × 1080.")
        return line("picture", "Picture size", "green", text)

    def rate(self):
        seconds = self.last[1] - self.first[1]
        rate = (self.last[0] - self.first[0]) / seconds if seconds else 0
        text, fix = f"{rate:.0f} received a second", "Set the camera to 30 a second. In low light some cameras slow down by themselves."
        if rate < LIMIT:
            return line("rate", "Pictures a second", "red", text + f". At least {NEEDED} are needed", fix)
        if rate < 0.9 * min(10, self.settings["fps"]):
            return line("rate", "Pictures a second", "amber", text + ". Fast shots may be missed", fix)
        return line("rate", "Pictures a second", "green", text)

    def light_level(self):
        good = self.light[None]
        if good >= 0.7 * self.light.total():
            return line("light", "Light", "green", "Like the pictures the camera learned from")
        what, fix = LIGHT[max((k for k in self.light if k), key=self.light.get)]
        return line("light", "Light", "amber", f"The light is {what}. The desk will ask when it cannot tell the 1 from the 9", fix)

    def speed(self):
        speed = 1 / max(1e-3, float(np.median(self.busy)))
        text = "This computer can look " + (f"{speed:.1f}" if speed < 30 else "more than 30") + " times a second"
        if speed >= 1.25 * NEEDED:
            return line("speed", "Speed", "green", text)
        fix = "Choose a lighter setting, or close other programs."
        if speed >= LIMIT:
            return line("speed", "Speed", "amber", text + ", which leaves little room", fix)
        if not self.live:
            return line("speed", "Speed", "amber", text + ". The recording will play slowly. A live camera would be too fast for it", fix)
        return line("speed", "Speed", "red", text + f". At least {NEEDED} are needed", fix)


def line(key, name, level, text, fix=""):
    return dict(key=key, name=name, level=level, text=text, fix=fix)
