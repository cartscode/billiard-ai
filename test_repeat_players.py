"""Regression checks for selecting arena training checkpoints."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
try:
    from repeat_players import improved, perfect
finally:
    sys.path.pop(0)


@pytest.fixture
def reference():
    return json.loads((ROOT / "results/arena-cycles.json").read_text())["val"]["arena-players"]


def test_tie_does_not_replace_default(reference):
    assert not improved(reference, reference)


def test_more_correct_with_same_safety_can_win(reference):
    candidate = dict(reference, correct=162, missed=0)
    assert improved(candidate, reference)
    assert not perfect(candidate)


def test_reject_staff_false_positive(reference):
    candidate = dict(reference, correct=162, missed=0, other_as_player=1)
    assert not improved(candidate, reference)


def test_reject_worse_aim_precision(reference):
    aim = dict(reference["aim"], precision=.92, f1=.95)
    assert not improved(dict(reference, aim=aim), reference)


def test_perfect_requires_both_tasks_and_no_staff_false_positive(reference):
    candidate = dict(reference, correct=162, missed=0, aim=dict(reference["aim"], f1=1))
    assert perfect(candidate)
    assert not perfect(dict(candidate, other_as_player=1))
    assert not perfect(dict(candidate, correct=161, missed=1))
