"""The desk offers the ball model trained for other light, with the 1-or-9 check that belongs to it."""

from pathlib import Path

import pytest

import scripts.detector as detector
from desk_config import CHOICES, DEFAULTS, settings

MODELS = Path(__file__).parent / "models"


def test_every_model_on_offer_is_there():
    assert {"9ball-hall.pt", "9ball-light.pt"} <= set(CHOICES["model"][1])
    for name in CHOICES["model"][1]:
        assert (MODELS / name).is_file(), name


def test_new_matches_use_the_newest_model_and_saved_settings_keep_theirs():
    assert DEFAULTS["model"] == "9ball-hall.pt"
    for older in ("9ball-light.pt", "9ball-full60.pt"):
        assert settings(DEFAULTS | {"model": older})["model"] == older


@pytest.mark.parametrize("model, check", [("9ball-hall.pt", "yellow-hall.pt"), ("9ball-light.pt", "yellow-light.pt"), ("9ball-full60.pt", "yellow.pt"),
                                          ("9ball-racks.pt", "yellow.pt")])
def test_each_ball_model_gets_its_own_yellow_check(monkeypatch, model, check):
    loaded, load = [], detector.torch.load
    monkeypatch.setattr(detector.torch, "load", lambda path, **k: loaded.append(Path(path).name) or load(path, **k))
    found = detector.Detector("models/" + model, "cpu")
    assert found.stripe is not None and check in loaded


@pytest.mark.parametrize("model", ["9ball-hall.pt", "9ball-light.pt"])
def test_the_light_models_are_refused_at_a_size_too_small_for_them(model):
    with pytest.raises(ValueError, match="960"):
        settings(DEFAULTS | {"size": "640", "model": model})
    assert settings(DEFAULTS | {"size": "640", "model": "9ball-full60.pt"})["size"] == "640"


def test_a_shared_model_file_does_not_name_the_computer_it_was_trained_on(tmp_path):
    import torch

    from scripts.train_light import without_paths

    path = tmp_path / "m.pt"
    torch.save(dict(train_args=dict(data=r"C:\Users\someone\x\data.yaml", project="/home/someone/x", save_dir=None, epochs=3)), path)
    without_paths(path)
    assert torch.load(path, weights_only=False)["train_args"] == dict(data="data.yaml", project="x", save_dir=None, epochs=3)
    for name in ("9ball-light.pt", "9ball-hall.pt", "yellow-hall.pt"):
        assert b"someone" not in (MODELS / name).read_bytes() and b"\\Users\\" not in (MODELS / name).read_bytes()
