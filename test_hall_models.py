"""The models retrained for other light: which file is used, and that the training can be repeated."""

import csv

import cv2
import numpy as np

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
