"""Match detections from two independent models in the same video frame."""
if __package__:
    from .player_tracks import overlap
else:
    from player_tracks import overlap


def fuse(original, stance, detector_weight):
    """Use the original person boxes, borrowing posture evidence only on matched boxes."""
    pairs = sorted(((overlap(old["box"], new["box"])[0], i, j)
                    for i, old in enumerate(original) for j, new in enumerate(stance)), reverse=True)
    paired = {}
    used = set()
    for iou, i, j in pairs:
        if iou < .35:
            break
        if i not in paired and j not in used:
            paired[i] = j
            used.add(j)
    people = []
    for i, old in enumerate(original):
        if i not in paired:
            people.append(dict(old))
            continue
        new = stance[paired[i]]
        kit = [(a+b)/2 for a, b in zip(old["kit_scores"], new["kit_scores"])]
        aim = (1-detector_weight)*old["aim"] + detector_weight*new["aim"]
        people.append(dict(old, kit_scores=kit, aim=aim))
    return people
