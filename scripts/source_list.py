"""One small picture from every source, so an operator chooses by looking, not by number."""

import time

import cv2

import simulation

LAST, MISSES = 10, 3  # camera numbers to try, and how many empty ones in a row end the search
ONLINE = 0x1000 | 0x400000  # Windows marks for a file whose content is only in the cloud


def item(id, frame=None, problem=""):
    small = None if frame is None else cv2.resize(frame, (480, round(480 * frame.shape[0] / frame.shape[1])))
    return dict(
        id=id,
        width=None if frame is None else frame.shape[1],
        height=None if frame is None else frame.shape[0],
        problem=problem,
        jpeg=None if small is None else cv2.imencode(".jpg", small)[1].tobytes(),
    )


def cameras(patience=2.0):
    """Open each camera for a moment. One that another program holds may not answer."""
    misses = 0
    for n in range(LAST):
        cap = cv2.VideoCapture(n, cv2.CAP_ANY)  # the same way arena_capture opens it
        try:
            if not cap.isOpened():
                misses += 1
                if misses == MISSES:
                    return
                continue
            misses = 0
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
            frame, end, good = None, time.monotonic() + patience, 0
            while time.monotonic() < end and good < 10:  # the first pictures are often dark
                ok, now = cap.read()
                if ok and now is not None:
                    frame, good = now, good + 1
                else:
                    time.sleep(0.02)
            yield item(str(n), frame, "" if good else "This camera sends no picture. Another program may be using it.")
        finally:
            cap.release()


def only_online(path):
    return bool(getattr(path.stat(), "st_file_attributes", 0) & ONLINE)


def recordings(folder, names):
    for name in names:
        if only_online(folder / name):
            yield item(name, problem="This recording is only online. Download it first.")
            continue
        cap = cv2.VideoCapture(str(folder / name))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, cap.get(cv2.CAP_PROP_FRAME_COUNT) // 10)
            ok, frame = cap.read()
            yield item(name, frame if ok else None, "" if ok else "This recording cannot be read.")
        finally:
            cap.release()


def simulated():
    for name in simulation.SCENES:
        yield item(name, simulation.Source(name, 1).picture())
