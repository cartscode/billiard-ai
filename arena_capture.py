"""Capture worker. All callbacks stay local to this Flask process."""

import time
import uuid
from collections import deque

import cv2
import numpy as np

from desk_config import DEFAULTS
from scripts.arena_live import Camera, Clip, usable
from scripts.first_contact import ball_size, first_contact
from scripts.fit_jerseys import KITS, MODEL, Jerseys, features
from scripts.pace import Pace
from scripts.player_tracks import PlayerTracks, overlap, suggest
from scripts.pot_watch import PotWatch
from scripts.rack_watch import RackWatch
from scripts.reconnect import Connection, SameTable
from scripts.setup_check import SetupCheck
from scripts.shot_tracker import ShotTracker
from scripts.view_check import ViewGate
from scripts.view_check import view as camera_view
from scripts.yellow_doubt import Doubt, resolve_by_ledger

NUMBER = {"cue_ball": 0, **{f"{n}_ball": n for n in range(1, 10)}}
ALONE_S = 0.5  # without a matching player picture for this long, the table camera goes on alone
# Only for the shot logger: phases in which strokes are followed but are not official. The table stays known.
WATCHED = ("setup", "paused", "lag")
YOLO = Detector = None  # loaded by networks(), only when a real source starts


def networks():
    global YOLO, Detector
    try:
        if YOLO is None:
            from ultralytics import YOLO
        if Detector is None:
            from scripts.detector import Detector
    except (ImportError, OSError) as exc:  # Not installed, or blocked by a Windows policy.
        raise ValueError(
            "The ball detector cannot run on this computer. Use manual scoring."
        ) from exc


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


def filled(frames):
    """Put back balls that a few looks missed while they lay still: same place before and after."""
    out = [(t, dict(now)) for t, now in frames]
    last = {}
    for i, (t, now) in enumerate(frames):
        for name, spot in now.items():
            k = last.get(name, i)
            if 1 < i - k <= 5 and np.hypot(*np.subtract(spot, frames[k][1][name])) < 0.004:
                for _, gap in out[k + 1 : i]:
                    gap[name] = frames[k][1][name]
            last[name] = i
    return out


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
        span = [(t, xy) for t, xy in filled(frames) if t >= contact - 0.12]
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
    simulated = config.get("simulation")
    if simulated and scan:
        raise ValueError("Simulated sources have no players. Turn off automatic assignment.")
    if not simulated:
        networks()
    tuning = config.get("settings", DEFAULTS)
    switched = tuning["angles"] == "switched" or (
        tuning["angles"] == "auto" and (not live or "receiver" in config)
    )
    switching = diagnostic or switched
    checker = config["checker"] = SetupCheck(live, tuning) if diagnostic else None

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
        if config.get("calibration"):
            tracker.pockets = [tuple(point) for point in config["calibration"]]
            tracker.pocket_samples = [p for p in tracker.pockets for _ in range(30)]
        elif config.get("recognise") and len(table) == 6:  # the same table goes on; a few looks can still correct it
            tracker.pockets = list(table)
            tracker.pocket_samples = [p for p in table for _ in range(5)]
        return tracker

    recent_frames = deque(maxlen=90)
    samples = deque(maxlen=20)
    confidence = []
    clip_times = []
    clip = None
    gate = ViewGate()
    rack_watch = RackWatch()
    pot_watch = PotWatch()
    doubt = Doubt()
    pace = Pace()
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
    model = simulated or (
        None if scan else Detector(weights="models/" + tuning["model"], device=device)
    )
    if model and tuning["size"] != "dual":
        model.sizes = (int(tuning["size"]),)
    device = model.device if model else ("cpu" if device is None else device)
    recognise = config.get("recognise")  # the shot logger brings its own way to tell players apart
    networked = not simulated and (scan or tuning["people"] == "on")
    watching = networked or bool(recognise)
    # Retrained on a side camera, where it is better. Above the table it was not, see docs/step6/README.md.
    posture = MODEL.with_name("arena-stance.pt" if config.get("layout") == "overhead" else "arena-stance-side.pt")
    stance = YOLO(str(config.get("stance_weights") or posture)) if networked else None
    head = Jerseys() if networked and MODEL.exists() and not recognise else None
    general = YOLO(str(MODEL.parents[1] / "yolo26n.pt")) if networked and (live or recognise) else None
    tracks = PlayerTracks()
    history = deque()
    table = []  # the six pockets, as last known
    tracker = new_tracker()
    trace = []
    capture_id, begun = None, phase == "playing"  # begun: the running stroke started while shots were official
    lost = None  # None, "lost" while a camera is away, "checking" until it shows the same table
    away = same_table = None
    picture = b""

    def cut_short(why):
        """The running stroke cannot be followed to its end. What was seen of it is not thrown away."""
        nonlocal interrupted
        interrupted += int(bool(tracker.shot))
        if tracker.shot and recognise and begun:
            s = tracker.shot
            record(dict(cut=why, capture_id=capture_id, time=round(s["start"] + config["start"], 2), clip=clip if clip_times else None,
                        clip_times=clip_times, paths={k: v[:150] for k, v in s["paths"].items() if v}, rest=s["before"],
                        pots=[NUMBER[n] for n in s["entries"] if NUMBER[n]], scratch="cue_ball" in s["entries"],
                        pocket_entries={n: [where, round(ts + config["start"], 2)] for n, (where, ts) in s["entries"].items()}))

    def new_people():
        """Nobody can be followed through a cut or a lost camera."""
        if hasattr(recognise, "cut"):
            recognise.cut()
        return PlayerTracks()

    config["open"] = feeds
    reuse = dict(config.pop("reuse", None) or {})  # cameras that another run has open already
    try:
        feeds.extend(config.get("feeds") or ())
        for src in config["sources"] if not feeds else ():
            feeds.append(
                reuse.pop(src)
                if src in reuse
                else simulated
                if simulated
                else config["receiver"]
                if src == "vdo"
                else Camera(int(src), cv2.CAP_ANY)
                if live
                else Clip(src, config["start"])
            )
        start = time.monotonic()
        connection = Connection(
            feeds, None if "receiver" in config else lambda k: Camera(int(config["sources"][k]), cv2.CAP_ANY), start
        )
        prev = [-1] * len(feeds)
        last = start
        fps = tuning["fps"] if live else min(tuning["fps"], *[f.fps for f in feeds])
        i = 0
        persons = []
        aim = None
        shooter = None
        duration = None
        fallback = degraded = False  # the player camera is away: now, and at any time in this shot
        timing = deque(maxlen=90)
        looks = tracked = 0
        while not stop.is_set():
            if config.get("frozen") and not live:  # the video stands still, and goes on from the same picture
                stood = time.monotonic()
                time.sleep(0.03)
                start += time.monotonic() - stood
                continue
            if live:
                now = time.monotonic()
                worked = i and not (scan or diagnostic)  # then a lost camera is worth waiting for
                away_now = connection.missing(now) if worked else []
                if 0 in away_now:
                    if lost != "lost":
                        t = max(p[1] for p in pair) - start
                        if lost is None:
                            away = [round(t + config["start"], 1), None]
                            record(dict(camera="camera lost", time=away[0]))
                        lost, same_table = "lost", None
                        cut_short("The camera was lost while this shot was running")
                        tracker = new_tracker()
                        trace, clip = [], None
                        config["metrics"] = config["metrics"] | dict(lost=lost, away=away, interrupted=interrupted)
                        publish(picture, {}, None, away[0], False)
                    for k in connection.retry(now):
                        prev[k] = -1
                    timing.clear()
                    last = now
                    stop.wait(0.2)
                    continue
                pair = [f.last for f in feeds]
                if away_now:  # only the player camera: the table is still in view
                    for k in connection.retry(now):
                        prev[k] = -1
                if worked and len(pair) == 2 and pair[0] and (
                    feeds[1].failed or (fallback or now - last > ALONE_S) and not usable(pair, prev, now, 0.15)
                ):
                    pair = pair[:1]
                if any(f.failed for f in feeds[: len(pair)]):
                    if worked:  # it failed just now: the next round deals with it
                        continue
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
                if lost == "lost":  # it is back, but nothing from before the gap may be used
                    lost, same_table = "checking", SameTable(table)
                    gate = ViewGate()
                    pace.cut()
                    history.clear()
                    tracks, persons, aim = new_people(), [], None
            else:
                t = i / fps
                pair = [feeds[0].sample(t)]
                if len(feeds) == 2 and not fallback:
                    try:
                        pair.append(feeds[1].sample(t))
                    except EOFError:
                        if scan:
                            raise
            if fallback != (len(pair) < len(feeds)):
                fallback = not fallback
                history.clear()
                tracks, persons, aim = new_people(), [], None
                if live:
                    record(dict(camera="player camera " + ("lost" if fallback else "back"),
                                time=round(t + config["start"], 1)))
            degraded |= fallback
            began = time.monotonic()
            looked = None  # pocket centres, once the detector has seen this picture
            frame = pair[0][2]
            angle = pair[-1][2]
            i += 1
            label = camera_view(frame) if switching else None
            if checker:
                checker.picture(
                    frame, *pair[0][:2], label, camera_view(angle) if len(pair) > 1 else None
                )
            ready = True
            if switching:
                counts[label] += 1
                if gate.last != label:
                    pace.cut()
                reset, ready = gate.step(label, t)
                if reset:
                    cut_short("The picture changed while this shot was running")
                    clip = None
                    tracker = new_tracker()
                    trace = []
                    tracks = new_people()
                    persons = []
                    aim = None
                    # Retain recent side-view aiming votes only across a direct cut.
                    if label != "top":
                        history.clear()
            if watching and not fallback and (not switched or label == "side" or len(pair) > 1) and (
                scan or i % 2 or live or (recognise and fps <= 6)
            ):
                persons, aim = (
                    recognise(angle, stance, tracks, t, device, general, tuning)
                    if recognise
                    else classify(angle, stance, head, tracks, t, device, general, tuning)
                )
                history.append((t, aim))
                while history and t - history[0][0] > 3:
                    history.popleft()
            if recognise:
                config["picture"] = frame
                if not ready:
                    config["table_now"] = None
            config["at"] = dict(frame=pair[0][0], picture=i, time=round(t + config["start"], 3))
            if config["phase"] != phase:
                same = recognise and {phase, config["phase"]} <= {"playing", *WATCHED}
                phase = config["phase"]
                config["changed_at"] = dict(config["at"], phase=phase, running=bool(tracker.shot))
                if not same:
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
            if not scan and label in (None, "top"):
                was_slow = pace.slow
                if pace.look(t) and not was_slow:  # what was seen of a running shot is not enough
                    cut_short("The computer was too slow while this shot was running")
                    tracker = new_tracker()
                    trace = []
                    clip = None
            if not scan and ready:
                if recognise and hasattr(model, "outside"):
                    model.outside = config.get("outside")
                r = model.predict(frame, conf=tuning["confidence"])
                looks += 1
                unsure = getattr(r, "unsure", {})
                dets = [
                    dict(
                        bbox=b,
                        conf=c,
                        unsure=unsure.get(model.names[int(k)]),
                        **{"class": model.names[int(k)]},
                    )
                    for b, c, k in zip(
                        r.boxes.xyxyn.tolist(),
                        r.boxes.conf.tolist(),
                        r.boxes.cls.tolist(),
                    )
                ]
                if config.get("outside"):  # balls on a screen in the picture are not on this table
                    dets = [d for d in dets if config["outside"](d["bbox"])]
                if recognise:  # for the rack: where every ball lies in this picture
                    config["table_now"] = dict(
                        t=t + config["start"], ready=ready, moving=bool(tracker.shot), pockets=sum(d["class"] == "pocket" for d in dets),
                        uncertain=[NUMBER[d["class"]] for d in dets if d.get("unsure") and d["class"] in NUMBER],
                        balls=[(NUMBER[d["class"]], (d["bbox"][0] + d["bbox"][2]) / 2, (d["bbox"][1] + d["bbox"][3]) / 2)
                               for d in dets if d["class"] in NUMBER],
                        table=[(x, y / tracker.cfg["aspect"]) for x, y in table])
                if ready:
                    counts["analyzed"] += 1
                    names = [d["class"] for d in dets]
                    looked = [
                        ((a + c) / 2, (b + d) / 2)
                        for a, b, c, d in (o["bbox"] for o in dets if o["class"] == "pocket")
                    ]
                    if same_table:
                        centres = [tracker._center(o["bbox"]) for o in dets if o["class"] == "pocket"]
                        same = same_table.look(centres)
                        if same is False:
                            raise ValueError(
                                "The camera came back with a different view. Run the setup check, then continue the match."
                            )
                        if same:
                            lost = same_table = None
                            away = [away[0], round(t + config["start"], 1)]
                            record(dict(camera="camera back", time=away[1]))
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
                if phase != "playing" and not lost:
                    if camera_view(frame) == "top":
                        event = rack_watch.update(frame, dets, t)
                        if event:
                            rack_event(event, t)
                    if phase == "playing":
                        tracker = new_tracker()
                        history.clear()
                        trace = []
                remaining = None if recognise and phase in ("setup", "lag") else config.get("remaining")
                dets = resolve_by_ledger(
                    dets, remaining, lambda d: tracker._inside_pocket(tracker._center(d["bbox"]))
                )
                was = doubt.reason
                doubt.update(
                    next(iter(unsure.values()), None),
                    any(d["class"] in ("1_ball", "9_ball") for d in dets),
                    bool(tracker.shot),
                )
                if was and not doubt.reason:
                    tracker.forget("1_ball", "9_ball")  # their names were guesses until now
                # With only one of them left on the table there is nothing to mix up.
                mix_up = doubt.reason if remaining is None or {1, 9} <= set(remaining) else None
                counts["yellow_doubt"] = mix_up
                scoring = (phase == "playing" or recognise and phase in WATCHED) and not pace.slow and not lost
                if scoring and phase == "playing":
                    seconds = t + config["start"]
                    for n in pot_watch.update(
                        dets, config.get("watched"), tracker, seconds, config.get("settled", ())
                    ):
                        record(dict(seen_again=n, time=round(seconds, 2)))
                dets = active_detections(tracker, dets, remaining)
                events = tracker.update(dets, t) if scoring else []
                tracked += bool(scoring)
                if len(tracker.pockets) == 6:
                    table = list(tracker.pockets)
                if tracker.shot:
                    trace.append((t, tracker._telemetry()))
                if tracker.shot:
                    confidence.extend(
                        float(obj["conf"]) for obj in dets if obj["class"] != "pocket"
                    )
                if (
                    (tracker.shot or events)
                    and clip
                    and (not clip_times or t + config["start"] - clip_times[-1] >= 0.115)
                    and len(clip_times) < 180
                ):
                    file = config["media_root"] / clip / f"{len(clip_times)}.jpg"
                    try:
                        file.write_bytes(
                            cv2.imencode(
                                ".jpg",
                                np.hstack([cv2.resize(p[2], (768, 432)) for p in pair]),
                                [cv2.IMWRITE_JPEG_QUALITY, 78],
                            )[1].tobytes()
                        )
                        clip_times.append(round(t + config["start"], 3))
                    except OSError:
                        clip = None
                for event in events:
                    if event["type"] == "shot_start":
                        degraded = fallback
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
                        capture_id, begun = uuid.uuid4().hex, phase == "playing"
                        confidence = []
                        clip = (
                            capture_id
                            if tuning["replay"] == "on" and config.get("media_root") and begun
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
                                **({} if begun else {"unofficial": phase}),
                            )
                        )
                    if event["type"] in ("pocket_entry", "pocket_exit"):
                        record(
                            dict(
                                capture_id=capture_id,
                                entry=event["ball"],
                                pocket=event.get("pocket"),  # None: it rolled back out
                                time=round(event["t"] + config["start"], 2),
                                unsure_yellow=mix_up,
                                **({} if begun else {"unofficial": phase}),
                            )
                        )
                    if event["type"] == "shot_end":
                        counts["shots"] += 1
                        s = tracker.shots[-1]
                        s["first_moved"] = first_contact(s["before"], trace, ball_size(tracker.pockets))
                        low = min(config.get("remaining") or (0,))
                        if low and s["first_moved"] != low and f"{low}_ball" not in s["before"]:
                            s["first_moved"] = None  # the ball to hit was out of sight, so it may have been hit first
                        # After a cut or a restart the tracker would call its first shot a break.
                        s["is_break"] = config.get("breaking", s["is_break"])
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
                                edge=[NUMBER[n] for n in s["edge"]],  # down, or on the lip
                                lost=[NUMBER[n] for n in s["lost"]],  # down, or hidden near a pocket
                                unsure_yellow=mix_up,
                                first=None
                                if mix_up and s["first_moved"] in (1, 9)
                                else s["first_moved"] or None,
                                estimated=bool(s["first_moved"]),
                                rails=rail_hits(s, tracker.pockets, trace),
                                seconds=s["time_before_s"],
                                aim=duration,
                                kit=shooter,
                                fallback=degraded,
                                **({"rest": s["before"]} if recognise else {}),  # where the balls lay before the shot
                                **({} if begun else {"unofficial": phase}),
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
                        name = "1 or 9?" if obj["unsure"] and mix_up else obj["class"]
                        text = name + (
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
            timing.append((time.monotonic(), pair[0][0], looks, tracked))
            span = max(0.001, timing[-1][0] - timing[0][0])
            capture, inference, tracking = [round((timing[-1][k] - timing[0][k]) / span, 1) for k in (1, 2, 3)]
            config["metrics"] = dict(
                counts,
                capture_fps=capture if live else round(feeds[0].fps, 1),
                inference_fps=inference,
                tracking_fps=tracking,
                skew_ms=round(abs(pair[0][1] - pair[1][1]) * 1000) if len(pair) == 2 else None,
                fallback=fallback,
                view=label or "fixed",
                interrupted=interrupted,
                frames=i,
                ready=ready,
                fps=round(measured, 1),
                target=fps,
                slow=pace.slow,
                lost=lost,
                away=away,
                looks=pace.rate and round(pace.rate, 1),
                device="CPU" if device == "cpu" else "GPU " + str(device),
            )
            picture = cv2.imencode(".jpg", view)[1].tobytes()
            publish(
                picture,
                crops,
                aim,
                round(t + config["start"], 1),
                bool(tracker.shot),
            )
            if checker and looked is not None:
                checker.look(frame, looked, time.monotonic() - began)
            if (scan and i >= 35) or (checker and checker.done(t, time.monotonic() - start)):
                return
            deadline = (now + 1 / fps) if live else (start + i / fps)
            stop.wait(max(0, deadline - time.monotonic()))
    finally:
        if recognise and tracker.shot:
            cut_short("The source stopped while this shot was running")
        for f in feeds:
            if f not in config.get("handover", ()):  # another run goes on with this camera
                f.close()
