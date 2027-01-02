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


def test_green_lamps_pink_lamps_and_grey_colour_are_in_the_training_set():
    """The held-out weak spots of the first light model: 88 % in green light and 93 % in washed-out colour."""
    im = picture()
    green = pink = grey = 0
    for seed in range(200):
        out = relight(im, np.random.default_rng(seed)).astype(float)
        b, g, r = out[:40].reshape(-1, 3).mean(0)
        cast = (g / np.sqrt(b * r)) / (120 / np.sqrt(140 * 95))
        green += cast > 1.12
        pink += cast < 0.9
        ball = out[55:65, 95:105].reshape(-1, 3).mean(0)
        grey += (ball.max() - ball.min()) / ball.max() < 0.6  # the ball itself has 0.87
    assert green >= 10 and pink >= 10 and grey >= 15


def test_haze_that_makes_black_look_grey_is_in_the_training_set():
    """The black 8 was lost in haze: no training picture had a raised black level."""
    im = picture()
    im[50:70, 150:170] = 12  # the 8
    lifted = sum(relight(im, np.random.default_rng(seed))[55:65, 155:165].mean() > 45 for seed in range(200))
    assert lifted >= 15
