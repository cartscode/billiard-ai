from shotlog.inventory import Inventory


def look(observer, t, seen=(0, 1, 2), rack=1, expected=(1, 2, 9), **more):
    now = dict(t=t, moving=False, ready=True, pockets=6, balls=[(n, .4, .6) for n in seen])
    observer.update(now | more, expected, rack)
    return observer.current


def test_missing_is_only_an_observation_and_reappearance_clears_it():
    watch = Inventory()
    assert not look(watch, 0)["missing"]
    assert not look(watch, .2)["stable"]
    assert look(watch, .5)["missing"] == [9]
    assert not look(watch, .6, seen=(0, 1, 2, 9))["missing"]
    assert not look(watch, .7)["missing"]


def test_stroke_cut_gap_rack_change_and_corrections_clear_evidence():
    watch = Inventory()
    for t in (0, .2, .5):
        d = look(watch, t, seen=(0, 2, 2, 6))
    assert d["visible"] == [0, 2, 6] and d["extra"] == [6]
    for t, changes in enumerate((dict(pockets=4), dict(moving=True), dict(ready=False)), 1):
        d = look(watch, t, **changes)
        assert not d or not d["stable"]
        for dt in (.1, .3, .6):
            d = look(watch, t + dt)
        assert d["stable"]
    assert not look(watch, 3.7, rack=2)["stable"]
    assert not look(watch, 4, rack=2, expected=(2,))["stable"]
    assert not look(watch, 12)["stable"]
    watch.update(None, [], 2)
    assert watch.current is None


def test_ambiguous_yellows_do_not_generate_a_false_discrepancy():
    watch = Inventory()
    for t in (1, 1.25, 1.5):
        d = look(watch, t, uncertain=[1], expected=(2, 9))
    assert d["stable"] and d["uncertain"] == [1, 9]
    assert not d["missing"] and not d["extra"]
