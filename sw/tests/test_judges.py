"""The second judges of held-out round 2 (heldout/judges/README.md) must pass good exchanges, fail each planted mistake
by the rule it breaks, and call a run that shows too little incomplete. No chip and no simulator here: the programs
themselves are judged by heldout/judges/score.py, in CI's `judges` job."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

JUDGES = Path(__file__).resolve().parents[2] / "heldout" / "judges"
NAMES = re.search(r"JUDGES = \[(.*?)\]", (JUDGES / "controls.py").read_text(encoding="utf-8"), re.S).group(1)
NAMES = re.findall(r'"(\w+)"', NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_a_judge_passes_and_fails_what_it_should(name):
    r = subprocess.run([sys.executable, "-B", "controls.py", name], cwd=JUDGES, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def test_every_program_of_the_round_has_a_judge():
    hand_ins = {p.stem for p in (JUDGES.parent / "round2" / "handins").glob("*.json")}
    assert set(NAMES) == hand_ins and all((JUDGES / f"{n}.py").exists() for n in NAMES)


SCORE = """
import json, sys
from pathlib import Path
import bench, score
NAME = "profibus_master"
import profibus_master as judge
PROGRAM = (bench.REPO / "firmware" / judge.PROGRAM).read_text(encoding="utf-8")
(MANY, AT14), (_, AT15) = judge.EXTRA
ASSEMBLE = bench.image
ran = []
def played(job):                                     # a row without the minutes of simulation
    ran.append(job)
    return {**score.blank(job), "status": "REFUSED" if job[2] == AT15 else "PASS", "lines": []}
def status(equ, source=PROGRAM, image=ASSEMBLE):
    bench.image = image
    bench.simulate = None                            # a build that assembles gets no further than this
    return score.one((NAME, MANY, equ, source, False))["status"]
def main(*args):
    try:
        return int(score.main([NAME, "--jobs", "1", *args]))
    except SystemExit as e:
        return e.code
"""


def scoring(body, *args):
    """What `body` prints as JSON in its last line, in a process of its own: the judges' modules have common names."""
    r = subprocess.run([sys.executable, "-B", "-c", SCORE + body, *map(str, args)], cwd=JUDGES, capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    return json.loads(r.stdout.splitlines()[-1])


def test_only_the_intended_assertion_is_a_refusal():
    got = scoring("""
def broken(*a): raise RuntimeError("the assembler is broken")
def other(*a): raise escasm.AssertFailed("x.asm:1: assertion failed: the tape region TAPE to TAPE + 138")
import escasm
unlimited = PROGRAM.replace('.assert 1 <= MAX_RETRY <= 14', '.assert 1 <= MAX_RETRY <= 15')
assert unlimited != PROGRAM
print(json.dumps([status(AT14), status(AT15), status(AT15, unlimited), status(AT15, image=broken), status(AT15, image=other),
                  status(AT14, PROGRAM.replace("<= 14", "<= 13")), status(AT15, PROGRAM + "\\n  NONSENSE r9\\n")]))
""")
    ran = "BENCH ERROR"                              # it assembled, and there is no simulator in this test
    assert got == [ran, "REFUSED", ran, "BENCH ERROR", "NOT ASSEMBLED", "NOT ASSEMBLED", "NOT ASSEMBLED"]


def test_a_run_that_cannot_assemble_does_not_pass():
    assert scoring("""
def broken(*a): raise RuntimeError("the assembler is broken")
bench.image = broken
print(json.dumps(main("--case", "as many")))
""") == 1


def test_a_part_goes_only_into_a_report_of_the_same_inputs(tmp_path):
    """And the verdict is that of every row, those that were not run again included."""
    got = scoring("""
score.score = played
file, out = Path(sys.argv[1]), {}
def spoiled(change):                                 # the report changed, then a part of the run again
    report = json.loads(whole)
    change(report)
    text = json.dumps(report, indent=1) + "\\n"
    file.write_bytes(text.encode())
    ran.clear()
    code = main("--case", "silence", "--out", str(file))
    return [code, len(ran), file.read_bytes() == text.encode()]
out["no report"] = [main("--case", "silence", "--out", str(file)), len(ran), not file.exists()]
out["full"] = main("--out", str(file))
whole = file.read_bytes()
out["no such case"] = [main("--case", "no such case", "--out", str(file)), file.read_bytes() == whole]
out["same again"] = [main("--case", "silence", "--out", str(file)), file.read_bytes() == whole]
out["failing row kept"] = spoiled(lambda r: r["rows"][0].update(status="FAIL"))[0]
out["failing row run again"] = spoiled(lambda r: r["rows"][3].update(status="FAIL"))[0]
for k in ("judge", "judge_sha256", "bench_sha256", "tools_sha256", "program_sha256"):
    out[k] = spoiled(lambda r: r.update({k: "0" * 64}))
out["no tools_sha256"] = spoiled(lambda r: r.pop("tools_sha256"))
out["a row missing"] = spoiled(lambda r: r["rows"].pop())
out["a row twice"] = spoiled(lambda r: r["rows"].append(r["rows"][0]))
out["another case"] = spoiled(lambda r: r["rows"][1].update(case="a case of its own"))
out["another build"] = spoiled(lambda r: r["rows"][1]["build"].update(BAUD=1))
print(json.dumps(out))
""", tmp_path / "report.json")
    refused = [2, 0, True]
    assert got.pop("full") == 0 and got.pop("no such case") == [2, True] and got.pop("same again") == [0, True]
    assert got.pop("failing row kept") == 1 and got.pop("failing row run again") == 0
    assert len(got) == 11 and all(v == refused for v in got.values()), got


def test_the_stored_reports_are_whole():
    """Each has every row of its judge once, and its verdict is the one that the page gives."""
    for f in sorted((JUDGES / "results").glob("*.json")):
        rows = json.loads(f.read_text(encoding="utf-8"))["rows"]
        keys = [(r["case"], json.dumps(r["build"], sort_keys=True), "disturbance" in r, "memory" in r) for r in rows]
        assert rows and len(keys) == len(set(keys)), f.name
        if f.name.endswith("-now.json"):
            assert all(r["status"] in ("PASS", "REFUSED") for r in rows), f.name
