import unittest
from scripts.player_tracks import PlayerTracks, suggest, clean
from scripts.calibrate_players import evaluate


def person(x=10,kit=(.05,.90,.05),aim=.8):
    return dict(box=[x,10,x+90,110],kit_scores=kit,aim=aim)


class PlayerTests(unittest.TestCase):
    def test_dark_box_cannot_use_or_supply_pair_evidence(self):
        from scripts.shirt_color import distinct
        for levels in [(5,100),(100,5)]:
            pair = [dict(person(),light=levels[0]),
                    dict(person(300,(.02,.49,.49)),light=levels[1])]
            self.assertEqual(distinct(pair,1,23),pair)

    def test_distinct_jerseys_resolve_ambiguous_colors(self):
        from scripts.shirt_color import distinct
        ambiguous = person(300,(.05,.49,.46))
        stable = person(10,aim=.1)
        output = distinct([stable,ambiguous],1)
        self.assertEqual(suggest(output,.5,.75)[1],"yellow")
        self.assertEqual(ambiguous["kit_scores"],(.05,.49,.46))
        self.assertAlmostEqual(sum(output[1]["kit_scores"]),1.)
        self.assertEqual(output[1]["kit_scores"][0],.05)

    def test_pairing_needs_separate_confident_track(self):
        from scripts.shirt_color import distinct
        doubtful = person(30,(.1,.46,.44))
        for people in [[doubtful], [person(),doubtful],
                       [person(300,(.1,.6,.3)),doubtful], [person(),person(300,(.8,.1,.1))]]:
            self.assertEqual(distinct(people,1),people)

    def test_no_forced_color_when_other_jersey_absent(self):
        from scripts.shirt_color import distinct
        pair = [person(10,(0,1,0)),person(300,(.1,.9,0))]
        result = distinct(pair,1)
        self.assertEqual(result[1]["kit_scores"][2],0)
        self.assertAlmostEqual(sum(result[1]["kit_scores"]),1)

    def test_one_to_one_stance_matching(self):
        from scripts.fuse_players import fuse
        old = [person(10, aim=.2), person(30, aim=.3), person(300)]
        result = fuse(old, [person(11, aim=1)], .75)
        self.assertAlmostEqual(result[0]["aim"], .8)
        self.assertEqual(result[1:], old[1:])
        self.assertEqual(old[0]["aim"], .2)
        self.assertEqual(fuse([], [person()], .75), [])

    def test_stance_weights_and_order(self):
        from scripts.stance_players import blend
        from scripts.calibrate_stance import tracked
        row = dict(person(aim=.9), crop_aim=.1)
        result = blend([row], .25)[0]
        self.assertAlmostEqual(result["aim"], .7)
        self.assertEqual(row["aim"], .9)
        records = [dict(window=[[row]]*6, target="lime"), dict(window=[[]]*6, target=None)]
        first, second = tracked(records, .25)
        self.assertEqual(suggest(first[0], .6, .6)[1], "lime")
        self.assertEqual(second, ([], None))

    def test_benchmark_requires_exact_windows(self):
        from scripts.calibrate_stance import check
        row = dict(frame=98760, split="val", window=[[]]*6, target=None)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check([row, row])
        with self.assertRaisesRegex(ValueError, "Missing"):
            check([row])
        with self.assertRaisesRegex(ValueError, "Incorrect"):
            check([dict(row, window=[[]]*5)])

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
