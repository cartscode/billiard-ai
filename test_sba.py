import json

import pytest
from flask import Flask

from sba_review import bp
from scripts import sba_replay as replay
from scripts import sba_training as t


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "DATA", tmp_path)
    for split in t.SPLITS:
        folder = tmp_path / split
        (folder / "images").mkdir(parents=True)
        (folder / "images/1.jpg").write_bytes(b"sample")
        m = dict(
            session=split,
            split=split,
            match_id=split,
            input_hash=split,
            model_hash="abc",
        )
        frames = [
            {"frame": n, "boxes": [{"class": "1_ball", "bbox": [0, 0, 0.5, 0.5]}]}
            for n in (1, 2, 3)
        ]
        for key, value in dict(
            manifest=m,
            frames=frames,
            events=[dict(event_id="e", event_type="OCCLUDED")],
        ).items():
            (folder / (key + ".json")).write_text(json.dumps(value))
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def test_reviews(desk):
    url = "/sba/review/train"
    assert (
        desk.post(
            url, json=dict(item="e", status="CORRECTED", decision="unknown")
        ).status_code
        == 400
    )
    for status in ("ACCEPTED", "REJECTED", "CORRECTED"):
        assert (
            desk.post(
                url, json=dict(item="e", status=status, decision="SHOT_CANDIDATE")
            ).status_code
            == 200
        )
    data = desk.get("/sba/session/train").get_json()
    assert data["reviews"]["e"]["decision"] == "SHOT_CANDIDATE"
    assert data["events"][0]["event_type"] == "OCCLUDED"
    with t.db() as con:
        assert con.execute("select count(*) from audit").fetchone()[0] == 3


def test_export(desk):
    with pytest.raises(ValueError, match="Missing reviewed"):
        t.export("v1")
    for split in t.SPLITS:
        t.review(split, "1", "ACCEPTED", None)
        t.review(split, "2", "REJECTED", None)
    t.review("train", "1", "CORRECTED", [{"class": "2_ball", "bbox": [0, 0, 1, 1]}])
    path = t.export("v1").parent
    assert len(list(path.glob("labels/*/*.txt"))) == 3
    assert (path / "labels/train/train_1.txt").read_text().startswith("1 0.5 0.5")
    with pytest.raises(ValueError, match="new export"):
        t.export("v1")


@pytest.mark.parametrize("field", ["match_id", "session", "input_hash"])
def test_isolation(field):
    a = dict(match_id="a", session="a", input_hash="a", split="train")
    b = dict(match_id="b", session="b", input_hash="b", split="test")
    b[field] = a[field]
    with pytest.raises(ValueError, match="leakage"):
        t.partition([a, b])


def test_geometry(tmp_path):
    pockets = [
        {
            "class": "pocket",
            "bbox": [x - 0.01, y - 0.01, x + 0.01, y + 0.01],
            "conf": 0.99,
        }
        for x in (0.1, 0.5, 0.9)
        for y in (0.1, 0.9)
    ]
    rows = [
        (
            i / 30,
            pockets
            + (
                [{"class": "1_ball", "bbox": [0.14, 0.14, 0.16, 0.16], "conf": 0.99}]
                if i < 40
                else []
            ),
        )
        for i in range(120)
    ]
    cal = replay.calibrate(rows)
    assert replay.project(cal["homography"], [0.5, 0.5]) == [1, 0.5]
    events = replay.timeline(
        rows, cal, dict(match_id="m", rack_id=1, model="test"), tmp_path
    )
    assert not any("POCKETED" in e["event_type"] for e in events)
