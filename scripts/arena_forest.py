"""Low-cost second opinion for Sharks person boxes, evaluated after tracking."""
from pathlib import Path

import cv2
import numpy as np
if __package__:
    from .shirt_color import describe
else:
    from shirt_color import describe


def features(frame, box):
    h,w = frame.shape[:2]
    l,t,r,b = box
    image=frame[t:b,l:r]
    patch=cv2.resize(image,(64,80),interpolation=cv2.INTER_AREA)
    hue,sat,val=cv2.split(cv2.cvtColor(patch,cv2.COLOR_BGR2HSV))
    # Project crop pixels back to normalized coordinates in the fixed camera.
    xs=(l+(np.arange(64)+.5)*(r-l)/64)/w
    ys=(t+(np.arange(80)+.5)*(b-t)/80)/h
    dx=np.abs(xs-.472)[None,:]
    dy=ys[:,None]
    depth=np.minimum(.102+.14*(dy-.33)-dx, np.minimum(dy-.33,.66-dy))
    W,H=(r-l)/w,(b-t)/h
    x,y=(l+r)/2/w,(t+b)/2/h
    geometry=[W,H,W/H,t/h,b/h,abs(x-.472),abs(y-.5),x,y,depth.max()]
    lime=(hue>=30)&(hue<52)&(sat>45)&(val>25)
    yellow=(hue>=13)&(hue<29)&(sat>65)&(val>25)
    green=(hue>=52)&(hue<83)&(sat>55)&(val>22)
    color=describe(image).tolist()
    for mask in (lime,yellow,green):
        # Area, spread and strength of a contiguous shirt-colored region.
        core=mask[8:55,8:56]
        count,_,stats,_=cv2.connectedComponentsWithStats(core.astype(np.uint8))
        biggest=max(stats[1:,4],default=0)
        color.extend([core.mean(),biggest/core.size,(core & (val[8:55,8:56]>65)).mean()])
    cloth=(val>155)&(sat<55)
    for mask in (cloth, val<55, (lime | yellow | green), (val<135)&(sat<85)):
        geometry.extend([mask.mean(),mask[:32].mean(),mask[32:60].mean(),
                         (mask & (depth>.005)).mean(), (mask & (depth>.025)).mean()])
        yy,xx=np.nonzero(mask)
        if len(yy)>8:
            geometry.extend([np.mean(yy)/80,np.std(yy)/80,np.std(xx)/64,
                             np.quantile(depth[yy,xx],.95)])
        else:
            geometry.extend([0,0,0,-1])
    for threshold in (-.02,.0,.02,.05):
        zone=depth>threshold
        geometry.extend([zone.mean(),np.mean(zone&~cloth),np.mean(zone&~cloth)*W*H])
    return np.asarray(color+geometry,np.float32)


def probs(model,x):
    votes=model.getVotes(x,0)
    if not np.array_equal(votes[0],np.arange(votes.shape[1])):
        raise ValueError("Unexpected class order")
    return votes[1:]/votes[1:].sum(1,keepdims=True)


def adjust(people,kit,aim,policy):
    out=[]
    for p,k,a in zip(people,kit,aim,strict=True):
        if p["light"] < policy["min_light"]:
            out.append(p)
            continue
        weight=policy["kit_mix"]
        scores=[float((1-weight)*before+weight*after) for before,after in zip(p["kit_scores"],k)]
        stance=float((1-policy["aim_mix"])*p["aim"] + policy["aim_mix"]*a[1])
        out.append(dict(p,kit_scores=scores,aim=stance))
    return out


class Forest:
    def __init__(self, directory):
        self.models=[cv2.ml.RTrees_load(str(Path(directory)/f"arena-{key}.xml"))
                     for key in ("kit","aim")]
        if not all(model.isTrained() for model in self.models):
            raise ValueError("Missing forest models")

    def votes(self,frame,people):
        if not people:
            return ([],[])
        x=np.stack([features(frame,p["box"]) for p in people])
        return tuple(probs(model,x) for model in self.models)
