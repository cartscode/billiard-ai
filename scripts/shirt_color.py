"""Jersey evidence for the lime/yellow Sharks game. No face recognition."""
import cv2
import numpy as np
if __package__:
    from .player_tracks import overlap
else:
    from player_tracks import overlap


def combine(people, color_weight):
    if not color_weight:
        return people
    return [dict(p, kit_scores=[(1-color_weight)*a + color_weight*b
                                for a,b in zip(p["kit_scores"], p["color_scores"])]) for p in people]


def distinct(people, strength, min_light=0):
    """Discount a competing shirt only when a separate, stronger track supports it."""
    if not strength:
        return people
    result = []
    for p in people:
        other, lime, yellow = p["kit_scores"]
        competitors = [q["kit_scores"] for q in people if q is not p
                       and q.get("light", 0) >= min_light
                       and overlap(p["box"], q["box"])[1] < .35
                       and max(q["kit_scores"][1:]) > max(.70, lime, yellow)]
        if not competitors or other >= max(lime,yellow) or p.get("light",0) < min_light:
            result.append(p)
            continue
        a = lime * (1 - strength*max(r[1] for r in competitors))
        b = yellow * (1 - strength*max(r[2] for r in competitors))
        # Keep staff probability unchanged. A shirt with no supporting pixels
        # cannot become the winning candidate just because a rival is present.
        if a+b < 1e-12:
            result.append(p)
            continue
        scale = (lime+yellow) / (a+b)
        result.append(dict(p, kit_scores=[other, a*scale, b*scale]))
    return result


def light(image):
    """95th percentile brightness, robust to a small number of bright pixels."""
    patch = cv2.resize(image, (48,64), interpolation=cv2.INTER_AREA)
    return float(np.quantile(patch.max(2), .95))


def brightness(frame, people):
    return [dict(p, light=light(frame[t:b,l:r]))
            for p,(l,t,r,b) in ((p,p["box"]) for p in people)]


def describe(image):
    patch = cv2.resize(image, (48,64), interpolation=cv2.INTER_AREA)
    h,s,v = cv2.split(cv2.cvtColor(patch,cv2.COLOR_BGR2HSV))
    useful = (v > 30) & (s > 50)
    features = []
    for y1,y2,x1,x2 in [(4,42,6,42),(10,34,14,34),(0,64,0,48)]:
        region = np.s_[y1:y2,x1:x2]
        # Capture relative hue and the size of contiguous patches to reduce wall spill.
        for lo, hi in [(12,20),(20,26),(26,32),(32,38),(38,46),(46,54),(54,72)]:
            mask = ((h>=lo) & (h<hi) & useful)[region]
            solid = cv2.erode(mask.astype('uint8'), np.ones((3,3),np.uint8))
            features.extend([mask.mean(),solid.mean(),(mask & (s[region]>120)).mean(),
                             (mask & (v[region]>115)).mean()])
    return np.sqrt(np.array(features, dtype=np.float32))


def refine(frame, people, head):
    if not people:
        return []
    x = np.stack([describe(frame[t:b,l:r]) for l,t,r,b in (p["box"] for p in people)])
    x = np.clip((x - head["mean"])/head["scale"], -5, 5)
    scores = x @ head["w"] + head["b"]
    scores = np.exp(scores - scores.max(1, keepdims=True))
    scores /= scores.sum(1, keepdims=True)
    return [dict(p, color_scores=s.tolist()) for p,s in zip(people,scores)]
