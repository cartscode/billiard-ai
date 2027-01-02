"""The scoring of ball models counts what it says."""

import numpy as np

from scripts.score_light import EXAM, LIGHT, UNSEEN, compare

A, B = [0, 0.3, 0.3, 0.02, 0.03], [8, 0.6, 0.6, 0.02, 0.03]


def test_right_wrong_name_missed_and_extra():
    said = [A, [0, 0.6, 0.6, 0.02, 0.03], [4, 0.9, 0.9, 0.02, 0.03]]
    assert compare(np.array([A, B]), np.array(said)).tolist() == [1, 1, 0, 1]
    assert compare(np.array([A, B]), np.empty((0, 5))).tolist() == [0, 0, 2, 0]


def test_a_box_beside_the_ball_does_not_count():
    assert compare(np.array([A]), np.array([[0, 0.315, 0.3, 0.02, 0.03]])).tolist() == [0, 0, 1, 1]


def test_every_kind_of_light_keeps_the_picture_shape():
    im = np.full((90, 160, 3), 120, np.uint8)
    for change in (LIGHT | EXAM | UNSEEN).values():
        assert change(im).shape == im.shape and change(im).dtype == np.uint8


def test_the_exam_has_kinds_of_light_that_training_never_sees():
    """Green, grey and compressed pictures are trained now, so the exam needs other ones."""
    im = np.random.default_rng(0).integers(40, 200, (90, 160, 3), np.uint8)
    assert set(UNSEEN) == {"glare", "moving", "small_camera"}
    for change in UNSEEN.values():
        assert change(im).shape == im.shape and change(im).dtype == np.uint8 and not np.array_equal(change(im), im)
