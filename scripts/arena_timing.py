"""Past-only track summaries and lightweight calibration for aiming posture."""
import numpy as np


def evidence(tracker, person):
    track = person["track"]
    hits = [p for t,people in tracker.history if tracker.last-t < .9
            for p in people if p["track"]==track]
    scores = [p["aim"] for p in hits]
    recent = scores[-3:]
    return [scores[-1],sum(recent)/len(recent),sum(scores)/len(scores),
            max(recent),max(scores),min(recent),scores[-1]-scores[0]]


def adjust_aim(tracker, people, model):
    if not people or model["type"]=="original":
        return people
    x = np.asarray([evidence(tracker,p) for p in people])
    if model["type"]=="recent":
        p = x[:,0]*model["current"] + x[:,1]*(1-model["current"])
    else:
        logits = x@model["weights"] + model["bias"]
        p = 1/(1+np.exp(-np.clip(logits,-30,30)))
    return [dict(person,aim=float(value)) for person,value in zip(people,p)]
