"""Training pictures get varied light, and the balls stay where they were."""

import numpy as np

from scripts.relight import relight


def picture():
    im = np.full((120, 200, 3), (140, 120, 95), np.uint8)  # blue-grey cloth, BGR
    im[50:70, 90:110] = (30, 200, 230)  # a yellow ball
    return im


def test_light_changes_in_colour_and_level_but_not_in_shape():
    im = picture()
    warm = level = 0
    for seed in range(60):
        out = relight(im, np.random.default_rng(seed))
        assert out.shape == im.shape and out.dtype == np.uint8
        b, g, r = out[:40].reshape(-1, 3).mean(0)
        ratio = (r / b) / (95 / 140)
        warm += ratio > 1.2
        level += g < 80
    assert warm >= 5 and level >= 5  # the audit's failing cases are really in the training set


def test_some_pictures_stay_as_they_are():
    im = picture()
    same = sum(np.array_equal(relight(im, np.random.default_rng(s)), im) for s in range(100))
    assert 5 <= same <= 35


def test_the_same_seed_gives_the_same_picture_and_the_original_is_kept():
    im = picture()
    a, b = (relight(im, np.random.default_rng(7)) for _ in range(2))
    assert np.array_equal(a, b) and np.array_equal(im, picture())
