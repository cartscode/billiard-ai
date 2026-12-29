"""Watch how often the table is really looked at. Too few looks miss shots without a trace."""

from collections import deque

NEEDED = 5  # looks a second. On the one real break tested, 3 a second missed it 2 times in 5.
WINDOW = 3.0  # seconds
# A camera set to 5 a second delivers slightly less. 3.75 a second still found every test shot.
LIMIT = 0.9 * NEEDED


class Pace:
    def __init__(self):
        self.times, self.since, self.rate, self.slow = deque(), None, None, False

    def cut(self):
        """The overhead view went away or came back. Time spent on another view is not a stall."""
        self.times.clear()
        self.since = None

    def look(self, t):
        """Count one look at time t. Returns True while there are too few to trust."""
        self.since = t if self.since is None else self.since
        self.times.append(t)
        while t - self.times[0] >= WINDOW - 1e-6:
            self.times.popleft()
        if t - self.since >= WINDOW:
            self.rate = len(self.times) / WINDOW
            self.slow = self.rate < LIMIT
        return self.slow
