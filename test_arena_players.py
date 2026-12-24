import unittest
from scripts.player_tracks import PlayerTracks, suggest, clean
from scripts.calibrate_players import evaluate


def person(x=10,kit=(.05,.90,.05),aim=.8):
    return dict(box=[x,10,x+90,110],kit_scores=kit,aim=aim)


class PlayerTests(unittest.TestCase):
    def test_same_kit_nested_box(self):
        small=dict(person(),box=[15,32,60,90])
        self.assertEqual(clean([small,person()]),[person()])

    def test_one_identity_per_kit(self):
        selected,who=suggest([person(),person(300)],.6,.6)
        self.assertEqual([d["kit"] for d in selected],["lime","unknown"])
        self.assertEqual(who,"lime")

    def test_competing_players_and_staff(self):
        yellow=person(300,(0,.01,.99))
        self.assertIsNone(suggest([person(),yellow],.6,.6)[1])
        self.assertIsNone(suggest([person(400,(1,0,0))],.6,.6)[1])
        self.assertIsNone(suggest([],.6,.6)[1])

    def test_continuity_and_reset(self):
        tracker=PlayerTracks()
        first=tracker.update([person()],0)[0]
        second=tracker.update([person(15,aim=.2)],1/6)[0]
        self.assertEqual(first["track"],second["track"])
        self.assertAlmostEqual(second["aim"],.5)
        self.assertFalse(tracker.update([],2/6))
        self.assertNotEqual(first["track"],tracker.update([person()],3)[0]["track"])

    def test_wrong_kit_counts_as_both_miss_and_bad_suggestion(self):
        metrics=evaluate([([person()],"yellow"),([person()],"lime"),([],None)],.6,.6)
        self.assertEqual(metrics["wrong_player"],1)
        self.assertEqual(metrics["precision"],.5)
        self.assertEqual(metrics["recall"],.5)
