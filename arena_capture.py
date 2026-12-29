"""Capture worker. All callbacks stay local to this Flask process."""

import time
import uuid
from collections import deque

import cv2
import numpy as np
from ultralytics import YOLO

from desk_config import DEFAULTS
from sba_policy import direct_contact
from scripts.arena_live import Camera, Clip, usable
from scripts.detector import Detector
from scripts.fit_jerseys import KITS, MODEL, Jerseys, features
from scripts.player_tracks import PlayerTracks, overlap, suggest
from scripts.rack_watch import RackWatch
from scripts.shot_tracker import ShotTracker
from scripts.view_check import ViewGate
from scripts.view_check import view as camera_view


def active_detections(tracker, dets, remaining):
    """The referee owns the table inventory, including undo and respotted nines."""
    if remaining is None:
        return dets
    removed = {f"{n}_ball" for n in range(1, 10) if n not in remaining}
    if not removed:
        return dets
    for name in removed:
        tracker.tracks.pop(name, None)
        tracker.rest.pop(name, None)
        if tracker.shot:
            tracker.shot["paths"].pop(name, None)
            tracker.shot["before"].pop(name, None)
    return [d for d in dets if d["class"] not in removed]


class StreamTracker(ShotTracker):
    def save(self):
        pass  # The referee ledger owns persistence.


LIVE_COLORS = (
    "unknown",
    "blue",
    "gray",
    "black",
    "white",
    "red",
    "orange",
    "yellow",
    "lime",
    "green",
    "purple",
    "pink",
)


def shirt(frame, box):
    l, u, x, y = box
    patch = cv2.resize(frame[u:y, l:x], (50, 80))[19:41, 14:36]
    h, s, v = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV))
    mid = float(np.median(v))
    mask = (s > 48) & (v > 32)
    if mid < 20:
        return "unknown"
    if mask.mean() < 0.35:
        return "black" if mid < 52 else "gray" if mid < 165 else "white"
    bands = np.digitize(h[mask], [9, 20, 33, 48, 85, 128, 150, 172])
    return (
        "red",
        "orange",
        "yellow",
        "lime",
        "green",
        "blue",
        "purple",
        "pink",
        "red",
    )[np.bincount(bands).argmax()]


def classify(frame, net, head, tracks, t, device, general=None, tuning=DEFAULTS):
    r = net.predict(frame, device=device, verbose=False, imgsz=640)[0]
    boxes = []
    for l, u, x, y, conf, k in r.boxes.data.tolist():
        box = list(map(round, (l, u, x, y)))
        if int(k) == 2 or x - l < 10 or y - u < 20:
            continue
        votes = head.predict(features(frame, box)).tolist() if head else [1.0, 0.0, 0.0]
        boxes.append(dict(box=box, kit_scores=votes, aim=conf if int(k) == 1 else 0.0))
    if general:
        detections = general.predict(
            frame, classes=[0], device=device, conf=0.4, verbose=False, imgsz=640
        )[0]
        for coords in detections.boxes.xyxy.tolist():
            box = list(map(round, coords))
            if box[2] - box[0] < 12 or box[3] - box[1] < 22:
                continue
            if all(overlap(box, p["box"])[1] < 0.55 for p in boxes):
                boxes.append(dict(box=box, aim=0.0))
        for item in boxes:
            color = shirt(frame, item["box"])
            item["kit_scores"] = [float(color == k) for k in LIVE_COLORS]
        people = tracks.update(boxes, t)
        candidates = []
        for item in people:
            votes = item["kit_scores"]
            item["kit"] = (
                LIVE_COLORS[votes.index(max(votes))]
                if max(votes) >= tuning["jersey"]
                else "unknown"
            )
            if (
                item["kit"] != "unknown"
                and item["samples"] >= 2
                and item["aim"] > tuning["stance"]
            ):
                candidates.append(item["kit"])
        return people, candidates[0] if len(candidates) == 1 and sum(
            p["kit"] == candidates[0] for p in people
        ) == 1 else None
    people, aim = suggest(tracks.update(boxes, t), tuning["jersey"], tuning["stance"])
    return people, aim


def rail_hits(shot, pockets, frames=()):
    # Only use six well-aligned pockets on an overhead view. Missing bounces
    # are inconclusive at 10 Hz and never prove a foul.
    if len(pockets) != 6:
        return None
    a = np.array(pockets)
    a[:, 1] /= 9 / 16
    if any(np.ptp(row) > 0.045 for row in np.sort(a[:, 1]).reshape(2, 3)):
        return None
    lo, hi = a.min(0), a.max(0)
    if min(hi - lo) < 0.25:
        return None
    times = [
        path[0][0] for n, path in shot["paths"].items() if n != "cue_ball" and path
    ]
    if not times:
        return None
    hits = set()
    for name, path in shot["paths"].items():
        if name == "cue_ball" and shot["is_break"]:
            continue
        for j in range(1, len(path) - 1):
            if path[j][0] < min(times):
                continue
            for axis in (0, 1):
                x, y, z = [pt[axis + 1] for pt in path[j - 1 : j + 2]]
                if (
                    min(abs(y - lo[axis]), abs(y - hi[axis])) < 0.045
                    and (x - y) * (z - y) > 0.00009
                ):
                    hits.add(name)
    # A negative ruling requires continuous tracks on an overhead table.
    # Reject gaps, fast jumps and unresolved approaches close to a rail.
    if not hits or shot["is_break"] and len(hits) < 4:
        contact = min(times)
        span = [(t, xy) for t, xy in frames if t >= contact - 0.12]
        expected = set(shot["before"])
        if len(span) < 4 or "cue_ball" not in expected or not shot["first_moved"]:
            return None
        if shot["is_break"] and len(expected) != 10:
            return None
        if any(set(xy) != expected for _, xy in span):
            return None
        for (t0, a0), (t1, a1) in zip(span, span[1:]):
            if t1 - t0 > 0.16:
                return None
            for n in expected:
                if n in hits or (shot["is_break"] and n == "cue_ball"):
                    continue
                pt = np.asarray(a1[n])
                if np.linalg.norm(pt - a0[n]) > 0.09:
                    return None
                if min((pt - lo).min(), (hi - pt).min()) < 0.065:
                    return None
    return len(hits)


def run(config, stop, publish, record, scan=False):
    live = config["live"]
    feeds = []
    diagnostic = config.get("diagnostic", False)
    tuning = config.get("settings", DEFAULTS)
    switching = (
        diagnostic
        or tuning["angles"] == "switched"
        or ("receiver" in config and tuning["angles"] == "auto")
    )

    def new_tracker():
        tracker = StreamTracker(
            conf=tuning["confidence"],
            **{
                k: tuning[k]
                for k in (
                    "move_speed",
                    "still_speed",
                    "start_frames",
                    "window_s",
                    "settle_s",
                    "gone_s",
                    "gone_frames",
                    "pocket_radius",
                )
            },
        )
        tracker.strict = config.get("strict", False)
        if config.get("calibration"):
            tracker.pockets = [tuple(point) for point in config["calibration"]]
            tracker.pocket_samples = [p for p in tracker.pockets for _ in range(30)]
        return tracker

    recent_frames = deque(maxlen=90)
    samples = deque(maxlen=20)
    confidence = []
    clip_times = []
    clip = None
    gate = ViewGate()
    rack_watch = RackWatch()
    labels = config.get("labels", {})
    phase = config.get("phase", "playing")
    config["phase"] = phase

    def rack_event(event, t):
        nonlocal phase
        if event == "preparing" and phase in ("waiting", "break"):
            phase = "preparing"
        elif event == "lifted" and phase == "preparing":
            phase = "playing"
        else:
            return
        config["phase"] = phase
        if "rack_event" in config:
            config["rack_event"](event, t + config["start"], rack_watch.colors(t))

    interrupted = 0
    counts = {
        "top": 0,
        "side": 0,
        "unknown": 0,
        "analyzed": 0,
        "six_pockets": 0,
        "cue": 0,
        "shots": 0,
    }
    device = {"cpu": "cpu", "auto": None, "cuda": 0}[tuning["device"]]
    model = (
        None if scan else Detector(weights="models/" + tuning["model"], device=device)
    )
    if model and tuning["size"] != "dual":
        model.sizes = (int(tuning["size"]),)
    device = model.device if model else ("cpu" if device is None else device)
    stance = YOLO(str(MODEL.with_name("arena-stance.pt")))
    head = Jerseys() if MODEL.exists() else None
    general = YOLO(str(MODEL.parents[1] / "yolo26n.pt")) if live else None
    tracks = PlayerTracks()
    history = deque()
    tracker = new_tracker()
    trace = []
    try:
        for src in config["sources"]:
            feeds.append(
                config["receiver"]
                if src == "vdo"
                else Camera(int(src), cv2.CAP_ANY)
                if live
                else Clip(src, config["start"])
            )
        start = time.monotonic()
        prev = [-1] * len(feeds)
        last = start
        fps = tuning["fps"] if live else min(tuning["fps"], *[f.fps for f in feeds])
        i = 0
        persons = []
        aim = None
        shooter = None
        duration = None
        timing = deque(maxlen=90)
        inferred = tracked = 0
        fallback = False
        lost = set()
        degraded = False
        while not stop.is_set():
            if live:
                now = time.monotonic()
                pair = [f.last for f in feeds]
                if (
                    len(pair) == 2
                    and pair[0]
                    and (
                        feeds[1].failed
                        or (
                            (fallback or now - last > 0.5)
                            and not usable(pair, prev, now, 0.15)
                        )
                    )
                ):
                    pair = pair[:1]
                if any(f.failed for f in feeds[: len(pair)]):
                    raise ValueError("Camera unavailable")
                if (
                    not all(pair)
                    or (len(pair) == 2 and not usable(pair, prev, now, 0.15))
                    or pair[0][0] == prev[0]
                ):
                    if "receiver" in config and now - last > 25:
                        raise ValueError(
                            "No VDO.Ninja frames. Check the publisher and keep the dashboard open"
                        )
                    if "receiver" not in config and now - last > 10:
                        raise ValueError("No synchronized frames")
                    stop.wait(0.02)
                    continue
                last = now
                prev[: len(pair)] = [p[0] for p in pair]
                t = now - start
            else:
                t = i / fps
                pair = [feeds[0].sample(t)]
                if len(feeds) == 2 and not fallback:
                    try:
                        pair.append(feeds[1].sample(t))
                    except (EOFError, OSError):
                        pass
            if fallback != (len(pair) < len(feeds)):
                history.clear()
                tracks = PlayerTracks()
                persons = []
                aim = None
            fallback = len(pair) < len(feeds)
            degraded |= fallback
            frame = pair[0][2]
            angle = pair[-1][2]
            i += 1
            label = camera_view(frame) if switching else None
            ready = True
            if switching:
                counts[label] += 1
                reset, ready = gate.step(label, t)
                if reset:
                    clip = None
                    interrupted += int(bool(tracker.shot))
                    tracker = new_tracker()
                    trace = []
                    tracks = PlayerTracks()
                    persons = []
                    aim = None
                    # Retain recent side-view aiming votes only across a direct cut.
                    if label != "top":
                        history.clear()
            if (not switching or label == "side" or len(pair) > 1) and (
                scan or i % 2 or live
            ):
                persons, aim = classify(
                    angle, stance, head, tracks, t, device, general, tuning
                )
                history.append((t, aim))
                while history and t - history[0][0] > 3:
                    history.popleft()
            if config["phase"] != phase:
                phase = config["phase"]
                tracker = new_tracker()
                trace = []
                rack_watch = RackWatch()
            if phase in ("waiting", "preparing", "break"):
                rack_watch.observe(persons, t)
            flags = dict(labels)
            clean = flags.get("clean", False)
            overlay = angle.copy()
            crops = {}
            for person in persons:
                l, u, x, y = person["box"]
                kit = person["kit"]
                if kit in (LIVE_COLORS[1:] if live else KITS[1:]) and person[
                    "samples"
                ] >= (4 if live else 2):
                    crops[kit] = cv2.imencode(
                        ".jpg", cv2.resize(angle[u:y, l:x], (120, 160))
                    )[1].tobytes()
                if clean or not flags.get("players", True):
                    continue
                color = (80, 240, 170) if kit == aim else (200, 175, 100)
                cv2.rectangle(overlay, (l, u), (x, y), color, 3)
                cv2.putText(
                    overlay,
                    f"{kit} #{person['track']}"
                    + (" aiming" if kit == aim else "")
                    + (
                        f" {max(person['kit_scores']):.0%}"
                        if flags.get("confidence")
                        else ""
                    ),
                    (l, max(22, u - 6)),
                    0,
                    0.8,
                    color,
                    2,
                )
            if not scan and ready:
                r = model.predict(frame)
                inferred += 1
                dets = [
                    dict(bbox=b, conf=c, **{"class": model.names[int(k)]})
                    for b, c, k in zip(
                        r.boxes.xyxyn.tolist(),
                        r.boxes.conf.tolist(),
                        r.boxes.cls.tolist(),
                    )
                ]
                if ready:
                    counts["analyzed"] += 1
                    names = [d["class"] for d in dets]
                    counts["six_pockets"] += int(names.count("pocket") == 6)
                    counts["cue"] += int("cue_ball" in names)
                    counts["balls"] = sum(n[0].isdigit() for n in names)
                    counts["pockets"] = names.count("pocket")
                    if diagnostic and counts["pockets"] == 6:
                        pts = [
                            [(a + c) / 2, (b + d) / 2 * 9 / 16]
                            for a, b, c, d in (
                                obj["bbox"] for obj in dets if obj["class"] == "pocket"
                            )
                        ]
                        pts.sort(key=lambda p: (p[1] > 0.28, p[0]))
                        if all(
                            pts[i + 3][1] - pts[i][1] > 0.2 for i in range(3)
                        ) and all(
                            pts[i + 1][0] - pts[i][0] > 0.12 for i in (0, 1, 3, 4)
                        ):
                            samples.append(pts)
                        if (
                            len(samples) >= 3
                            and np.max(np.std(samples, axis=0)) < 0.025
                        ):
                            counts["calibration"] = (
                                np.median(samples, axis=0).round(5).tolist()
                            )
                if phase != "playing":
                    if camera_view(frame) == "top":
                        event = rack_watch.update(frame, dets, t)
                        if event:
                            rack_event(event, t)
                    if phase == "playing":
                        tracker = new_tracker()
                        history.clear()
                        trace = []
                dets = active_detections(tracker, dets, config.get("remaining"))
                events = tracker.update(dets, t) if phase == "playing" else []
                tracked += int(phase == "playing")
                if tracker.shot:
                    trace.append((t, tracker._telemetry()))
                if tracker.shot:
                    confidence.extend(
                        float(obj["conf"]) for obj in dets if obj["class"] != "pocket"
                    )
                if (
                    (tracker.shot or events)
                    and clip
                    and (
                        not clip_times or t + config["start"] - clip_times[-1] >= 0.115
                    )
                    and len(clip_times) < 180
                ):
                    file = config["media_root"] / clip / f"{len(clip_times)}.jpg"
                    try:
                        file.write_bytes(
                            cv2.imencode(
                                ".jpg",
                                cv2.resize(frame, (768, 432))
                                if len(pair) == 1
                                else np.hstack(
                                    [cv2.resize(f[2], (768, 432)) for f in pair]
                                ),
                                [cv2.IMWRITE_JPEG_QUALITY, 78],
                            )[1].tobytes()
                        )
                        clip_times.append(round(t + config["start"], 3))
                    except OSError:
                        clip = None
                for event in events:
                    if event["type"] == "ball_lost":
                        lost.add(event["ball"])
                    if event["type"] == "shot_start":
                        degraded = fallback
                        lost.clear()
                        trace = [(t, tracker._telemetry())]
                        votes = [k for ts, k in history if t - ts <= 1.6 and k]
                        shooter = (
                            votes[-1]
                            if len(votes) >= 2 and len(set(votes)) == 1
                            else None
                        )
                        duration = (
                            round(t - min(ts for ts, k in history if k == shooter), 2)
                            if shooter
                            else None
                        )
                        capture_id = uuid.uuid4().hex
                        confidence = []
                        clip = (
                            capture_id
                            if tuning["replay"] == "on" and config.get("media_root")
                            else None
                        )
                        clip_times = []
                        if clip:
                            try:
                                (config["media_root"] / clip).mkdir(
                                    parents=True, exist_ok=True
                                )
                            except OSError:
                                clip = None
                        record(
                            dict(
                                pending=True,
                                capture_id=capture_id,
                                time=round(tracker.shot["start"] + config["start"], 2),
                                kit=shooter,
                                aim=duration,
                                source="Camera",
                            )
                        )
                    if event["type"] == "pocket_entry":
                        record(
                            dict(
                                capture_id=capture_id,
                                entry=event["ball"],
                                pocket=event["pocket"],
                                time=round(event["t"] + config["start"], 2),
                            )
                        )
                    if event["type"] == "shot_end":
                        counts["shots"] += 1
                        s = tracker.shots[-1]
                        verified_contact = bool(
                            config.get("lowest_first")
                            and direct_contact(s, trace, config.get("remaining"))
                        )
                        verified_entries = all(
                            name in s.get("crossed", []) and t - ts >= tuning["gone_s"]
                            for name, (_, ts) in s["entries"].items()
                        )
                        record(
                            dict(
                                duration=round(s["end"] - s["start"], 2),
                                confidence=round(100 * float(np.mean(confidence)), 1)
                                if confidence
                                else None,
                                paths={k: v[:150] for k, v in s["paths"].items() if v},
                                clip=clip if clip_times else None,
                                clip_times=clip_times,
                                capture_id=capture_id,
                                time=round(s["start"] + config["start"], 2),
                                kind="Auto",
                                source="Camera",
                                pots=[p["ball"] for p in s["potted"]],
                                pocket_entries={
                                    name: [location, round(ts + config["start"], 2)]
                                    for name, (location, ts) in s["entries"].items()
                                },
                                scratch=s["scratch"],
                                lost=sorted(lost),
                                rebound=s.get("rebound", []),
                                cue_safe="cue_ball" in s["after"] and not s["scratch"],
                                fallback=degraded,
                                first=s["first_moved"] or None,
                                contact_verified=verified_contact,
                                verified_entries=verified_entries,
                                estimated=bool(s["first_moved"])
                                and not verified_contact,
                                rails=rail_hits(s, tracker.pockets, trace),
                                seconds=s["time_before_s"],
                                aim=duration,
                                kit=shooter,
                            )
                        )
                        # Apply the updated inventory to the same frame that ends the shot.
                        dets = active_detections(tracker, dets, config.get("remaining"))
                        tracker.rack["potted"] = []
                        history.clear()
                        clip = None
                dets = [obj for obj in dets if obj["class"] not in tracker.inside]
                main = overlay if len(pair) == 1 else frame.copy()
                if not clean:
                    h, w = main.shape[:2]
                    if flags.get("paths") and tracker.shot:
                        for n, points in tracker.shot["paths"].items():
                            if n in tracker.inside:
                                continue
                            path = np.int32([(x * w, y * h) for _, x, y in points])
                            if len(path) > 1:
                                cv2.polylines(
                                    main, [path], False, (102, 230, 244), 2, cv2.LINE_AA
                                )
                    for obj in dets:
                        pocket = obj["class"] == "pocket"
                        if not flags.get("pockets" if pocket else "balls", True):
                            continue
                        a, b, c, d = np.int32(np.array(obj["bbox"]) * [w, h, w, h])
                        ink = (236, 191, 60) if pocket else (111, 242, 153)
                        cv2.rectangle(main, (a, b), (c, d), ink, 2)
                        text = obj["class"] + (
                            f" {obj['conf']:.0%}" if flags.get("confidence") else ""
                        )
                        cv2.putText(
                            main,
                            text,
                            (a, max(18, b - 4)),
                            0,
                            max(0.42, w / 2800),
                            ink,
                            2,
                            cv2.LINE_AA,
                        )
                view = cv2.resize(main, (960, 540))
                if len(pair) > 1:
                    view = np.hstack([view, cv2.resize(overlay, (960, 540))])
            else:
                view = cv2.resize(overlay, (960, 540))
            recent_frames.append(time.monotonic())
            measured = (len(recent_frames) - 1) / max(
                0.001, recent_frames[-1] - recent_frames[0]
            )
            timing.append((time.monotonic(), pair[0][0], inferred, tracked))
            elapsed = max(0.001, timing[-1][0] - timing[0][0])
            capture, inference, tracking = [
                round((timing[-1][k] - timing[0][k]) / elapsed, 1) for k in (1, 2, 3)
            ]
            config["metrics"] = dict(
                counts,
                capture_fps=capture if live else round(feeds[0].fps, 2),
                inference_fps=inference,
                tracking_fps=tracking,
                fallback=fallback,
                model=tuning["model"],
                skew_ms=round(abs(pair[0][1] - pair[1][1]) * 1000)
                if len(pair) == 2
                else None,
                view=label or "fixed",
                interrupted=interrupted,
                frames=i,
                ready=ready,
                fps=round(measured, 1),
                target=fps,
                device="CPU" if device == "cpu" else "GPU " + str(device),
            )
            publish(
                cv2.imencode(".jpg", view)[1].tobytes(),
                crops,
                aim,
                round(t + config["start"], 1),
                bool(tracker.shot),
            )
            if (scan and i >= 35) or (diagnostic and i >= 100):
                return
            if live and len(timing) >= 20 and i % 15 == 0:
                fps = min(tuning["fps"], max(5, round(measured * 1.12)))
            deadline = (now + 1 / fps) if live else (start + i / fps)
            stop.wait(max(0, deadline - time.monotonic()))
    finally:
        for f in feeds:
            f.close()
