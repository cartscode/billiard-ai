import cv2
from pathlib import Path

VIDEOS_DIR = Path("videos")
OUT_DIR = Path("dataset/to_label")
EVERY_SEC = 9  # save 1 frame every 9 seconds

for split in ("train", "valid", "test"):
    (OUT_DIR / split).mkdir(parents=True, exist_ok=True)

videos = [p for p in VIDEOS_DIR.iterdir()
          if p.suffix.lower() in (".mp4", ".mkv", ".avi", ".mov", ".webm")]
if not videos:
    raise SystemExit("No video found in videos/")

video = videos[0]
print("Using:", video.name)

cap = cv2.VideoCapture(str(video))
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
fps = cap.get(cv2.CAP_PROP_FPS)
if fps <= 0:
    raise SystemExit("Could not read the video FPS")
print(f"Total frames: {total}, FPS: {fps:.1f}")

step = round(fps * EVERY_SEC)
i = saved = 0
while cap.grab():
    if i % step == 0:
        ok, frame = cap.retrieve()
        if ok:
            minute = i / fps / 60
            split = "train" if minute < 40 else "valid" if minute < 50 else "test"
            cv2.imwrite(str(OUT_DIR / split / f"{video.stem}_{i:06d}.jpg"), frame)
            saved += 1
    i += 1

cap.release()
print("Saved", saved, "frames to", OUT_DIR)