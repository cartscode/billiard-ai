"""Short-window association for two distinct jerseys on a fixed arena camera."""
from collections import deque

NAMES = ("other", "lime", "yellow")


def overlap(a, b):
    area_a=(a[2]-a[0])*(a[3]-a[1])
    area_b=(b[2]-b[0])*(b[3]-b[1])
    shared=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return shared/max(1,area_a+area_b-shared),shared/max(1,min(area_a,area_b))


def clean(people):
    """Drop a nested duplicate when both boxes represent the same kit."""
    kept=[]
    def area(d):
        l,t,r,b=d["box"]
        return (r-l)*(b-t)
    for d in sorted(people,key=area,reverse=True):
        k=max(range(len(d["kit_scores"])),key=d["kit_scores"].__getitem__)
        if any(overlap(d["box"],a["box"])[1]>.65 and
               k==max(range(len(d["kit_scores"])),key=a["kit_scores"].__getitem__) for a in kept):
            continue
        kept.append(d)
    return kept


class PlayerTracks:
    def __init__(self):
        self.history=deque(maxlen=6)
        self.next_id=0
        self.last=None

    def update(self,people,t):
        if self.last is not None and (t<=self.last or t-self.last>.5):
            self.history.clear()
        self.last=t
        active=[dict(p) for p in clean(people)]
        previous={}
        for time,frame in self.history:
            if t-time<=.36:
                previous.update({p["track"]:p for p in frame})
        pairs=[]
        for i,d in enumerate(active):
            for track,old in previous.items():
                iou,_=overlap(d["box"],old["box"])
                if iou<.18:
                    continue
                similarity=sum(a*b for a,b in zip(d["kit_scores"],old["kit_scores"]))
                pairs.append((iou+.2*similarity,i,track))
        used=set()
        for _,i,track in sorted(pairs,reverse=True):
            if track not in used and "track" not in active[i]:
                active[i]["track"]=track
                used.add(track)
        for d in active:
            if "track" not in d:
                d["track"]=self.next_id
                self.next_id+=1
        self.history.append((t,active))
        smooth=[]
        for d in active:
            observations=[p for time,frame in self.history if t-time<.9
                          for p in frame if p["track"]==d["track"]]
            n=len(observations)
            dist=[sum(p["kit_scores"][j] for p in observations)/n for j in range(len(d["kit_scores"]))]
            aim=sum(p["aim"] for p in observations[-3:])/min(n,3)
            smooth.append(dict(d,kit_scores=dist,aim=aim,samples=n))
        return smooth


def suggest(people, jersey, stance):
    """Keep at most one box per player. Abstain when the aiming player is unclear."""
    selected=[]
    taken=set()
    for p in sorted(people,key=lambda p:max(p["kit_scores"]),reverse=True):
        prob=p["kit_scores"]
        name=NAMES[prob.index(max(prob))]
        if max(prob)<jersey or (name!="other" and name in taken):
            name="unknown"
        taken.add(name)
        selected.append(dict(p,kit=name,confidence=max(prob)))
    candidates=[p for p in selected if p["kit"] in NAMES[1:] and p["aim"]>=stance]
    return selected,candidates[0]["kit"] if len(candidates)==1 else None
