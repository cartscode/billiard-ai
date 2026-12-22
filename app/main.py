import os
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from fastapi import FastAPI, File, Query, UploadFile
from fastapi.responses import FileResponse
from ultralytics import YOLO

MODEL_PATH = Path(__file__).resolve().parents[1] / os.getenv("BILLIARD_WEIGHTS", "models/9ball.pt")
DEVICE = 0 if torch.cuda.is_available() else "cpu"
IMGSZ = 960  # same size as training

app = FastAPI()
model = YOLO(MODEL_PATH)
STATIC = Path(__file__).parent / "static"


@app.post("/predict")
async def predict(file: UploadFile = File(...), conf: float = Query(0.25)):
    data = await file.read()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    t0 = time.perf_counter()
    r = model.predict(img, imgsz=IMGSZ, conf=conf, device=DEVICE, verbose=False)[0]
    ms = (time.perf_counter() - t0) * 1000
    dets = [
        {"cls": int(k), "name": model.names[int(k)], "conf": round(c, 3), "box": b}
        for b, c, k in zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())
    ]
    return {"ms": round(ms, 1), "detections": dets}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
