"""Small offline checks for the packaged inference path."""
import unittest
from unittest.mock import Mock, patch

import numpy as np
import torch
from ultralytics.engine.results import Results

from scripts.detector import Detector, select
from scripts.yellow import crop
from scripts.in_play import in_play


class DetectionTests(unittest.TestCase):
    @patch("scripts.detector.YOLO")
    def test_screen_copy_cannot_suppress_the_table_ball(self, yolo):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        boxes = torch.tensor([[10, 30, 30, 50, .99, 2], [140, 30, 160, 50, .73, 2]])
        yolo.return_value.predict.return_value = [Results(frame, "frame", {2: "3_ball"}, boxes=boxes)]
        model = Detector(device="cpu")
        model.outside = lambda box: box[0] > .5
        assert model.predict(frame).boxes.xyxy.tolist() == [[140, 30, 160, 50]]

    def test_pocket_center_rule(self):
        rows = [[10, .5, .5, .10, .20], [3, .51, .51, .02, .03],
                [4, .54, .58, .02, .03], [5, .56, .5, .02, .03]]
        self.assertEqual(in_play(rows).tolist(), [True, False, True, True])
        self.assertTrue(in_play(rows[1:]).all())
        self.assertEqual(in_play([]).tolist(), [])

    @patch("scripts.detector.YOLO")
    def test_candidate_can_use_stripe_classifier_without_replacing_defaults(self, _):
        legacy = Detector("models/9ball.pt", device="cpu")
        self.assertIsNone(legacy.stripe)
        candidate = Detector("models/9ball.pt", device="cpu", use_stripe=True)
        self.assertFalse(candidate.stripe.training)

    def test_merge_by_position_and_id(self):
        a = [5, 5, 25, 25, .9, 0]
        b = [25, 5, 45, 25, .8, 8]
        self.assertEqual(select([[6, 6, 24, 24, .85, 8], b, a, [50, 5, 70, 25, .7, 0]]), [a, b])

    def test_pockets_survive_overlap_with_balls(self):
        rows = [[40 * i, 0, 40 * i + 30, 30, .99 - i / 100, 10] for i in range(7)]
        ball = [0, 0, 25, 25, .85, 3]
        self.assertEqual(select([ball] + rows), rows[:6] + [ball])

    def test_edge_crop(self):
        self.assertEqual(crop(np.zeros((720, 1280, 3), np.uint8), 1, 1).shape, (40, 40, 3))

    def test_empty_and_duplicate_yellow_predictions(self):
        model = Detector.__new__(Detector)
        model.model = Mock()
        model.device = "cpu"
        model.stripe = Mock()
        frame = np.zeros((60, 100, 3), np.uint8)
        def result(rows):
            return [Results(frame, "fixture", {0: "1_ball", 8: "9_ball"},
                            boxes=torch.tensor(rows, dtype=torch.float32).reshape(-1, 6))]
        model.model.predict.return_value = result([])
        self.assertEqual(len(model.predict(frame).boxes), 0)
        model.stripe.assert_not_called()
        model.model.predict.return_value = result([[0, 0, 20, 20, .8, 8], [40, 0, 60, 20, .9, 8]])
        model.stripe.return_value = torch.tensor([[1, 0], [0, 1]] * 2)
        self.assertEqual(model.predict(frame).boxes.cls.tolist(), [8, 0])


if __name__ == "__main__":
    unittest.main()
