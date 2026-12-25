"""Local, detection-only arena monitor for two fixed cameras or two video files."""
import argparse
import json
from pathlib import Path
import threading
import time

import cv2
import numpy as np


def source_pair(overhead, angle):
    live = overhead.isdecimal()
    if live != angle.isdecimal():
        raise ValueError("Choose two device indexes or two recorded files")
    sources = [int(s) if live else Path(s).resolve(strict=True) for s in (overhead,angle)]
    if sources[0] == sources[1] or (not live and sources[0].samefile(sources[1])):
        raise ValueError("Use two distinct feeds")
    return live, sources


def usable(pair, previous, now, max_skew):
    """Check host arrival times only. Timestamps do not measure hardware sync."""
    if any(item is None for item in pair):
        return False
    if any(i <= last or now-t > .5 for (i,t,_),last in zip(pair,previous)):
        return False
    return abs(pair[0][1]-pair[1][1]) <= max_skew


class Camera:
    """Keep a single newest frame, dropping backlog during inference."""
    def __init__(self, index, backend):
        self.last = None
        self.failed = None
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.read,args=(index,backend),daemon=True)
        self.worker.start()

    def read(self, index, backend):
        cap = None
        try:
            cap = cv2.VideoCapture(index,backend)
            if not cap.isOpened():
                raise IOError(f"Cannot open camera {index}")
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,1920)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT,1080)
            count = 0
            while not self.stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    raise IOError(f"Lost camera {index}")
                count += 1
                self.last = count,time.monotonic(),frame
        except Exception as exc:
            self.failed = str(exc)
        finally:
            if cap is not None:
                cap.release()

    def close(self):
        self.stop.set()
        self.worker.join(timeout=2)


class Clip:
    def __init__(self, path, start):
        self.cap = cv2.VideoCapture(str(path),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,3])
        self.fps = self.cap.get(cv2.CAP_PROP_FPS)
        if not self.cap.isOpened() or not self.fps > 0:
            self.close()
            raise IOError(f"Invalid recording {path}")
        self.first = round(start*self.fps)
        if self.first and not self.cap.set(cv2.CAP_PROP_POS_FRAMES,self.first):
            self.close()
            raise IOError(f"Cannot seek {path}")
        self.next = self.first

    def sample(self, t):
        target = self.first + round(t*self.fps)
        if target < self.next:
            raise ValueError("Sample rate exceeds source frame rate")
        while self.next <= target:
            if not self.cap.grab():
                raise EOFError("Recording ended")
            self.next += 1
        ok, frame = self.cap.retrieve()
        if not ok:
            raise IOError("Decode failure")
        return target,target/self.fps,frame

    def close(self):
        self.cap.release()


def panel(frame, title, detections):
    height,width = frame.shape[:2]
    view = cv2.resize(frame,(800,450),interpolation=cv2.INTER_AREA)
    scaled = []
    for box,label,color in detections:
        l,t,r,b = [round(k*scale) for k,scale in zip(box,[800/width,450/height]*2)]
        cv2.rectangle(view,(l,t),(r,b),color,2)
        scaled.append(((l,t,r,b),label,color))
    # Keep text outside the clustered balls at the start of a rack.
    occupied = [box for box,_,_ in scaled if box[2]-box[0] < 55]
    labels = []
    for (l,t,r,b),label,color in scaled:
        tw = cv2.getTextSize(label,0,.48,1)[0][0]+10
        x,y = min(l,800-tw),max(0,t-22)
        if r-l < 55:
            cx,cy = (l+r)//2,(t+b)//2
            for d in range(18,145,12):
                for dx,dy in [(0,-d),(0,d),(-d,0),(d,0),(-d,-d),(d,-d),(-d,d),(d,d)]:
                    a,c = cx+dx-tw//2,cy+dy-10
                    if not (0<=a<=800-tw and 0<=c<=430):
                        continue
                    if all(a+tw+2<L or a>R+2 or c+22<T or c>B+2 for L,T,R,B in occupied):
                        x,y = a,c
                        break
                else:
                    continue
                break
            cv2.line(view,(cx,cy),(x+tw//2,y+10),color,1,cv2.LINE_AA)
        occupied.append((x,y,x+tw,y+20))
        labels.append((x,y,tw,label,color))
    for x,y,tw,label,color in labels:
        cv2.rectangle(view,(x,y),(x+tw,y+20),color,-1)
        cv2.putText(view,label,(x+5,y+15),0,.48,(18,22,28),1,cv2.LINE_AA)
    row = np.full((46,800,3),(36,28,25),np.uint8)
    cv2.putText(row,title,(16,30),0,.64,(238,240,244),2,cv2.LINE_AA)
    return np.vstack((row,view))


def preview(pair, balls, people, aim, live, seconds, latency):
    colors = dict(lime=(103,239,146), yellow=(55,214,255), other=(186,186,186),
                  unknown=(236,184,152))
    n = sum(b["id"]!=10 for b in balls)
    left = panel(pair[0][2], f"OVERHEAD     {n} balls    /    {len(balls)-n} pockets",
                 [(b["box"],b["label"],(244,220,112) if b["id"]!=10 else (178,176,168))
                  for b in balls])
    right = panel(pair[1][2], "ANGLE     Possible aim    " + (aim or "uncertain").upper(),
                  [(p["box"],p["kit"].title(),colors[p["kit"]]) for p in people])
    foot = np.full((44,1600,3),(25,20,19),np.uint8)
    mode = ("CAMERAS   |   arrival gap %.0f ms" % (1000*abs(pair[0][1]-pair[1][1]))
            if live else "FILE REPLAY   |   independent inputs")
    cv2.putText(foot,f"{mode}      /      {seconds:.1f} s      /      inference {latency:.0f} ms",
                (16,28),0,.57,(218,219,222),1,cv2.LINE_AA)
    cv2.putText(foot,"DETECTION ONLY    /    SCORING OFF",(1204,28),0,.57,(84,215,249),1,cv2.LINE_AA)
    return np.vstack((np.hstack((left,right)),foot))


def run(args):
    live,sources = source_pair(args.overhead,args.angle)
    if not 0 < args.fps <= 60 or min(args.starts)<0 or args.seconds<0 or args.max_gap_ms<=0:
        raise ValueError("Check rate, duration, starts and arrival gap")
    if live and any(args.starts):
        raise ValueError("Start offsets require recordings")
    if args.headless and (not args.out or not args.seconds):
        raise ValueError("Use --out and a positive --seconds for a headless test")
    if args.out:
        args.out.mkdir(parents=True,exist_ok=False)
    from detector import Detector, RACKS
    from live_players import PlayerStream
    import torch
    torch.set_num_threads(3)
    cv2.setNumThreads(2)
    device = "cpu" if args.cpu or not torch.cuda.is_available() else 0
    detector = Detector(RACKS,device=device)
    players = PlayerStream(device,args.joint,args.original_timing)
    backend = cv2.CAP_DSHOW if args.backend=="dshow" else cv2.CAP_MSMF
    streams = []
    writer = log = None
    title = "Sharks | Two-camera check | Q to exit"
    count = 0
    from collections import deque
    elapsed = deque(maxlen=600)
    previous = (-1,-1)
    try:
        for source,start in zip(sources,args.starts):
            streams.append(Camera(source,backend) if live else Clip(source,start))
        if args.out:
            log = (args.out/"detections.jsonl").open("x")
            writer = cv2.VideoWriter(str(args.out/"preview.mp4"),cv2.VideoWriter_fourcc(*"mp4v"),
                                     args.fps,(1600,540))
            if not writer.isOpened():
                raise IOError("Cannot create preview")
        if not args.headless:
            cv2.namedWindow(title,cv2.WINDOW_NORMAL)
            cv2.resizeWindow(title,1280,432)
        start_time = next_due = time.monotonic()
        waiting_since = None
        while True:
            now = time.monotonic()
            t = now-start_time if live else count/args.fps
            if args.seconds and t>=args.seconds:
                break
            if not args.headless and cv2.waitKey(1)&255 in (27,ord("q")):
                break
            if live:
                for stream in streams:
                    if stream.failed:
                        raise IOError(stream.failed)
                if now<next_due:
                    time.sleep(.002)
                    continue
                pair = tuple(stream.last for stream in streams)
                if not usable(pair,previous,now,args.max_gap_ms/1000):
                    if waiting_since is None:
                        waiting_since = now
                    if now-waiting_since>10:
                        raise TimeoutError("No fresh camera pair. Check device numbers and frame rates")
                    if not args.headless and now-waiting_since>.5:
                        blank = np.zeros((540,1600,3),np.uint8)
                        cv2.putText(blank,"Waiting for both cameras",(520,263),0,1,(190,210,227),2)
                        cv2.imshow(title,blank)
                    time.sleep(.01)
                    continue
                waiting_since = None
                previous = tuple(f[0] for f in pair)
                next_due = now + 1/args.fps
            else:
                try:
                    pair = (streams[0].sample(t),streams[1].sample(t))
                except EOFError:
                    if not count or args.seconds:
                        raise
                    break
            started = time.monotonic()
            result = detector.predict(pair[0][2])
            balls = [dict(id=int(k),label=result.names[int(k)].replace("_ball",""),
                          confidence=conf,box=box) for *box,conf,k in result.boxes.data.tolist()]
            people,aim = players.update(pair[1][2], pair[1][1])
            latency = (time.monotonic()-started)*1000
            elapsed.append(latency)
            screen = preview(pair,balls,people,aim,live,t,latency)
            if log:
                if screen.shape != (540,1600,3):
                    raise ValueError("Incorrect preview frame dimensions")
                writer.write(screen)
                log.write(json.dumps(dict(sample=count,seconds=t,mode="camera" if live else "file",
                    frame_ids=[f[0] for f in pair], source_seconds=[f[1]-start_time if live else f[1] for f in pair],
                    inference_ms=latency, balls=balls, people=people, possible_aim=aim))+"\n")
            if not args.headless:
                cv2.imshow(title,screen)
            count += 1
            if count%30==0:
                print(count,"pairs",round(latency),"ms",flush=True)
        if count==0:
            raise RuntimeError("No pairs processed")
        print(count,"pairs, recent median inference ms", round(float(np.median(elapsed)),1))
    finally:
        for stream in streams:
            stream.close()
        if writer is not None:
            writer.release()
        if log:
            log.close()
        if not args.headless:
            cv2.destroyAllWindows()
    if args.out:
        check = cv2.VideoCapture(str(args.out/"preview.mp4"))
        try:
            if not check.isOpened() or int(check.get(cv2.CAP_PROP_FRAME_COUNT)) != count:
                raise IOError("Incomplete preview. Check the video encoder and available space")
        finally:
            check.release()


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--overhead",required=True,help="Overhead camera index or local recording")
    p.add_argument("--angle",required=True,help="Player camera index or local recording")
    p.add_argument("--backend",choices=["dshow","msmf"],default="dshow")
    p.add_argument("--joint",type=Path,help="Experimental one-pass player weights")
    p.add_argument("--original-timing",action="store_true",help="Use the prior v3 averaging rule")
    p.add_argument("--starts",nargs=2,type=float,default=(0,0))
    p.add_argument("--seconds",type=float,default=0)
    p.add_argument("--fps",type=float,default=6)
    p.add_argument("--max-gap-ms",type=float,default=120)
    p.add_argument("--out",type=Path,help="Opt in to saved video and detections in a fresh folder")
    p.add_argument("--headless",action="store_true")
    p.add_argument("--cpu",action="store_true")
    run(p.parse_args())
