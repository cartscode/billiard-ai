"""Notice when a ball that was called potted is still lying on the table."""

LOOKS = 10  # about one second of clear views at the default detection rate
OUT, CLEARLY_OUT = 0.65, 1.0  # squared pocket depth, see ShotTracker._pocket_depth


class PotWatch:
    def __init__(self):
        self.looks, self.told = {}, set()

    def update(self, dets, watched, tracker, t, settled=()):
        """watched maps ball numbers to the time their watch ends, or None. Returns new finds.

        settled: balls seen on the edge of a pocket that the operator already said are down.
        """
        settled = {f"{n}_ball" for n in settled}
        watched = {n for n, end in (watched or {}).items() if end is None or t < end}
        # A potted ball often stays visible inside its pocket. That is not a find.
        out = {
            d["class"]
            for d in dets
            if tracker._pocket_depth(tracker._center(d["bbox"]))[0]
            > (CLEARLY_OUT if d["class"] in settled else OUT)
        }
        self.told &= watched
        self.looks = {
            n: self.looks.get(n, 0) + 1 if f"{n}_ball" in out else max(0, self.looks.get(n, 0) - 1)
            for n in watched
        }
        found = [n for n in sorted(watched - self.told) if self.looks[n] >= LOOKS]
        self.told.update(found)
        return found
