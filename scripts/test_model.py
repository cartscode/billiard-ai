from ultralytics import YOLO

model = YOLO("yolo26n.pt")  # auto-downloads on first run
results = model("https://ultralytics.com/images/bus.jpg")
results[0].save("runs/test_bus.jpg")
print("Detected:", len(results[0].boxes), "objects")