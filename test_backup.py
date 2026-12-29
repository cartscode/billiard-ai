"""Every decision also goes into a dated copy, and a damaged match can be brought back from it."""

from pathlib import Path

import pytest

import matchdesk as desk
import run_desk
from test_safe_scoring import Desk, client  # noqa: F401  (client is a fixture)


def file_of(key):
    return desk.STORE / (key + ".json")


def copies(key):
    return sorted(desk.backups().glob(f"*/{key}.json"))


def damage(key):
    file_of(key).write_text('{"key": "ab')


def test_every_decision_reaches_the_copy(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[1])
    d.post("confirm", id=d.shot(pots=[2], first=2))
    (copy,) = copies(d.key)
    assert copy.read_bytes() == file_of(d.key).read_bytes()
    assert (copy.parent / "profiles.json").read_bytes() == (desk.STORE / "profiles.json").read_bytes()
    assert desk.STORE not in copy.parents


def test_a_new_day_starts_a_new_copy_and_keeps_the_old_one(client, monkeypatch):  # noqa: F811
    d = Desk(client, break_start=False)
    monkeypatch.setattr(desk, "today", lambda: "2027-01-01")
    d.post("shot", kind="Legal", pots=[1])
    old, new = copies(d.key)[0], copies(d.key)[-1]
    assert old != new and new.parent.name == "2027-01-01"
    assert old.read_bytes() != new.read_bytes()


def test_sign_in_data_is_never_copied(client):  # noqa: F811
    d = Desk(client)
    (desk.STORE / "access.json").write_text('{"operators": [], "devices": []}')
    d.post("shot", kind="Legal", pots=[1])
    assert {p.name for p in desk.backups().rglob("*.json")} == {d.key + ".json", "profiles.json"}


def test_a_damaged_match_is_restored_with_its_score_and_the_bad_file_is_kept(client):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[9])
    damage(d.key)
    assert d.state["match"] is None and d.state["damaged"][0]["copy"]
    d.post("restore", id=d.key)
    assert d.match["score"] == [1, 0] and d.state["damaged"] == []
    (kept,) = desk.STORE.glob(d.key + ".damaged-*")
    assert kept.read_text() == '{"key": "ab'
    d.post("shot", kind="Legal", pots=[9])
    assert d.match["score"] == [2, 0]


def test_the_newest_copy_that_can_be_read_is_used(client, monkeypatch):  # noqa: F811
    d = Desk(client, break_start=False)
    d.post("shot", kind="Legal", pots=[1])
    monkeypatch.setattr(desk, "today", lambda: "2027-01-01")
    d.post("shot", kind="Legal", pots=[2])
    copies(d.key)[-1].write_text("")
    damage(d.key)
    d.post("restore", id=d.key)
    assert [r["balls"] for r in d.match["shots"]] == ["1"]


def test_a_good_match_is_never_replaced_by_a_copy(client):  # noqa: F811
    d = Desk(client)
    d.post("restore", ok=False, id=d.key)
    d.post("restore", ok=False, id="0" * 32)
    d.post("restore", ok=False, id="../profiles")


def test_without_a_copy_nothing_changes(client):  # noqa: F811
    d = Desk(client)
    copies(d.key)[0].unlink()
    damage(d.key)
    assert d.state["damaged"][0]["copy"] is None
    d.post("restore", ok=False, id=d.key)
    assert file_of(d.key).read_text() == '{"key": "ab'


def test_the_running_match_is_not_swapped_under_the_camera(client):  # noqa: F811
    d = Desk(client)
    damage(d.key)
    desk.session["running"] = True
    assert "Stop" in d.post("restore", ok=False, id=d.key)["error"]


def test_scoring_goes_on_when_the_copy_cannot_be_written(client, monkeypatch, tmp_path):  # noqa: F811
    d = Desk(client, break_start=False)
    assert d.state["access"]["problem"] == ""
    blocked = tmp_path / "file"
    blocked.write_text("")
    monkeypatch.setattr(desk, "BACKUP", blocked)
    d.post("shot", kind="Legal", pots=[1])
    assert d.match["shots"][0]["balls"] == "1" and "backup" in d.state["access"]["problem"].lower()
    monkeypatch.setattr(desk, "BACKUP", tmp_path / "stick")
    d.post("shot", kind="Legal", pots=[2])
    assert d.state["access"]["problem"] == "" and copies(d.key)


def test_the_backup_folder_can_be_on_another_drive(tmp_path):
    assert run_desk.arguments([]).backup is None
    a = run_desk.arguments(["--backup", str(tmp_path / "stick")])
    assert run_desk.backup_for(True, a.backup) == tmp_path / "stick" / "simulation"
    assert run_desk.backup_for(False, a.backup) == tmp_path / "stick" / "matches"
    assert run_desk.backup_for(False, None) is None


def test_a_backup_folder_that_cannot_be_used_stops_the_start(tmp_path):
    (tmp_path / "file").write_text("")
    with pytest.raises(SystemExit, match="backup"):
        run_desk.backup_for(False, str(tmp_path / "file"))


# ---------------------------------------------------------------- Gemini


def test_the_old_launcher_keeps_gemini_off():
    text = (Path(desk.ROOT) / "dashboard.cmd").read_text()
    assert "BILLIARD_ENABLE_GEMINI=0" in text and "BILLIARD_ENABLE_GEMINI=1" not in text
