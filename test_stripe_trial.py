import cv2
import numpy as np
import pytest

from scripts.stripe_trial import load, rank


def write_pair(folder, value=120):
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    assert cv2.imwrite(str(folder / "images" / "shot.jpg"), np.full((64, 128, 3), value, np.uint8))
    label = folder / "labels" / "shot.txt"
    label.write_text("0 .2 .5 .1 .1\n8 .6 .5 .1 .1\n")
    return label


def test_cross_split_leakage_rejected_even_when_renamed(tmp_path):
    seen = {}
    write_pair(tmp_path / "train")
    _, targets, info = load(tmp_path / "train", seen)
    assert targets == [0, 1] and info["images"] == 1
    valid = tmp_path / "valid"
    write_pair(valid)
    for path in list(valid.glob("*/*")):
        path.rename(path.with_name("different" + path.suffix))
    with pytest.raises(ValueError, match="Repeated pixels"):
        load(valid, seen)


@pytest.mark.parametrize("row", ["0 .2 .5 .1 .1", "0 nan .5 .1 .1", "11 .2 .5 .1 .1"])
def test_invalid_training_annotations(tmp_path, row):
    label = write_pair(tmp_path)
    label.write_text(label.read_text() + row + "\n")
    with pytest.raises(ValueError):
        load(tmp_path, {})


def test_normal_image_regression_outweighs_improved_stress_score():
    good = [[20, 0], [0, 50]]
    bad = [[20, 0], [1, 49]]
    assert rank(dict(normal=good, noisy=bad)) < rank(dict(normal=bad, noisy=good))
