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
    return lambda weights: lambda picture: bad if Path(weights).name == "original.pt" else good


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
    monkeypatch.setattr(models, "predictor", lambda w: (lambda p: SEEN) if Path(w).name == "original.pt" else lambda p: next(answers))
    models.evaluate(work, "c1", "v1")
    with pytest.raises(ValueError, match="fewer aiming"):
        models.promote(work, "c1", "Robin")
    assert models.promote(work, "c1", "Robin", fewer=True)["approved_by"] == "Robin"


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
@pytest.mark.parametrize("name", ["prepare_dataset", "train_player_model", "evaluate_model"])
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
