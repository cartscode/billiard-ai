import tempfile
import unittest
from pathlib import Path
import numpy as np
import cv2

from scripts.arena_live import Clip, preview, source_pair, usable


class LiveCheckTests(unittest.TestCase):
    def test_current_stance_catches_transition_without_changing_identity(self):
        from scripts.player_tracks import PlayerTracks, suggest
        from scripts.arena_timing import adjust_aim
        tracker = PlayerTracks()
        for i, value in enumerate((.1,.55,.87)):
            tracked = tracker.update([dict(box=[0,0,90,90],kit_scores=[0,.1,.9],aim=value)],i/6)
        self.assertIsNone(suggest(tracked,.5,.75)[1])
        corrected = adjust_aim(tracker,tracked,dict(type="recent",current=.8))
        self.assertEqual(suggest(corrected,.5,.75)[1],"yellow")
        self.assertEqual(corrected[0]["kit_scores"],tracked[0]["kit_scores"])
        self.assertEqual(adjust_aim(tracker,[],dict(type="recent",current=.8)),[])

    def test_timing_resets_after_signal_gap(self):
        from scripts.player_tracks import PlayerTracks
        from scripts.arena_timing import adjust_aim
        tracker = PlayerTracks()
        person = dict(box=[0,0,100,100],kit_scores=[0,.9,.1],aim=.98)
        tracker.update([person],0)
        people = tracker.update([dict(person,aim=.1)],1)
        self.assertAlmostEqual(adjust_aim(tracker,people,dict(type="recent",current=.8))[0]["aim"],.1)

    def test_reject_same_device_and_mixed_sources(self):
        self.assertEqual(source_pair("1","0"), (True,[1,0]))
        for args in [("1","01"),("0","one.mp4")]:
            with self.assertRaises(ValueError):
                source_pair(*args)

    def test_reject_same_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"one.mp4"
            path.touch()
            with self.assertRaises(ValueError):
                source_pair(str(path),str(path))

    def test_fresh_distinct_frames_required(self):
        pair = [(2,2.01,None),(3,2.05,None)]
        self.assertTrue(usable(pair,(1,2),2.1,.12))
        self.assertFalse(usable(pair,(2,2),2.1,.12))
        self.assertFalse(usable(pair,(1,3),2.1,.12))
        self.assertFalse(usable(pair,(1,2),2.1,.02))
        self.assertFalse(usable(pair,(1,2),3,.12))
        self.assertFalse(usable([None,pair[1]],(1,2),2.1,.12))

    def test_panel_roles(self):
        pair = [(1,1,np.full((90,160,3),value,dtype=np.uint8)) for value in (25,90)]
        image = preview(pair,[],[],None,True,2.5,40)
        self.assertEqual(image.shape,(540,1600,3))
        self.assertEqual(image[220,350,0],25)
        self.assertEqual(image[220,1200,0],90)

    def test_clip_seek_and_no_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"samples.avi"
            video = cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*"MJPG"),10,(100,80))
            try:
                for i in range(10):
                    video.write(np.full((80,100,3),i*20,np.uint8))
            finally:
                video.release()
            clip = Clip(path,.2)
            try:
                self.assertEqual(clip.sample(0)[0],2)
                self.assertEqual(clip.sample(.3)[0],5)
                with self.assertRaises(ValueError):
                    clip.sample(.3)
                with self.assertRaises(EOFError):
                    clip.sample(1)
            finally:
                clip.close()
