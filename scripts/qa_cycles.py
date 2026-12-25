"""Run three independent pytest processes with fresh output paths and JUnit evidence."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def run(run_dir, out, overhead, angle):
    sources=[str(path.resolve(strict=True)) for path in (overhead,angle)]
    out.mkdir(exist_ok=False,parents=True)
    for name in ["training.json","cycle-1.pt","cycle-2.pt","cycle-3.pt"]:
        shutil.copyfile(run_dir/name,out/name)
    env=dict(os.environ,ARENA_QA_ROOT=str(out.resolve()),ARENA_OVERHEAD=sources[0],
             ARENA_ANGLE=sources[1],PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    failures=[]
    for cycle in (1,2,3):
        env["ARENA_QA_CYCLE"]=str(cycle)
        xml=(out/f"qa-{cycle}.xml").resolve()
        with (out/f"qa-{cycle}.log").open("w") as log:
            result=subprocess.run([sys.executable,"-m","pytest","-vv","test_arena_e2e.py",
                                   f"--junitxml={xml}"],cwd=ROOT,env=env,
                                  stdout=log,stderr=subprocess.STDOUT)
        print("Cycle",cycle,"exit code",result.returncode,flush=True)
        if result.returncode:
            failures.append(cycle)
    if failures:
        raise SystemExit(f"Failed QA runs {failures}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("run-dir","out","overhead","angle"):
        parser.add_argument("--"+arg,type=Path,required=True)
    run(**vars(parser.parse_args()))
