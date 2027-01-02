"""The models retrained for other light: which file is used, and that the training can be repeated."""

import csv
import inspect
import types

import cv2
import numpy as np
import torch
from ultralytics.engine.results import Results

from scripts import fit_jerseys, train_light


def test_the_desk_reads_shirts_with_the_model_trained_for_other_light():
    assert fit_jerseys.MODEL.name == "jerseys-hall.npz" and fit_jerseys.MODEL.is_file()
    first = fit_jerseys.MODEL.with_name("jerseys.npz")
    with np.load(first) as a, np.load(fit_jerseys.MODEL) as b:  # every person of the first model is still in it
        assert len(b["x"]) == 16 * len(a["x"]) and (b["y"][::16] == a["y"]).all()


def test_shirts_are_learned_from_reviewed_people_in_changed_light(tmp_path):
    frames = tmp_path / "frames"
    frames.mkdir()
    picture = np.full((1080, 1920, 3), 90, np.uint8)
    picture[300:700, 300:500] = (40, 220, 190)
    cv2.imwrite(str(frames / "0.jpg"), picture)
    rows = [("120", "train", 300, 300, 500, 700, "lime", 0), ("480", "test", 300, 300, 500, 700, "lime", 0)]
    table = tmp_path / "labels.csv"
    with table.open("w", newline="") as f:
        csv.writer(f).writerows([("frame", "split", "left", "top", "right", "bottom", "kit", "aiming"), *rows])
    train_light.shirts(frames, table, tmp_path / "out.npz", copies=4)
    with np.load(tmp_path / "out.npz") as a:
        assert len(a["x"]) == 4 and set(a["y"]) == {1}  # the test person is not learned
        assert len(np.unique(a["x"], axis=0)) > 1


def test_the_ball_benchmark_measures_the_models_in_use(tmp_path, monkeypatch):
    from desk_config import DEFAULTS
    from qa import shotlog_balls
    from scripts.detector import STRIPES, ROOT

    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    cv2.imwrite(str(tmp_path / "images/a.jpg"), np.zeros((90, 160, 3), np.uint8))
    (tmp_path / "labels/a.txt").write_text("")
    used = []

    class Blind:
        def __init__(self, weights, stripe=None):
            used.append(weights)

        def predict(self, frame):
            return Results(frame, "a", {}, boxes=torch.zeros((0, 6)))

    monkeypatch.setattr(shotlog_balls, "Detector", Blind)
    found = shotlog_balls.evaluate(tmp_path)
    assert used == [ROOT / "models" / DEFAULTS["model"]] and found["detector"] == DEFAULTS["model"]
    assert found["stripe"] == STRIPES[used[0]].name


def test_the_people_benchmark_measures_the_side_model_in_use():
    from playertrain.models import SIDE
    from qa import shotlog_people

    assert inspect.signature(shotlog_people.evaluate).parameters["weights"].default == SIDE


def test_a_yellow_ball_on_a_screen_does_not_make_the_real_one_doubtful(monkeypatch):
    """Two sure boxes with one number are doubtful, but a marked screen is no second ball."""
    from scripts import detector as d

    frame = np.full((400, 800, 3), 90, np.uint8)
    boxes = torch.tensor([[100, 200, 120, 220, 0.9, 0], [700, 200, 720, 220, 0.9, 0]])
    net = types.SimpleNamespace(names={0: "1_ball", 8: "9_ball"}, predict=lambda *a, **k: [Results(frame, "a", {0: "1_ball", 8: "9_ball"}, boxes=boxes)])
    monkeypatch.setattr(d, "YOLO", lambda path: net)
    model = d.Detector(device="cpu", use_stripe=True)
    model.stripe = lambda tiles: torch.tensor([[9.0, -9.0]] * len(tiles))
    assert len(model.predict(frame).unsure) > 0
    model.outside = lambda box: box[0] < 0.8
    found = model.predict(frame)
    assert found.boxes.cls.tolist() == [0] and not found.unsure
