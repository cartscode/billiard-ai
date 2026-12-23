import tempfile
import unittest
from pathlib import Path

from local import prepare
from scripts.shot_tracker import ShotTracker


def ball(label, x, conf=0.9):
    return {"class": label, "bbox": [x-0.007, .4, x+0.007, .42], "conf": conf}


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker = ShotTracker()
        self.tracker.update([ball("1_ball", .2), ball("9_ball", .6)], 0)

    def test_duplicate_yellow_labels_keep_both_tracks(self):
        for i in range(1, 5):
            self.tracker.update([ball("9_ball", .601), ball("9_ball", .201, .6)], i/10)
        self.assertEqual(set(self.tracker.tracks), {"1_ball", "9_ball"})
        self.assertAlmostEqual(self.tracker.tracks["1_ball"].pos[0], .201)
        self.assertEqual(self.tracker.tracks["1_ball"].missed, 0)
        self.assertAlmostEqual(self.tracker.tracks["9_ball"].pos[0], .601)

    def test_single_position_does_not_count_twice(self):
        self.tracker.update([ball("9_ball", .6), ball("1_ball", .601)], .1)
        self.assertEqual(self.tracker.tracks["1_ball"].missed, 1)
        self.assertEqual(self.tracker.tracks["9_ball"].missed, 0)

    def test_moving_yellow_and_low_confidence(self):
        self.tracker.update([ball("1_ball", .35), ball("9_ball", .6, .15)], .1)
        self.assertAlmostEqual(self.tracker.tracks["1_ball"].pos[0], .35)
        self.assertEqual(self.tracker.tracks["9_ball"].missed, 1)

    def test_other_balls_keep_highest_confidence(self):
        self.tracker.update([ball("2_ball", .5), ball("2_ball", .4, .6)], .1)
        self.assertAlmostEqual(self.tracker.tracks["2_ball"].pos[0], .5)

    def test_crossing_tracks_do_not_steal_detections(self):
        self.tracker.update([ball("6_ball", .4), ball("5_ball", .38)], .1)
        self.tracker.update([ball("5_ball", .401), ball("6_ball", .44)], .2)
        for name, x in [("5_ball", .401), ("6_ball", .44)]:
            track = self.tracker.tracks[name]
            self.assertAlmostEqual(track.pos[0], x)
            self.assertEqual(track.missed, 0)


class DataTests(unittest.TestCase):
    def test_prepare_preserves_existing_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            dest = source / "copy"
            for split in ["train", "valid", "test"]:
                for folder in ["images", "labels"]:
                    (source / split / folder).mkdir(parents=True)
                (source / split / "images/1.jpg").write_bytes(b"fixture")
                (source / split / "labels/1.txt").write_text("8 .5 .5 .1 .1")
            self.assertEqual(prepare(source, dest)["valid"], (1, 1))
            (dest / "valid/labels/1.txt").write_text("local change")
            with self.assertRaises(SystemExit):
                prepare(source, dest)
            self.assertEqual((dest / "valid/labels/1.txt").read_text(), "local change")
            self.assertEqual((source / "valid/labels/1.txt").read_text(), "8 .5 .5 .1 .1")

    def test_unpaired_data_aborts(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "copy"
            with self.assertRaises(ValueError):
                prepare(Path(tmp), dest)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
