"""The training utility: small made-up videos and stand-in models. No neural network, camera or real recording."""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from playertrain import __main__ as cli
from playertrain import machine, models, review, score, store

ROOT = Path(__file__).resolve().parent
PERSON = dict(box=[10, 10, 40, 60], label="person", player="A", aiming="yes", shooter=True)
STAFF = dict(box=[80, 10, 110, 60], label="nonplayer", player="none", aiming="no", shooter=False)


def film(path, shade, seconds=3):
    """A video in which every picture is different."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
    for i in range(seconds * 10):
        picture = np.full((120, 160, 3), shade, np.uint8)
        cv2.rectangle(picture, (i, 20), (i + 20, 80), (255 - shade, 90, i * 5), -1)
        out.write(picture)
    out.release()
    return path


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "POINTER", tmp_path / "app" / "player_model.json")
    base = tmp_path / "original.pt"
    base.write_bytes(b"original")
    monkeypatch.setattr(models, "STANCE", base)
    side = tmp_path / "side.pt"
    side.write_bytes(b"side")
    monkeypatch.setattr(models, "SIDE", side, raising=False)
    return store.Store(tmp_path / "work folder with spaces")


def matches(work, tmp_path, splits=("train", "val", "test"), verify=True):
    for i, split in enumerate(splits):
        work.add(film(tmp_path / f"film {i}.mp4", 40 * i + 20), f"match{i}", split, "Robin")
        work.extract(f"match{i}", 1)
        for p in work.pictures(f"match{i}"):
            if verify:
                work.save(p["id"], [PERSON, STAFF], "Ana")
    return work


# ------------------------------------------------------------ recordings and pictures

def test_import_keeps_a_match_in_one_split(work, tmp_path):
    video = film(tmp_path / "a film.mp4", 30)
    row = work.add(video, "Final-1", "train", "Robin")
    assert (row["match"], row["fps"], row["width"], row["height"], row["duration"]) == ("final-1", 10, 160, 120, 3.0)
    assert row["sha256"] == store.sha(video) and row["approved_by"] == "Robin"
    other = film(tmp_path / "b.mp4", 90)
    with pytest.raises(ValueError, match="already in train"):
        work.add(other, "FINAL-1", "test", "Robin")
    with pytest.raises(ValueError, match="already imported"):
        work.add(video, "another", "test", "Robin")
    with pytest.raises(ValueError, match="approved"):
        work.add(other, "m2", "test", "  ")
    with pytest.raises(ValueError, match="match name"):
        work.add(other, "../m2", "test", "Robin")
    assert len(work.manifest()) == 1 and not list(work.work.rglob("*.mp4"))


def test_pictures_carry_the_time_of_the_recording(work, tmp_path):
    video = film(tmp_path / "a.mp4", 30)
    work.add(video, "m1", "train", "Robin")
    assert work.extract("m1", 0.5, 1.0, 2.0) == dict(new=3, kept=0, unreadable=0)
    assert [p["time"] for p in work.pictures("m1")] == [1.0, 1.5, 2.0]
    assert work.pictures("m1")[1]["id"].endswith("_000001500ms")
    seen = store.picture(work.pictures("m1")[1]["path"])
    assert abs(int(np.argmax(np.abs(seen[50].astype(int) - 30).sum(1) > 90)) - 15) <= 2  # the box is at picture 15
    assert work.extract("m1", 0.5, 1.0, 2.0)["kept"] == 3
    video.write_bytes(video.read_bytes() + b"x")
    with pytest.raises(ValueError, match="changed"):
        work.extract("m1", 1)


def test_work_folder_never_in_git(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gitignore").write_text("hidden/\n*.pt\n")
    for bad in (repo, repo / "data", ROOT / "models" / "x", ROOT / "docs"):
        with pytest.raises(ValueError, match="git"):
            store.Store(bad)
    store.Store(repo / "hidden" / "work")
    store.Store(ROOT / ".local" / "playertrain")


# ------------------------------------------------------------ labels

def test_proposals_are_unverified_and_never_replace_a_person(work, tmp_path):
    matches(work, tmp_path, ("train",), verify=False)
    first, second = work.pictures("match0")[:2]
    work.save(first["id"], [PERSON], "Ana")
    work.save(second["id"], [STAFF], "")  # a draft
    done = work.propose("match0", lambda picture: [PERSON | dict(shooter=False)], "abc")
    labels = {p["id"]: work.label(p["id"]) for p in work.pictures("match0")}
    assert done == dict(proposed=1, kept=2)
    assert labels[first["id"]]["verified"] and labels[first["id"]]["verified_by"] == "Ana"
    assert not labels[second["id"]]["verified"] and labels[second["id"]]["boxes"] == [STAFF]
    assert sorted(l["verified"] for l in labels.values()) == [False, False, True]


@pytest.mark.parametrize("wrong", [dict(box=[10, 10, 5, 60]), dict(box=[0, 0, float("nan"), 9]), dict(box=[0, 0, 999, 60]),
                                   dict(label="cat"), dict(player="E"), dict(aiming="maybe"), dict(shooter="yes"),
                                   dict(label="nonplayer")])
def test_impossible_labels_are_refused(work, tmp_path, wrong):
    matches(work, tmp_path, ("train",), verify=False)
    with pytest.raises(ValueError):
        work.save(work.pictures("match0")[0]["id"], [PERSON | wrong], "Ana")


def test_two_shooters_are_refused(work, tmp_path):
    matches(work, tmp_path, ("train",), verify=False)
    with pytest.raises(ValueError, match="one shooter"):
        work.save(work.pictures("match0")[0]["id"], [PERSON, PERSON | dict(box=[50, 10, 70, 60])], "Ana")


# ------------------------------------------------------------ versions

def test_version_is_complete_and_cannot_change(work, tmp_path):
    matches(work, tmp_path)
    row = work.freeze("v1")
    folder = work.work / "versions" / "v1"
    assert row["counts"]["test"]["match2"] == {
        "pictures": 3, "used for YOLO": 3, "person": 3, "nonplayer": 3, "aiming yes": 3, "player A": 3, "shooter": 3}
    text = next((folder / "labels" / "train").glob("*.txt")).read_text().split("\n")
    assert text[0].split() == ["1", "0.156250", "0.291667", "0.187500", "0.416667"] and text[1].startswith("2 ")
    assert "images/test" not in (folder / "data.yaml").read_text()  # training never sees it
    assert work.version("v1")["data_hash"] == row["data_hash"]
    with pytest.raises(ValueError, match="already exists"):
        work.freeze("v1")
    work.save(work.pictures("match0")[0]["id"], [], "Ana")
    assert work.version("v1")["data_hash"] == row["data_hash"] != work.freeze("v2")["data_hash"]
    changed = next((folder / "labels" / "val").glob("*.txt"))
    os.chmod(changed, 0o666)
    changed.write_text("0 .5 .5 .1 .1\n")
    with pytest.raises(ValueError, match="changed"):
        work.version("v1")


def test_version_refusals(work, tmp_path):
    matches(work, tmp_path, ("train", "val"))
    with pytest.raises(ValueError, match="test"):
        work.freeze("v1")
    work.add(film(tmp_path / "t.mp4", 200), "match2", "test", "Robin")
    work.extract("match2", 1)
    with pytest.raises(ValueError, match="3 pictures are not verified"):
        work.freeze("v1")
    work.save(work.pictures("match2")[0]["id"], [PERSON], "Ana")
    assert work.freeze("v1", leave_out=True)["left_out_unverified"] == 2
    rows = json.loads((work.work / "manifest.json").read_text())
    rows.append(rows[0] | dict(sha256="f" * 64, split="test"))  # somebody edits the file by hand
    (work.work / "manifest.json").write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="two splits"):
        work.freeze("v2", leave_out=True)
    assert not (work.work / "versions" / "v2").exists()


def test_unclear_aiming_is_not_taught_but_still_tested(work, tmp_path):
    matches(work, tmp_path)
    for m in ("match0", "match2"):
        work.save(work.pictures(m)[0]["id"], [PERSON | dict(aiming="unclear")], "Ana")
    counts = work.freeze("v1")["counts"]
    assert counts["train"]["match0"]["used for YOLO"] == 2 and counts["test"]["match2"]["pictures"] == 3
    assert len(list((work.work / "versions/v1/images/train").iterdir())) == 2
    assert len(list((work.work / "versions/v1/images/test").iterdir())) == 3


# ------------------------------------------------------------ training, evaluation, use

def candidate(work, name="c1", content=b"new weights"):
    folder = work.work / "candidates" / name / "weights"
    folder.mkdir(parents=True)
    (folder / "best.pt").write_bytes(content)
    store.write(folder.parent / "candidate.json", dict(status="done", weights="weights/best.pt", sha256=store.sha(folder / "best.pt"),
                                                       version="v1", matches=["match0", "match1"]))


def fake(good, bad):
    """Stands in for the network: gives fixed boxes for the original and for the candidate."""
    return lambda weights: lambda picture: bad if Path(weights).name in ("original.pt", "side.pt") else good


SEEN = [([10, 10, 40, 60], 0.9, 1), ([80, 10, 110, 60], 0.9, 2)]
CONFUSED = [([80, 10, 110, 60], 0.9, 1)]  # misses the player and takes the staff for an aiming player


def test_train_without_approval_does_nothing(work, tmp_path, monkeypatch, capsys):
    matches(work, tmp_path)
    work.freeze("v1")
    monkeypatch.setattr(models, "run_training", lambda *a: pytest.fail("trained"))
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch=None, vram=None))
    before = sorted(work.work.rglob("*"))
    assert cli.main(["--work", str(work.work), "train", "--data", "v1"]) == 0
    assert "Nothing was trained" in capsys.readouterr().out and sorted(work.work.rglob("*")) == before


def test_train_with_approval_writes_only_a_candidate(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    data = work.freeze("v1")["data_hash"]
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch="2", vram=8.0))

    def pretend(plan, folder):
        (folder / "weights").mkdir()
        (folder / "weights" / "best.pt").write_bytes(b"trained")

    monkeypatch.setattr(models, "run_training", pretend)
    assert cli.main(["train", "--work", str(work.work), "--data", "v1", "--name", "c1", "--epochs", "999", "--approve"]) == 0
    row = store.read(work.work / "candidates" / "c1" / "candidate.json")
    assert (row["status"], row["data_hash"], row["seed"], row["batch"], row["epochs"]) == ("done", data, models.SEED, 8, models.MOST_EPOCHS)
    assert row["sha256"] == store.sha(work.work / "candidates/c1/weights/best.pt") and models.STANCE.read_bytes() == b"original"
    assert cli.main(["train", "--work", str(work.work), "--data", "v1", "--name", "c1", "--approve"]) == 1


def test_evaluation_counts(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    e = models.evaluate(work, "c1", "v1")
    new, old = e["candidate"]["all"], e["baseline"]["all"]
    assert (new["person found"], new["aiming right"], new["aiming found"], new["staff called player"]) == ([3, 3], [3, 3], [3, 3], [0, 3])
    assert (old["person found"], old["aiming right"], old["aiming found"], old["staff called player"]) == ([0, 3], [0, 3], [0, 3], [3, 3])
    assert new["no aiming answer"] == [0, 3] and e["candidate"]["matches"]["match2"] == new
    text = (work.work / "evaluations" / "c1--v1.md").read_text(encoding="utf8")
    assert "not the accuracy of naming the shooter" in text and "3/3" in text


def test_evaluation_refuses_matches_used_for_training(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    info = work.work / "candidates/c1/candidate.json"
    store.write(info, store.read(info) | dict(matches=["match2"]))
    with pytest.raises(ValueError, match="trained on"):
        models.evaluate(work, "c1", "v1")


def test_unclear_aiming_counts_for_people_only():
    truth = [PERSON | dict(aiming="unclear")]
    n = models.compare(truth, SEEN[:1])
    assert n["person found"] == [1, 1] and n["aiming right"] == [0, 0] and n["aiming found"] == [0, 0]
    ghost = models.compare([], SEEN[:1])
    assert ghost["aiming right"] == [0, 1]  # an aiming player where nobody is


def test_promote_only_what_was_tested(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    with pytest.raises(ValueError, match="evaluate"):
        models.promote(work, "c1", "Robin")
    monkeypatch.setattr(models, "predictor", fake(CONFUSED, SEEN))
    models.evaluate(work, "c1", "v1")
    with pytest.raises(ValueError, match="person found"):
        models.promote(work, "c1", "Robin")
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    with pytest.raises(ValueError, match="name"):
        models.promote(work, "c1", " ")
    weights = work.work / "candidates/c1/weights/best.pt"
    weights.write_bytes(b"other weights")  # changed after the test
    with pytest.raises(ValueError, match="changed"):
        models.promote(work, "c1", "Robin")
    assert not models.POINTER.exists()


def test_a_model_that_hardly_answers_needs_an_extra_yes(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    answers = iter([SEEN, SEEN, [SEEN[0]], [([10, 10, 40, 60], 0.9, 0)], [([10, 10, 40, 60], 0.9, 0)], [SEEN[0]]])
    monkeypatch.setattr(models, "predictor", lambda w: (lambda p: SEEN) if Path(w).name in ("original.pt", "side.pt") else lambda p: next(answers))
    models.evaluate(work, "c1", "v1")
    with pytest.raises(ValueError, match="fewer aiming"):
        models.promote(work, "c1", "Robin")
    assert models.promote(work, "c1", "Robin", fewer=True)["approved_by"] == "Robin"


def test_a_model_worse_than_the_one_for_side_cameras_is_refused(work, tmp_path, monkeypatch):
    """A promoted model is used for every camera place, so it must not be worse than either model it replaces."""
    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    answers = {"original.pt": CONFUSED, "side.pt": SEEN}
    monkeypatch.setattr(models, "predictor", lambda w: lambda p: answers.get(Path(w).name, [*SEEN, ([120, 10, 150, 60], 0.9, 1)]))
    models.evaluate(work, "c1", "v1")
    with pytest.raises(ValueError, match="side cameras"):
        models.promote(work, "c1", "Robin")
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    models.SIDE.write_bytes(b"a newer side model")  # the test no longer says anything about it
    with pytest.raises(ValueError, match="First evaluate"):
        models.promote(work, "c1", "Robin")


def test_promote_and_rollback(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.freeze("v1")
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    for name in ("c1", "c2", "c3"):
        candidate(work, name, name.encode())
        models.evaluate(work, name, "v1")
        models.promote(work, name, "Robin")
    now = store.read(models.POINTER)
    assert Path(now["weights"]).read_bytes() == b"c3" and now["sha256"] == store.sha(now["weights"]) and now["at"]
    assert [Path(h["weights"]).parts[-3] for h in now["history"]] == ["c1", "c2"]
    with pytest.raises(ValueError, match="already"):
        models.promote(work, "c3", "Robin")
    (work.work / "candidates/c2/weights/best.pt").write_bytes(b"broken")  # must not come back
    assert models.rollback()["sha256"] == store.sha(work.work / "candidates/c1/weights/best.pt")
    assert models.rollback() is None and not models.POINTER.exists()
    with pytest.raises(ValueError, match="original"):
        models.rollback()


# ------------------------------------------------------------ score

def sheet(path, rows, header=("time", "player", "observable", "rack"), delimiter=","):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f, delimiter=delimiter).writerows([header, *rows])
    return path


def test_score_every_outcome(tmp_path):
    names = [dict(name=n) for n in ("Ana", "Ben", "Cy", "Dee")]
    shots = [dict(time=10.4, player="Ana", rack=1), dict(time=11.2, player="Ana", rack=1),  # the second is a duplicate
             dict(time=30, player="Ben", rack=1), dict(time=50, player=None, team=0, rack=1),
             dict(time=70, player=None, rack=1, who=dict(code="nobody")), dict(time=99, player="Ana", rack=2),
             dict(time=130, player="Ben", rack=2), dict(time=150, player=None, rack=2, why="Nobody was seen aiming"),
             dict(time=170, player="Dee", rack=2)]
    log = tmp_path / "an export.json"
    log.write_text(json.dumps(dict(players=names, shots=shots)))
    truth = sheet(tmp_path / "truth.csv", [("0:10", "ana", "yes", 1), (30.5, "Ana", "yes", 1), (50, "Cy", "yes", 1), (70, "Dee", "yes", 1),
                                           (90, "Ana", "yes", 1), (130, "Ben", "yes", 2), (150, "Ben", "no", 2), (170, "", "no", 2),
                                           (190, "Ana", "no", 3)])
    r = score.score(log, truth)
    seen, hidden = r["observable"], r["unobservable"]
    assert {k: seen[k] for k in ("shots", "logged", "missed", "named", "correct", "wrong", "team_only", "abstained", "duplicates")} == dict(
        shots=6, logged=5, missed=1, named=3, correct=2, wrong=1, team_only=1, abstained=1, duplicates=1)
    assert seen["team_right"] == 1 and seen["reasons"] == {"nobody": 1}
    assert {k: hidden[k] for k in ("shots", "missed", "named", "not_judged", "abstained", "reasons")} == dict(
        shots=3, missed=1, named=1, not_judged=1, abstained=1, reasons={"Nobody was seen aiming": 1})
    assert r["extra"] == [99.0]
    assert r["racks"] == dict(true=2, found=1, missed=1, false=0)
    text = score.report(r)
    assert "3/6 (50.0 %)" in text and "2/3 (66.7 %)" in text


def test_score_judges_the_camera_and_not_the_corrections(tmp_path):
    first = dict(player=None, team=None, why="Nobody was seen aiming")
    data = dict(players=[dict(name="Ana"), dict(name="Ben")], shots=[
        dict(time=10, player=0, name="Ana", rack=1, source="camera", original=first),
        dict(time=30, player=1, name="Ben", rack=1, source="camera", original=dict(first, player=1)),
        dict(time=50, player=1, name="Ben", rack=1, source="operator", original=dict(first, player=1))])
    log = tmp_path / "log.json"
    log.write_text(json.dumps(data))
    truth = sheet(tmp_path / "t.csv", [(10, "Ana", "yes", ""), (30, "Ben", "yes", ""), (50, "Ben", "yes", "")])
    r = score.score(log, truth)
    assert (r["observable"]["correct"], r["observable"]["abstained"], r["observable"]["missed"]) == (1, 1, 1)
    assert (r["corrected"], r["added_by_hand"], r["racks"]) == (1, 1, None)
    assert score.score(log, truth, corrected=True)["observable"]["correct"] == 3


def test_matching_is_one_to_one_and_the_best_one():
    assert score.pair([10, 11.5], [8.6, 10.2], 2) == {0: 0, 1: 1}  # nearest first would lose one
    assert score.pair([10], [9, 10.1, 11], 2) == {0: 1}
    assert score.pair([10, 20], [12.1, 17.9], 2) == {}
    assert score.pair([], [1], 2) == {}


def test_rack_change_one_shot_late_is_wrong():
    truth = [(10, 1), (20, 1), (30, 2), (40, 2)]
    assert score.racks(truth, [(10, 1), (20, 1), (30, 1), (40, 2)]) == dict(true=1, found=0, missed=1, false=1)
    assert score.racks(truth, [(10, 1), (20, 1), (40, 2)]) == dict(true=1, found=1, missed=0, false=0)  # the break was missed


def test_truth_sheet_refusals_and_other_formats(tmp_path):
    log = tmp_path / "log.json"
    log.write_text(json.dumps(dict(players=[dict(name="Ana"), dict(name="Ben")], shots=[dict(time=3725, player="Ana")])))
    good = sheet(tmp_path / "a.csv", [("1:02:00", "Ana", "Yes")], ("Time", "Player", "Observable"), ";")
    assert score.score(log, good, offset=-5)["observable"]["correct"] == 1
    for rows, words in ([(1, "Anna", "yes", 1)], "Anna"), ([("x", "Ana", "yes", 1)], "line 2"), ([(1, "", "yes", 1)], "line 2"), \
            ([(1, "Ana", "perhaps", 1)], "line 2"), ([(1, "Ana", "yes", 1), (9, "Ana", "yes", "")], "rack"), ([], "no shots"):
        with pytest.raises(ValueError, match=words):
            score.score(log, sheet(tmp_path / "b.csv", rows))


# ------------------------------------------------------------ review page

LOCAL = "http://127.0.0.1:5035"


@pytest.fixture
def web(work, tmp_path):
    matches(work, tmp_path, ("train",), verify=False)
    return review.create(work).test_client()


def test_review_guard(web, work):
    key = work.pictures()[0]["id"]
    body, mine = dict(boxes=[PERSON], verified_by="Ana"), {"X-Playertrain": "1"}
    put = lambda headers, base=LOCAL: web.put("/api/pictures/" + key, json=body, headers=headers, base_url=base).status_code
    assert put({}) == 403
    assert put(mine, "http://evil.example:5035") == 403
    assert put(mine | {"Origin": "http://evil.example"}) == 403
    assert put(mine | {"Origin": "http://127.0.0.1:9999"}) == 403
    assert put(mine | {"Sec-Fetch-Site": "cross-site"}) == 403
    assert web.get("/api/pictures", base_url="http://evil.example").status_code == 403
    assert work.label(key) is None
    assert put(mine | {"Origin": LOCAL}) == 200 and work.label(key)["verified_by"] == "Ana"
    assert "default-src 'self'" in web.get("/", base_url=LOCAL).headers["Content-Security-Policy"]


def test_review_page_and_events(web, work):
    get = lambda path: web.get(path, base_url=LOCAL)
    mine = {"X-Playertrain": "1"}
    rows = get("/api/pictures").get_json()["pictures"]
    assert len(rows) == 3 and get(f"/picture/{rows[0]['id']}.jpg").mimetype == "image/jpeg"
    for path in ("/picture/..%2f..%2fmanifest.jpg", "/api/pictures/nope", "/static/../store.py"):
        assert get(path).status_code in (400, 404)
    assert get("/").status_code == 200 and "innerHTML" not in get("/static/review.js").get_data(as_text=True)
    mark = dict(picture=rows[0]["id"], time=1.25, type="break", observable=False, by="Ana")
    assert web.post("/api/events", json=mark, headers=mine, base_url=LOCAL).status_code == 200
    for wrong in (dict(type="goal"), dict(observable="no"), dict(by=""), dict(time=-1), dict(time=99)):
        assert web.post("/api/events", json=mark | wrong, headers=mine, base_url=LOCAL).status_code == 400
    event = get("/api/events").get_json()[0]
    assert (event["match"], event["time"], event["type"], event["observable"], event["by"]) == ("match0", 1.25, "break", False, "Ana")
    assert web.delete(f"/api/events/{event['id']}", headers=mine, base_url=LOCAL).status_code == 200 and work.events() == []


# ------------------------------------------------------------ views, tags and figures on a screen

SCREEN = dict(box=[120, 10, 150, 60], label="screen", player="none", aiming="no", shooter=False)


def run(work, *words):
    return cli.main(["--work", str(work.work), *words])


def test_views_are_stored_and_old_manifests_are_overhead(work, tmp_path, capsys):
    name = str(film(tmp_path / "a.mp4", 30))
    words = ("--match", "m1", "--split", "train", "--approved-by", "Robin")
    assert run(work, "import", name, *words) == 0
    assert run(work, "import", str(film(tmp_path / "b.mp4", 60)), "--view", "side-left", *words) == 0
    assert [v["view"] for v in work.manifest()] == ["overhead", "side-left"]
    with pytest.raises(ValueError, match="view"):
        work.add(film(tmp_path / "c.mp4", 90), "m1", "train", "Robin", "drone")
    with pytest.raises(ValueError, match="already in train"):  # another camera of the same match is still the same match
        work.add(film(tmp_path / "c.mp4", 90), "m1", "test", "Robin", "opposite")
    store.write(work.work / "manifest.json", [{k: v for k, v in r.items() if k != "view"} for r in work.manifest()])
    assert [v["view"] for v in work.manifest()] == ["overhead", "overhead"]
    store.write(work.work / "manifest.json", [r | dict(view=v) for r, v in zip(work.manifest(), ("overhead", "side-left"))])
    work.extract("m1", 1)
    work.save(next(p for p in work.pictures() if p["view"] == "side-left")["id"], [PERSON], "Ana")
    assert work.status()["m1"] == dict(split="train", recordings=2, pictures=6, verified=1, views={
        "overhead": dict(recordings=1, pictures=3, verified=0), "side-left": dict(recordings=1, pictures=3, verified=1)})
    capsys.readouterr()
    assert run(work, "status") == 0
    out = capsys.readouterr().out
    assert "m1: train, 2 recording(s), 6 pictures, 1 verified" in out and "side-left: 1 recording(s), 3 pictures, 1 verified" in out


def test_evaluation_per_view(work, tmp_path, monkeypatch):
    matches(work, tmp_path)
    work.add(film(tmp_path / "side.mp4", 200), "match2", "test", "Robin", "side-right")
    work.extract("match2", 1.5)
    for p in work.pictures("match2"):
        work.save(p["id"], [PERSON, STAFF, SCREEN], "Ana")
    work.freeze("v1")
    rows = store.read(work.work / "versions/v1/labels.json")
    assert {r["view"] for r in rows if r["match"] == "match2"} == {"overhead", "side-right"}
    candidate(work)
    ghost = ([120, 10, 150, 60], 0.9, 1)  # the figure on the screen taken for an aiming player
    monkeypatch.setattr(models, "predictor", fake(SEEN, [*SEEN, ghost]))
    e = models.evaluate(work, "c1", "v1")
    assert {k: v["person found"] for k, v in e["candidate"]["views"].items()} == {"overhead": [4, 4], "side-right": [2, 2]}
    assert e["candidate"]["all"]["screen called player"] == [0, 6] and e["baseline"]["views"]["side-right"]["screen called player"] == [2, 2]
    assert e["baseline"]["all"]["aiming right"] == [6, 12] and e["baseline"]["all"]["person found"] == [6, 6]
    text = (work.work / "evaluations/c1--v1.md").read_text(encoding="utf8")
    assert "## match2" in text and "## View: overhead" in text and "## View: side-right" in text


def test_inventory_says_what_is_missing(work, tmp_path, monkeypatch, capsys):
    assert run(work, "inventory") == 1
    assert "Not ready" in capsys.readouterr().out
    matches(work, tmp_path)
    work.add(film(tmp_path / "side.mp4", 200), "match0", "train", "Robin", "side-left")
    work.extract("match0", 1)
    side = [p for p in work.pictures("match0") if p["view"] == "side-left"]
    assert run(work, "inventory") == 1
    out = capsys.readouterr().out
    assert "match0 (train), side-left: 1 recording(s), 3 pictures, 0 verified" in out and "3 of 100" in out and "side-left has" not in out
    monkeypatch.setattr(store, "ENOUGH_TRAIN", 3)
    assert run(work, "inventory") == 0
    out = capsys.readouterr().out
    assert "Ready" in out and "not measured" in out
    work.save(side[0]["id"], [PERSON], "Ana")
    assert run(work, "inventory") == 1
    assert "side-left has pictures to train but none to test" in capsys.readouterr().out
    for p in work.pictures("match1"):
        store.write(work.work / "labels" / f"{p['id']}.json", work.label(p["id"]) | dict(verified=False))
    assert run(work, "inventory") == 1
    out = capsys.readouterr().out
    assert "no match with verified pictures in val" in out and "2 of 3" in out


def test_a_figure_on_a_screen_is_background(work, tmp_path):
    matches(work, tmp_path)
    key = work.pictures("match0")[0]["id"]
    for wrong in (dict(player="A"), dict(aiming="yes"), dict(aiming="unclear"), dict(shooter=True)):
        with pytest.raises(ValueError, match="screen"):
            work.save(key, [SCREEN | wrong], "Ana")
    work.save(key, [PERSON, SCREEN], "Ana", tags=["screen figure", "white glove", "white glove"])
    assert work.label(key)["tags"] == ["white glove", "screen figure"]
    for wrong in (["cat"], "white glove", [1], [["lag"]], {"lag": 1}):
        with pytest.raises(ValueError, match="tags"):
            work.save(key, [], "Ana", tags=wrong)
    n = work.freeze("v1")["counts"]["train"]["match0"]
    assert (n["screen"], n["tag white glove"], n["tag screen figure"], n["person"], n["aiming yes"]) == (1, 1, 1, 3, 3) and "aiming no" not in n
    assert len((work.work / "versions/v1/labels/train" / f"{key}.txt").read_text().splitlines()) == 1


def test_nothing_happens_is_a_picture_to_learn_from(work, tmp_path):
    matches(work, tmp_path)
    key, old = (p["id"] for p in work.pictures("match0")[:2])
    work.save(key, [], "Ana", tags=["nothing happens"])
    path = work.work / "labels" / f"{old}.json"
    store.write(path, {k: v for k, v in store.read(path).items() if k != "tags"})  # saved before there were tags
    assert work.label(old)["tags"] == []
    n = work.freeze("v1")["counts"]["train"]["match0"]
    assert (n["pictures"], n["used for YOLO"], n["tag nothing happens"]) == (3, 3, 1)
    assert (work.work / "versions/v1/labels/train" / f"{key}.txt").read_text() == ""
    assert (work.work / "versions/v1/images/train" / f"{key}.jpg").exists()


# ------------------------------------------------------------ corrections from the shot logger

class Log:
    """A shot log with approved corrections, the way the shot logger writes them."""

    def __init__(self, folder):
        from shotlog.book import Book

        self.folder = folder
        self.book = Book(folder / "shotlog.db")
        self.match = self.book.start(dict(players=[dict(name="Ana"), dict(name="Ben")]))

    def add(self, time, recording="film 0.mp4", player=1, state="approved", match=None):
        from shotlog import book

        match, call = match or self.match, dict(player=None, team=None, score=None, why="", who={})
        self.book.add_camera(match, dict(time=time, pots=[]), call)
        shot = self.book.view(match)["shots"][-1]["id"]
        uid = self.book.add_sample(match, shot, player, "correction", [len(self.book.samples())], dict(time=time, recording=recording, session="s1"))[0]
        name = book.ACTOR.set("Cy")
        self.book.set_state(uid, state)
        book.ACTOR.reset(name)
        return uid

    def sample(self, uid):
        return next(s for s in self.book.samples() if s["uid"] == uid)

    def states(self, uid):
        return [(h["state"], h["note"]) for h in self.sample(uid)["history"]]


@pytest.fixture
def log(tmp_path):
    log = Log(tmp_path / "logger data")
    yield log
    log.book.close()


def bring(work, log, *more):
    return run(work, "corrections", "--log", str(log.folder), "--match", "match0", *more)


def links(work):
    return store.read(work.work / "corrections.json", [])


def test_corrections_bring_pictures_once(work, tmp_path, log, capsys):
    matches(work, tmp_path)
    first, early = log.add(1.8), log.add(0.1)
    for other in (dict(recording=None), dict(recording="other.mp4"), dict(state="waiting"), dict(state="rejected")):
        log.add(1.2, **other)
    log.add(None), log.add(99)
    before = len(work.pictures())
    assert bring(work, log) == 0
    out = capsys.readouterr().out
    assert "2 new" in out and "other.mp4" in out and "live camera" in out and "no usable time" in out
    rows = links(work)
    assert [(r["uid"], r["match"], r["time"], r["player"], r["log"]) for r in rows] == [
        (first, "match0", 1.8, "Ben", str((log.folder / "shotlog.db").resolve())), (early, "match0", 0.1, "Ben", str((log.folder / "shotlog.db").resolve()))]
    assert rows[0]["picture"].endswith("_000001500ms") and rows[1]["picture"].endswith("_000000000ms")
    assert len(work.pictures()) == before + 1  # the picture at 0 was there already
    assert work.label(rows[0]["picture"]) is None  # a person must look at it first
    assert [(e["type"], e["time"], e["by"], e["observable"]) for e in work.events()] == [("cue-ball onset", 1.8, "Cy", True), ("cue-ball onset", 0.1, "Cy", True)]
    work.unmark(1)  # a person took it away: it must not come back
    assert bring(work, log) == 0 and links(work) == rows and len(work.pictures()) == before + 1 and len(work.events()) == 1
    with pytest.raises(ValueError, match="not verified"):
        work.freeze("v1")


def test_corrections_only_of_one_logger_match(work, tmp_path, log, capsys):
    matches(work, tmp_path)
    other = log.book.start(dict(players=[dict(name="Dee"), dict(name="Eve")]))
    log.add(1.8)
    mine = log.add(1.2, match=other, player=0)
    assert bring(work, log, "--shotlog-match", other) == 0
    assert [(r["uid"], r["player"]) for r in links(work)] == [(mine, "Dee")]
    assert bring(work, log, "--shotlog-match", "nope") == 1 and "nope" in capsys.readouterr().err


def test_corrections_refusals(work, tmp_path, log, capsys):
    log.add(1.8)
    assert bring(work, log) == 1 and "No recording of match0" in capsys.readouterr().err
    matches(work, tmp_path)
    assert run(work, "corrections", "--log", str(tmp_path / "nowhere"), "--match", "match0") == 1
    assert "shotlog.db" in capsys.readouterr().err and not (tmp_path / "nowhere").exists()
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken/shotlog.db").write_bytes(b"not a database, only some words" * 50)
    assert run(work, "corrections", "--log", str(tmp_path / "broken"), "--match", "match0") == 1
    assert "cannot be opened" in capsys.readouterr().err
    (tmp_path / "again").mkdir()
    work.add(film(tmp_path / "again" / "film 0.mp4", 200), "match0", "train", "Robin", "opposite")
    assert bring(work, log) == 0 and links(work) == [] and "two recordings" in capsys.readouterr().out


def prepared(work, tmp_path, log, *times):
    matches(work, tmp_path)
    uids = [log.add(t) for t in times]
    assert bring(work, log) == 0
    for r in links(work):
        work.save(r["picture"], [PERSON], "Ana")
    return uids


def pretend(plan, folder):
    (folder / "weights").mkdir()
    (folder / "weights" / "best.pt").write_bytes(folder.name.encode())


def test_corrections_are_followed_to_the_model_in_use(work, tmp_path, log, monkeypatch):
    uid, = prepared(work, tmp_path, log, 1.8)
    assert run(work, "version", "v1") == 0
    assert store.read(work.work / "versions/v1/version.json")["corrections"] == [uid]
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch="2", vram=8.0))
    monkeypatch.setattr(models, "run_training", pretend)
    assert run(work, "train", "--data", "v1", "--name", "c1", "--approve") == 0
    assert store.read(work.work / "candidates/c1/candidate.json")["corrections"] == [uid]
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    assert run(work, "promote", "--model", "c1", "--approved-by", "Robin") == 0
    told = [("waiting", ""), ("approved", ""), ("in dataset", "version v1"), ("trained", "candidate c1"), ("in use", "candidate c1")]
    assert log.states(uid) == told and log.sample(uid)["history"][-1]["actor"] == "playertrain"
    assert bring(work, log) == 0 and len(links(work)) == 1 and log.states(uid) == told
    assert run(work, "rollback") == 0 and log.states(uid) == told


def test_a_correction_in_a_test_match_is_not_called_trained(work, tmp_path, log, monkeypatch):
    matches(work, tmp_path)
    uid = log.add(1.8, recording="film 2.mp4")
    assert run(work, "corrections", "--log", str(log.folder), "--match", "match2") == 0
    work.save(links(work)[0]["picture"], [PERSON], "Ana")
    work.freeze("v1")
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch="2", vram=8.0))
    monkeypatch.setattr(models, "run_training", pretend)
    models.train(work, "v1", True, "c1")
    assert store.read(work.work / "candidates/c1/candidate.json")["corrections"] == [] and log.sample(uid)["state"] == "in dataset"


def test_a_withdrawn_correction_is_checked_again(work, tmp_path, log, monkeypatch, capsys):
    used, unused = prepared(work, tmp_path, log, 1.8, 2.4)
    picture, other = (r["picture"] for r in links(work))
    log.book.set_state(unused, "withdrawn")
    with pytest.raises(ValueError, match="1 pictures are not verified"):  # freezing looks in the shot log first
        work.freeze("v1")
    assert not work.label(other)["verified"] and log.sample(unused)["state"] == "withdrawn"  # it was in no dataset
    work.freeze("v1", leave_out=True)
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch="2", vram=8.0))
    monkeypatch.setattr(models, "run_training", pretend)
    models.train(work, "v1", True, "c1")
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    log.book.set_state(used, "withdrawn", "The correction was taken back")
    capsys.readouterr()
    assert bring(work, log) == 0
    out = capsys.readouterr().out
    assert "version v1" in out and "candidate c1" in out and picture in out
    assert not work.label(picture)["verified"] and work.label(picture)["boxes"] == [PERSON] and links(work)[0]["withdrawn"] is True
    assert log.sample(used)["state"] == "check again"
    work.save(picture, [PERSON], "Ana")  # looked at again by a person: this stays, whatever the logger says
    assert bring(work, log) == 0 and work.label(picture)["verified"] and log.states(used)[-1][0] == "check again"
    work.save(other, [PERSON], "Ana")
    assert work.freeze("v2")["corrections"] == []
    assert run(work, "promote", "--model", "c1", "--approved-by", "Robin") == 1
    assert "taken back" in capsys.readouterr().err and not models.POINTER.exists()
    assert run(work, "promote", "--model", "c1", "--approved-by", "Robin", "--accept-withdrawn") == 0
    assert log.sample(used)["state"] == "check again"  # not hidden behind "in use"
    log.book.set_state(used, "approved")
    assert bring(work, log) == 0 and "withdrawn" not in links(work)[0] and len(links(work)) == 2


def test_promote_sees_a_correction_withdrawn_just_now(work, tmp_path, log, monkeypatch):
    uid, = prepared(work, tmp_path, log, 1.8)
    work.freeze("v1")
    monkeypatch.setattr(machine, "look", lambda *a: dict(torch="2", vram=8.0))
    monkeypatch.setattr(models, "run_training", pretend)
    models.train(work, "v1", True, "c1")
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    log.book.set_state(uid, "rejected")
    with pytest.raises(ValueError, match="taken back"):
        models.promote(work, "c1", "Robin")


def test_a_moved_shot_log_does_not_stop_the_work(work, tmp_path, log, capsys):
    uid, = prepared(work, tmp_path, log, 1.8)
    log.book.close()
    log.folder.rename(tmp_path / "moved")
    capsys.readouterr()
    assert run(work, "version", "v1") == 0
    assert "Warning" in capsys.readouterr().err and store.read(work.work / "versions/v1/version.json")["corrections"] == [uid]
    assert not log.folder.exists()
    assert run(work, "corrections", "--log", str(tmp_path / "moved"), "--match", "match0") == 0
    assert [r["log"] for r in links(work)] == [str((tmp_path / "moved/shotlog.db").resolve())]  # found again at its new place


# ------------------------------------------------------------ score: predictions and the operator

def test_score_keeps_predictions_and_the_operator_apart(tmp_path):
    guess = lambda player, source: dict(player=player, source=source, why="", support=None)
    none = dict(player=None, team=None, why="Nobody was visible")
    shot = lambda time, player, first, **more: dict(time=time, player=player, rack=1, source="camera", original=first, **more)
    shots = [shot(10, 0, dict(none, player=0), status="seen", seen=0, predicted=None, predicted_first=None),
             shot(20, 1, none, status="confirmed", seen=None, predicted=None, predicted_first=guess(1, "motion")),
             shot(30, None, none, status="predicted", seen=None, predicted=guess(1, "motion"), predicted_first=guess(1, "motion")),
             shot(40, 0, none, status="confirmed", seen=None, predicted=None, predicted_first=guess(0, "rules only")),
             shot(50, None, none, status="unknown", seen=None, predicted=None),
             shot(60, None, none, status="predicted", seen=None, predicted=guess(0, "motion"), predicted_first=guess(0, "motion")),
             dict(time=70, player=1, rack=1, source="operator", original=dict(none, player=1), predicted_first=None)]
    log = tmp_path / "log.json"
    log.write_text(json.dumps(dict(players=[dict(name="Ana"), dict(name="Ben")], shots=shots)))
    truth = sheet(tmp_path / "t.csv", [(10, "Ana", "yes", ""), (20, "Ben", "yes", ""), (30, "Ana", "yes", ""), (40, "Ana", "no", ""),
                                       (50, "Ben", "no", ""), (60, "", "no", ""), (70, "Ben", "yes", "")])
    r = score.score(log, truth)
    assert (r["observable"]["named"], r["observable"]["correct"], r["observable"]["abstained"], r["unobservable"]["abstained"]) == (1, 1, 2, 3)
    assert r["predictions"] == dict(sources={"motion": dict(right=1, total=2, not_judged=1), "rules only": dict(right=1, total=1, not_judged=0)}, unknown=1)
    assert r["assisted"] == dict(right=4, total=6)
    text = score.report(r)
    assert "motion 1/2 (50.0 %)" in text and "rules only 1/1 (100.0 %)" in text and "assisted" in text and "4/6 (66.7 %)" in text
    old = [{k: v for k, v in s.items() if k != "predicted_first"} for s in shots]
    log.write_text(json.dumps(dict(players=[dict(name="Ana"), dict(name="Ben")], shots=old)))
    r = score.score(log, truth)
    assert r["predictions"]["sources"] == {} and r["predictions"]["unknown"] == 6 and "Predictions: not in this log" in score.report(r)


def test_review_page_saves_tags(web, work):
    key, mine = work.pictures()[0]["id"], {"X-Playertrain": "1"}
    first = web.get("/api/pictures", base_url=LOCAL).get_json()
    assert first["tags"] == list(store.TAGS) and "screen" in first["labels"] and {"lag", "no event"} <= set(first["events"])
    assert web.get("/api/pictures/" + key, base_url=LOCAL).get_json()["tags"] == []
    put = lambda **more: web.put("/api/pictures/" + key, json=dict(boxes=[SCREEN], verified_by="Ana", **more), headers=mine, base_url=LOCAL)
    assert put(tags=["lag"]).get_json()["tags"] == ["lag"] and put(tags=["cat"]).status_code == 400
    assert web.get("/api/pictures/" + key, base_url=LOCAL).get_json()["tags"] == ["lag"]
    for kind in ("lag", "no event"):
        body = dict(picture=key, time=1, type=kind, observable=True, by="Ana")
        assert web.post("/api/events", json=body, headers=mine, base_url=LOCAL).status_code == 200


# ------------------------------------------------------------ computer and commands

def test_doctor_without_torch(monkeypatch, capsys, tmp_path):
    monkeypatch.setitem(sys.modules, "torch", None)
    assert cli.main(["--work", str(tmp_path / "w"), "doctor"]) == 1
    assert "PyTorch is not installed" in capsys.readouterr().out


def test_suggested_batch():
    assert [machine.suggest(v)["batch"] for v in (None, 2, 4, 6.9, 12)] == [2, 2, 4, 8, 16]


def test_errors_are_plain_sentences(work, capsys):
    assert cli.main(["--work", str(work.work), "extract", "--match", "none", "--every", "1"]) == 1
    assert "Stopped:" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "nt", reason="Windows launchers")
@pytest.mark.parametrize("name", ["prepare_dataset", "import_corrections", "train_player_model", "evaluate_model"])
def test_launchers_work_from_another_folder(tmp_path, name):
    here = tmp_path / "another folder"
    here.mkdir()
    r = subprocess.run(["cmd", "/c", str(ROOT / "playertrain" / "windows" / (name + ".bat"))], cwd=here, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=50, env=os.environ | dict(PLAYERTRAIN_PYTHON=sys.executable))
    assert r.returncode == 0 and "usage:" in r.stdout, r.stdout + r.stderr


def test_doctor_with_nothing_installed(tmp_path):
    """-S and an empty path: only what Python itself brings, as on a new computer."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    run = lambda *a: subprocess.run([sys.executable, "-S", "-m", "playertrain", "--work", str(tmp_path / "w"), *a], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=50)
    r = run("doctor")
    assert r.returncode == 1 and "NOT READY" in r.stdout and "OpenCV is not installed" in r.stdout and not r.stderr
    r = run("import", __file__, "--match", "m", "--split", "train", "--approved-by", "Ana")
    assert r.returncode == 1 and "setup_training.bat" in r.stderr and "Traceback" not in r.stderr


# ------------------------------------------------------------ together with the shot logger

def test_score_reads_the_export_of_the_shot_logger(tmp_path):
    from shotlog.book import Book

    book = Book(tmp_path / "log.db")
    key = book.start(dict(players=[dict(name="Ana"), dict(name="Ben")]))
    called = lambda player, code="": dict(player=player, team=None, score=0.9, why="Nobody was visible" if code else "", who=dict(code=code))
    for time, player, code, pots in ((10, 0, "", []), (30, None, "nobody", []), (50, 1, "", [9]), (90, 0, "", []), (95, 0, "", [])):
        call = called(player, code)
        book.add_camera(key, dict(time=time, pots=[f"{b}_ball" for b in pots] and pots, who=call["who"]), call)
    shots = book.view(key)["shots"]
    book.edit(shots[1]["id"], dict(player=1))  # the operator helped here
    book.edit(shots[4]["id"], dict(deleted=True))
    file = tmp_path / "match.json"
    file.write_text(json.dumps(book.export(key)))
    book.close()
    r = score.score(file, sheet(tmp_path / "t.csv", [(10, "Ana", "yes", 1), (30, "Ben", "yes", 1), (50, "Ben", "yes", 1), (90, "Ana", "yes", 2)]))
    assert (r["observable"]["correct"], r["observable"]["reasons"], r["corrected"], r["deleted"]) == (3, {"nobody": 1}, 1, 1)
    assert r["racks"] == dict(true=1, found=1, missed=0, false=0)


def test_the_shot_logger_can_read_the_choice(work, tmp_path, monkeypatch):
    from shotlog import server

    matches(work, tmp_path)
    work.freeze("v1")
    candidate(work)
    monkeypatch.setattr(models, "predictor", fake(SEEN, CONFUSED))
    models.evaluate(work, "c1", "v1")
    row = models.promote(work, "c1", "Robin")
    assert server.player_model(models.POINTER) == row["weights"]
