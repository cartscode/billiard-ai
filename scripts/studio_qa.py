"""Exercise the match desk using local footage and isolated match data.
Run from the project root with python -m scripts.studio_qa 1 (or 2, 3).
"""

import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from PIL import Image

import App
import arena_capture
import matchdesk as desk


def run(cycle, root):
    directory = root / f"cycle{cycle}"
    checkpoint = directory / "weights/best.pt"
    assert checkpoint.is_file()
    c = App.app.test_client()
    report = {"cycle": cycle}

    def state():
        return c.get("/desk/state").get_json()

    def post(op, **kwargs):
        response = c.post("/desk/action", json=dict(op=op, **kwargs))
        assert response.status_code == 200, response.get_data(as_text=True)

    def wait(until):
        deadline = time.monotonic() + 130
        seen = []
        while True:
            d = state()
            assert time.monotonic() < deadline, d["status"]
            if d["match"] and (not seen or seen[-1] != d["match"]["phase"]):
                seen.append(d["match"]["phase"])
            if not d["running"] or d.get("seconds", 0) >= until:
                break
            time.sleep(0.1)
        post("stop")
        while state()["running"]:
            assert time.monotonic() < deadline
            time.sleep(0.1)
        assert "error" not in state()["status"].lower(), state()["status"]
        assert c.get("/desk/image/frame").status_code == 200
        return seen

    top = "20260708 Hadley vs Dennis.mp4"
    side = "2026-12-23 20-50-30.mp4"
    assert c.get("/desk/broadcast").status_code == 200
    assert c.get("/").status_code == 200
    photo = io.BytesIO()
    Image.new("RGB", (160, 180), (20, 90, 130)).save(photo, format="JPEG")
    pic = c.post(
        "/desk/photo", headers={"X-Desk": "portrait"}, data=photo.getvalue()
    ).json["photo"]
    assert c.get("/desk/photo/" + pic).status_code == 200
    players = []
    for name, kit in [("Test A", "lime"), ("Test B", "yellow")]:
        players.append(
            c.post(
                "/desk/profile", json=dict(name=name, kit=kit, photo=pic, team="QA")
            ).json
        )
    post("scan", sources=[side], start=2208)
    wait(2212)
    report["jerseys"] = sorted(state()["kits"])
    assert set(report["jerseys"]) == {"lime", "yellow"}
    c.post("/desk/labels", json={"clean": True})
    assert state()["labels"]["clean"]
    post("start", confirmed=True, sources=[top], start=21, arm=True, players=players)
    report["phases"] = wait(28)
    m = state()["match"]
    report["lift_seconds"] = m.get("started_at")
    print(report, flush=True)
    assert report["phases"] == ["waiting", "preparing", "playing"]
    assert 25.5 <= m["started_at"] <= 27.5 and not m["shots"]
    c.post("/desk/labels", json={"clean": False, "paths": True, "confidence": True})
    post(
        "start",
        confirmed=True,
        sources=[top],
        start=197,
        break_start=False,
        players=players,
    )
    wait(206)
    m = state()["match"]
    assert len(m["shots"]) == 1 and m["shots"][0]["balls"] == "1"
    shot = m["shots"][0]
    report["pot_at"] = shot["time"]
    assert shot["clip"] and shot["duration"] > 0 and shot["confidence"] > 0
    assert c.get(f"/desk/media/{m['key']}/{shot['clip']}/0").mimetype == "image/jpeg"
    report["frames_saved"] = len(shot["clip_times"])
    report["measured_fps"] = state()["metrics"]["fps"]
    assert shot["paths"] and "1" == shot["balls"]
    post("shot", key=m["key"], kind="Scratch", pots=[9])
    assert state()["match"]["hand"] and 9 in state()["match"]["remaining"]
    post("shot", key=m["key"], kind="Legal", pots=[9])
    m = state()["match"]
    assert m["phase"] == "break" and m["score"] == [0, 1]
    book = load_workbook(io.BytesIO(c.get("/desk/excel/" + m["key"]).data))
    assert len(book.sheetnames) == 6 and book["Fouls"]["E2"].value == "Scratch"
    assert c.get("/desk/career/" + players[1]["id"]).json["totals"]["racks"] == 1
    report.update(commercial=m["phase"], excel=len(book.sheetnames), passed=True)
    (directory / "studio_qa.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    cycle = int(sys.argv[1])
    root = Path(os.getenv("STANCE_ROOT", "runs/broadcast30"))
    weight = root / f"cycle{cycle}" / "weights/best.pt"
    arena_capture.networks()
    original = arena_capture.YOLO
    with tempfile.TemporaryDirectory() as temp:
        desk.STORE = Path(temp)
        with patch.object(
            arena_capture,
            "YOLO",
            side_effect=lambda p: original(
                str(weight) if Path(p).name == "arena-stance.pt" else p
            ),
        ):
            run(cycle, root)
