"""Exercise the shipping ZIP in an isolated folder. See results/arena-cycles.md."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import cv2
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parent
CASES={1:("rack",45,2791),2:("break",56,2505),3:("later-shot",83,2529)}
pytestmark=pytest.mark.skipif("ARENA_QA_CYCLE" not in os.environ,
                              reason="requires the two original video files and trained weights")


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    cycle=int(os.environ["ARENA_QA_CYCLE"])
    scenario,start,angle=CASES[cycle]
    inputs=[Path(os.environ[k]).resolve(strict=True) for k in ("ARENA_OVERHEAD","ARENA_ANGLE")]
    assert inputs[0]!=inputs[1]
    run=Path(os.environ["ARENA_QA_ROOT"]).resolve(strict=True)
    info=json.loads((run/"training.json").read_text())[cycle-1]
    assert info["cycle"]==cycle and info["epochs"]==30
    work=tmp_path_factory.mktemp(scenario)
    archive=work/"app.zip"
    checkpoint=run/f"cycle-{cycle}.pt"
    subprocess.run([sys.executable,str(ROOT/"scripts/package_live.py"),str(archive),
                    "--player-weights",str(checkpoint)],check=True,cwd=work,timeout=150)
    app=work/"extracted"
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert not any(p.lower().endswith((".mp4",".env",".mov",".avi")) for p in z.namelist())
        assert hashlib.sha256(z.read("models/arena-players.pt")).hexdigest()==info["sha256"]
        z.extractall(app)
    return app,inputs,run,scenario,cycle,start,angle


def launch(app,inputs,*args):
    env=dict(os.environ,YOLO_OFFLINE="true",YOLO_AUTOINSTALL="false",
             YOLO_CONFIG_DIR=str(app/"settings"),BILLIARD_ENABLE_GEMINI="0")
    env.pop("PYTHONPATH",None)
    return subprocess.run([sys.executable,"scripts/arena_live.py","--overhead",str(inputs[0]),
        "--angle",str(inputs[1]),*args],cwd=app,env=env,capture_output=True,text=True,
        timeout=360,encoding="utf-8",errors="replace")


def test_reject_duplicate_source(setup):
    app,inputs,*_=setup
    result=launch(app,[inputs[0],inputs[0]],"--headless","--seconds","1","--out","invalid")
    assert result.returncode!=0 and "two distinct feeds" in result.stderr
    assert not (app/"invalid").exists()


def test_reject_invalid_rate(setup):
    app,inputs,*_=setup
    result=launch(app,inputs,"--fps","0","--headless","--seconds","1","--out","zero")
    assert result.returncode!=0 and "Check rate" in result.stderr
    assert not (app/"zero").exists()


@pytest.fixture(scope="module")
def replay(setup):
    app,inputs,run,scenario,cycle,start,angle=setup
    out=app.parent/f"qa-{cycle}-{scenario}"
    result=launch(app,inputs,"--starts",str(start),str(angle),"--seconds","2","--fps","6",
                  "--headless","--out",str(out))
    assert result.returncode==0,result.stderr[-1200:]
    rows=[json.loads(s) for s in (out/"detections.jsonl").read_text().splitlines()]
    assert len(rows)==12
    return out,rows


def test_real_inference_and_roles(replay):
    out,rows=replay
    assert all(r["mode"]=="file" and r["inference_ms"]>0 for r in rows)
    assert sum(any(b["id"]<10 for b in r["balls"]) for r in rows)>=10
    assert sum(sum(b["id"]==10 for b in r["balls"])==6 for r in rows)>=10
    assert sum(any(p["kit"] in ("yellow","lime") for p in r["people"]) for r in rows)>=10
    for r in rows:
        ids=[b["id"] for b in r["balls"] if b["id"]!=10]
        assert len(ids)==len(set(ids))
        assert all(0<=b["id"]<=10 and 0<=b["confidence"]<=1 for b in r["balls"])
        kits=[p["kit"] for p in r["people"] if p["kit"] in ("yellow","lime")]
        assert len(kits)==len(set(kits))
        assert r["possible_aim"] is None or r["possible_aim"] in kits
        for d in r["balls"]+r["people"]:
            l,t,right,bottom=d["box"]
            assert 0<=l<right<=1920 and 0<=t<bottom<=1080


def test_timestamps_and_frame_ids(setup,replay):
    _,inputs,_,_,_,start,angle=setup
    _,rows=replay
    assert [r["sample"] for r in rows]==list(range(12))
    for side,offset in enumerate((start,angle)):
        cap=cv2.VideoCapture(str(inputs[side]))
        fps=cap.get(cv2.CAP_PROP_FPS)
        cap.release()
        for i,r in enumerate(rows):
            expected=round(offset*fps)+round(i*fps/6)
            assert r["frame_ids"][side]==expected
            assert r["source_seconds"][side]==pytest.approx(expected/fps)
            assert r["seconds"]==pytest.approx(i/6)


def test_complete_preview(replay):
    out,rows=replay
    video=cv2.VideoCapture(str(out/"preview.mp4"))
    try:
        assert video.get(cv2.CAP_PROP_FPS)==pytest.approx(6)
        for _ in rows:
            ok,image=video.read()
            assert ok and image.shape==(540,1600,3)
            left,right=np.split(image[46:496],2,axis=1)
            assert left.std()>10 and right.std()>10
            assert cv2.absdiff(left,right).mean()>5
        assert not video.grab()
    finally:
        video.release()


def test_no_scoring_side_effects(setup,replay):
    app=setup[0]
    out,rows=replay
    assert {p.name for p in out.iterdir()}=={"detections.jsonl","preview.mp4"}
    assert not any((app/p).exists() for p in ("shot_events.json","ai_results.json","control.json"))
    assert all("score" not in r and "points" not in r for r in rows)
