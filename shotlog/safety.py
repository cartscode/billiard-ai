"""Geometric safety evidence. Coordinates on the playing surface are in inches."""
import math
import cv2
import numpy as np

D = 2.25
POCKETS = [(x, y) for y in (0, 50) for x in (0, 50, 100)]


def analyse(after, pockets, remaining, examples=()):
    if not remaining or len(pockets) != 6 or "cue_ball" not in after:
        return None
    low = min(remaining)
    if any(f"{n}_ball" not in after for n in remaining):
        return None
    rows = sorted(pockets, key=lambda p: p[1])
    ordered = sorted(rows[:3]) + sorted(rows[3:])
    corners = [0, 2, 3, 5]
    src, dst = (np.float32([points[i] for i in corners]) for points in (ordered, POCKETS))
    transform = cv2.getPerspectiveTransform(src, dst)
    if abs(np.linalg.det(transform)) < 1e-6:
        return None
    inverse = cv2.getPerspectiveTransform(dst, src)

    def project(points, matrix=transform):
        return cv2.perspectiveTransform(np.float32([points]), matrix)[0].astype(float)

    if np.max(np.linalg.norm(project(ordered) - POCKETS, axis=1)) > 5:
        return None
    def image(point):
        return project([point], inverse)[0].round(5).tolist()

    cue, target, *others = project([after["cue_ball"]] + [after[f"{n}_ball"] for n in sorted(remaining)])
    if any(not (-1 <= x <= 101 and -1 <= y <= 51) for x, y in (cue, target, *others)):
        return None
    distance = math.dist(cue, target)
    if distance < D * .85:
        return None
    numbers = sorted(remaining)[1:]
    obstacles = np.asarray(others).reshape(-1, 2)

    def blocked(a, b):
        delta = b - a
        fraction = np.clip(((obstacles - a) @ delta) / max(float(delta @ delta), 1e-8), 0, 1)
        return np.linalg.norm(obstacles - a - fraction[:, None] * delta, axis=1) < D - .04

    # Sample the entire legal contact arc, including thin cuts on either side.
    heading = math.atan2(*(target - cue)[::-1])
    half = math.asin(min(1, D / distance))
    blockers, clear = set(), 0
    for angle in np.linspace(heading - half, heading + half, 81):
        offset = angle - heading
        length = distance * math.cos(offset) - math.sqrt(max(0, D**2 - (distance*math.sin(offset))**2))
        end = cue + max(0, length) * np.array([math.cos(angle), math.sin(angle)])
        hits = blocked(cue, end)
        blockers.update(numbers[i] for i in np.flatnonzero(hits))
        if not hits.any() and 0 <= end[0] <= 100 and 0 <= end[1] <= 50:
            clear += 1
    access = "blocked" if not clear else "partial" if blockers else "clear"
    long = distance >= 70
    opposite = min(cue[0], target[0]) <= 10 and max(cue[0], target[0]) >= 90
    rail = min(*cue, 100-cue[0], 50-cue[1]) <= 4
    routes, easy = [], False
    for pocket in map(np.array, POCKETS):
        length = math.dist(target, pocket)
        if length < .01 or not clear:
            continue
        direction = (pocket - target) / length
        ghost = target - D * direction
        run = math.dist(cue, ghost)
        cosine = float((ghost - cue) @ direction) / max(run, .001)
        if not (D/2 <= ghost[0] <= 100-D/2 and D/2 <= ghost[1] <= 50-D/2):
            continue
        if cosine < .15 or blocked(cue, ghost).any() or blocked(target, pocket).any():
            continue
        routes.append(dict(pocket=image(pocket), ghost=image(ghost)))
        easy |= cosine >= .87 and run <= 45 and length <= 45
    features = [access, bool(opposite), long, bool(rail), not routes, easy]
    base = dict(blocked=60, partial=30, clear=0)[access] + 25*opposite + 20*long + 10*rail + 20*(not routes) - 40*easy
    votes = [1 if label == "safety" else -1 for key, label in examples if key == features]
    adjustment = round(20 * sum(votes) / (len(votes) + 2))
    score = max(0, min(100, int(base) + adjustment))
    center = target - (target - cue) * D / distance
    return dict(low=low, distance=round(distance, 1), access=access, blockers=sorted(blockers),
                center_blocked=bool(blocked(cue, center).any()),
                score=score, features=features, adjustment=adjustment, routes=routes,
                cue=image(cue), target=image(target), marks=[image(others[numbers.index(n)]) for n in sorted(blockers)],
                radius=math.dist(image(target), image(target + [D/2, 0])))


def draw(frame, analysis):
    h, w = frame.shape[:2]
    def point(p):
        return int(p[0]*w), int(p[1]*h)
    cue, target = point(analysis["cue"]), point(analysis["target"])
    radius = max(4, round(w*analysis["radius"]))
    red, blue = (55, 65, 245), (255, 165, 40)
    color = red if analysis["center_blocked"] else (25, 160, 255) if analysis["distance"] >= 70 else (95, 225, 75)
    for route in analysis["routes"]:
        cv2.line(frame, target, point(route["pocket"]), blue, 2, cv2.LINE_AA)
        for a in range(0, 360, 45):
            cv2.ellipse(frame, point(route["ghost"]), (radius,radius), 0, a, a+24, (255,255,255), 2, cv2.LINE_AA)
    cv2.line(frame, cue, target, color, 2, cv2.LINE_AA)
    cv2.circle(frame, target, radius+4, (30,235,255), 3, cv2.LINE_AA)
    for p in analysis["marks"]:
        cv2.circle(frame, point(p), radius+3, red, 3, cv2.LINE_AA)
