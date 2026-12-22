import time
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Query, UploadFile
from fastapi.responses import FileResponse
from scripts.detector import CONF, Detector

app = FastAPI()
model = Detector()
STATIC = Path(__file__).parent / "static"


@app.post("/predict")
async def predict(file: UploadFile = File(...), conf: float = Query(CONF, ge=0, le=1)):
    data = await file.read()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    t0 = time.perf_counter()
    r = model.predict(img, conf=conf)
    ms = (time.perf_counter() - t0) * 1000
    dets = [
        {"cls": int(k), "name": model.names[int(k)], "conf": round(c, 3), "box": b}
        for b, c, k in zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist())
    ]
    return {"ms": round(ms, 1), "detections": dets}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
