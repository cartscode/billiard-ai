"""Preview player kit and aiming stance. This tool never writes scores."""
import argparse
import json
from pathlib import Path
import cv2
from arena_players import ROOT, ArenaPlayers, pick_shooter
from player_tracks import PlayerTracks, suggest


def render(frame, detections, seconds, who):
    preview = cv2.resize(frame, (1280,720), interpolation=cv2.INTER_AREA)
    h,w = frame.shape[:2]
    colors={"lime":(93,231,157), "yellow":(29,204,255), "other":(185,180,178),
            "unknown":(213,171,151)}
    for d in detections:
        l,t,r,b=d["box"]
        l,r=round(l*1280/w),round(r*1280/w)
        t,b=round(t*720/h),round(b*720/h)
        color=colors[d["kit"]]
        label={"lime":"Lime","yellow":"Yellow","unknown":"Uncertain","other":"Other"}[d["kit"]]
        cv2.rectangle(preview,(l,t),(r,b),color,2)
        width=cv2.getTextSize(label,0,.55,2)[0][0]+14
        x,y=min(l,1280-width),max(t-25,0)
        cv2.rectangle(preview,(x,y),(x+width,y+25),color,-1)
        cv2.putText(preview,label,(x+6,y+18),0,.55,(20,26,32),2,cv2.LINE_AA)
    text = "Possible aim   " + who.title() if who else "No clear aiming player"
    cv2.rectangle(preview,(0,0),(1280,48),(27,22,19),-1)
    cv2.putText(preview,"SHARKS    /    PLAYER REVIEW",(18,32),0,.68,(235,235,235),2,cv2.LINE_AA)
    cv2.putText(preview,text,(485,32),0,.68,colors.get(who,(180,180,180)),2,cv2.LINE_AA)
    cv2.putText(preview,f"{int(seconds//60):02d}:{seconds%60:05.2f}",(1145,32),0,.65,(230,230,230),1,cv2.LINE_AA)
    return preview


def run(args):
    policy = json.loads(args.policy.read_text())["policy"] if not args.single else None
    device = "cpu" if args.cpu else None
    original = None
    shirts = None
    color_weight = policy.pop("color_weight", 0) if policy else 0
    pair_strength = policy.pop("pair_strength", 0) if policy else 0
    min_light = policy.pop("min_light", 0) if policy else 0
    if color_weight or pair_strength:
        from shirt_color import combine, distinct, refine, brightness
        if color_weight:
            import numpy as np
            with np.load(args.shirts, allow_pickle=False) as data:
                shirts = dict(data)
    if policy and "crop_weight" in policy:
        from stance_players import StancePlayers, blend
        import torch
        torch.set_num_threads(4)
        crop_weight = policy.pop("crop_weight")
        model = StancePlayers(args.weights, args.base, device, args.stance_model,
                              args.crop_model if crop_weight else None)
        if "detector_weight" in policy:
            from fuse_players import fuse
            detector_weight = policy.pop("detector_weight")
            original = ArenaPlayers(args.weights, args.base, device)
    else:
        crop_weight = None
        model = ArenaPlayers(args.weights, args.base, device)
    tracker = PlayerTracks()
    video = cv2.VideoCapture(str(args.video))
    fps = video.get(cv2.CAP_PROP_FPS)
    start,stop = round(fps*args.start),round(fps*(args.start+args.seconds))
    if not video.isOpened() or start<0 or stop<=start or stop>int(video.get(7)) or args.stride<1:
        raise ValueError("Invalid video or time range")
    if not video.set(1,start):
        raise ValueError("Video seek failed")
    args.out.mkdir(exist_ok=False,parents=True)
    out = cv2.VideoWriter(str(args.out/'players.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),
                          fps/args.stride,(1280,720))
    if not out.isOpened():
        raise IOError("Video writer unavailable")
    count=0
    try:
        with (args.out/"players.jsonl").open("w") as f:
            for i in range(start,stop):
                if not video.grab():
                    raise IOError(f"Decode failed at frame {i}")
                if (i-start)%args.stride:
                    continue
                ok, frame = video.retrieve()
                if not ok:
                    raise IOError(i)
                people=model.predict(frame)
                if crop_weight:
                    people=blend(people,crop_weight)
                if original is not None:
                    people=fuse(original.predict(frame), people, detector_weight)
                if shirts is not None:
                    people=combine(refine(frame, people, shirts), color_weight)
                if min_light and pair_strength:
                    people=brightness(frame,people)
                if args.single:
                    who=pick_shooter(people)
                else:
                    people=tracker.update(people,i/fps)
                    if pair_strength:
                        people=distinct(people, pair_strength, min_light)
                    people,who=suggest(people,**policy)
                out.write(render(frame,people,i/fps,who))
                f.write(json.dumps(dict(frame=i,seconds=i/fps,people=people,
                                        possible_aim=who))+"\n")
                count+=1
    finally:
        video.release()
        out.release()
    print(count,"samples saved to",args.out)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("video",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--start",type=float,default=0)
    p.add_argument("--seconds",type=float,default=30)
    p.add_argument("--stride",type=int,default=10)
    p.add_argument("--weights",type=Path,default=ROOT/"models/arena-players.pt")
    p.add_argument("--base",type=Path,default=ROOT/"yolo26n.pt")
    p.add_argument("--stance-model",type=Path,default=ROOT/"models/arena-stance.pt")
    p.add_argument("--crop-model",type=Path,default=ROOT/"models/arena-crops.pt")
    p.add_argument("--shirts",type=Path,default=ROOT/"models/arena-shirts.npz")
    p.add_argument("--cpu",action="store_true")
    p.add_argument("--policy",type=Path,default=ROOT/"results/arena-paired.json")
    p.add_argument("--single",action="store_true",help="Use the stricter single-frame baseline")
    run(p.parse_args())
