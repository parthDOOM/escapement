"""The results page's formal count (scripts/ci_summary.py) against what CI runs.

ci_summary.py's QUICK names one SymbiYosys task directory per task of `make formal-props
formal-v2`, CI's one job for both; a task missing from it is run by CI but left out of the
page's count. Version 3.2 found six missing, the 3.4.1 review found 14 (the page said 67 of 67
tasks for a job that passed 80), and 4.0 found all 18 of formal-v2, which this test did not
read. These tests read the recipes of every target in formal.yaml's property job, expand a bare
`FILE.sby` to every task in its [tasks] section (as fcache.py runs it), and require the two
lists to match.
"""

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ci_summary():
    spec = importlib.util.spec_from_file_location("ci_summary", ROOT / "scripts" / "ci_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sby_tasks(sby):
    """The [tasks] section of formal/FILE: one task name per non-empty line (first word)."""
    tasks, inside = [], False
    for line in (ROOT / "formal" / sby).read_text().splitlines():
        s = line.strip()
        if s.startswith("["):
            inside = s == "[tasks]"
            continue
        if inside and s and not s.startswith("#"):
            tasks.append(s.split()[0].rstrip(":"))
    return tasks


def _property_targets():
    """The make targets formal.yaml's property job runs."""
    yaml = (ROOT / ".github" / "workflows" / "formal.yaml").read_text()
    m = re.search(r"run: make ((?:formal-[\w-]+ )+)SHARD=.*PROOF_JOBS=", yaml)
    assert m, "no property job in formal.yaml"
    return m.group(1).split()


def _formal_props_dirs():
    """The work directories those targets create, FILE_TASK as fcache.run_tasks names them."""
    text = (ROOT / "Makefile").read_text()
    recipe = ""
    for target in _property_targets():
        m = re.search(rf"^{target}:\n((?:\t.*\n)+)", text, re.M)
        assert m, f"no {target} recipe in the Makefile"
        recipe += m.group(1).replace("\\\n", " ")
    dirs = []
    for tok in re.findall(r"\b([\w]+\.sby)(?::(\w+))?", recipe):
        sby, task = tok
        stem = sby[:-4]
        for t in ([task] if task else _sby_tasks(sby)):
            dirs.append(f"{stem}_{t}")
    return dirs


def test_quick_names_every_formal_props_task():
    quick = [d for d, _ in _ci_summary().QUICK]
    props = _formal_props_dirs()
    assert _property_targets() == ["formal-props", "formal-v2"]
    assert len(quick) == len(set(quick)), "a task listed twice in QUICK"
    assert len(props) == len(set(props)), "a task run twice by the property job"
    missing, extra = sorted(set(props) - set(quick)), sorted(set(quick) - set(props))
    assert not missing, f"run by the property job, missing from QUICK ({len(missing)}): {' '.join(missing)}"
    assert not extra, f"in QUICK, not run by the property job ({len(extra)}): {' '.join(extra)}"


def test_formal_summary_counts_every_task(tmp_path):
    """With every QUICK task passed and two PDR groups, the check counts all of them."""
    cs = _ci_summary()
    for d, _ in cs.QUICK:
        (tmp_path / d).mkdir()
        (tmp_path / d / "status").write_text("PASS 0 0\n")
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"tasks": [
        {"where": ["esc_core.v:1"], "status": "PASS", "secs": 1, "text": "a"},
        {"where": ["esc_core.v:2", "esc_core.v:3"], "status": "PASS", "secs": 1, "text": "b"}]}))
    check = cs.formal([str(tmp_path), str(split)])
    n = len(cs.QUICK) + 2
    assert check["status"] == "pass"
    assert check["detail"] == f"{n} of {n} tasks pass; 2 unbounded core proof tasks"
    # a task that has to fail (`expect fail`, sby's verdict 0) counts when it did; any other failure does not
    last = tmp_path / "esc_under_last" / "status"
    last.write_text("FAIL 0 60\n")
    assert cs.formal([str(tmp_path), str(split)])["status"] == "pass"
    last.write_text("FAIL 2 60\n")
    assert cs.formal([str(tmp_path), str(split)])["status"] == "fail"
    last.write_text("FAIL 0 60\n")
    # one task not run makes the check fail rather than vanish from the count
    (tmp_path / cs.QUICK[-1][0] / "status").unlink()
    check = cs.formal([str(tmp_path), str(split)])
    assert check["status"] == "fail" and check["detail"].startswith(f"{n - 1} of {n} ")


def test_bmc_summary_distinguishes_cached_passes_and_timeouts(tmp_path):
    summary = _ci_summary()
    report = tmp_path / "bmc.json"
    tasks = [
        {"where": ["esc_core.v:1"], "status": "PASS", "secs": 2},
        {"where": ["esc_core.v:2"], "status": "SKIP", "passed": "previous run"},
    ]
    report.write_text(json.dumps({"depth": 20, "engine": "smtbmc", "tasks": tasks}), encoding="utf-8", newline="\n")
    check = summary.bmc([str(report)])
    assert check["status"] == "pass"
    assert "1 of 2 tasks pass" in check["detail"] and "prior passes reused for 1" in check["detail"]
    assert [item["status"] for item in check["items"]] == ["PASS", "cached"]
    tasks.append({"where": ["esc_core.v:3"], "status": "TIMEOUT", "secs": 120})
    report.write_text(json.dumps({"depth": 20, "engine": "smtbmc", "tasks": tasks}), encoding="utf-8", newline="\n")
    check = summary.bmc([str(report)])
    assert check["status"] == "fail" and check["items"][-1]["status"] == "TIMEOUT"


def test_ci_runs_every_proof_once(tmp_path):
    """formal.yaml's shares: each target's K/N over the whole matrix, dealt without a gap or an overlap,
    and a share whose results are missing makes the summary fail."""
    import sys
    sys.path.insert(0, str(ROOT / "formal"))
    try:
        from fcache import share
    finally:
        sys.path.pop(0)
    yaml = (ROOT / ".github" / "workflows" / "formal.yaml").read_text()
    jobs = {m[1]: (len(m[2].split(",")), int(m[3])) for m in re.finditer(
        r"(?ms)^  (formal-\w+):.*?shard: \[([^\]]+)\].*?SHARD[=:] ?\$\{\{ matrix\.shard \}\}/(\d+)", yaml)}
    assert set(jobs) == {"formal-props", "formal-pdr", "formal-bmc", "formal-teeth"}
    assert all(shares == n for shares, n in jobs.values()), jobs
    names = [f"t{i}" for i in range(50)] + ["esc_core.sby:isa_regs"]
    for n in (1, 3, 4, 60):
        dealt = [x for k in range(1, n + 1) for x in share(names, f"{k}/{n}", "proof")]
        assert sorted(dealt) == sorted(names)
    cs = _ci_summary()
    done = [{"where": ["esc_core.v:1"], "status": "PASS", "secs": 1, "text": "a"}]
    for d, _ in cs.QUICK:
        (tmp_path / d).mkdir()
        (tmp_path / d / "status").write_text("PASS 0 0\n")
    for k in (1, 2):
        (tmp_path / f"{k}.json").write_text(json.dumps({"tasks": done, "depth": 20, "engine": "e"}))
    files = [str(tmp_path / f"{k}.json") for k in (1, 2)]
    assert cs.formal([str(tmp_path), *files])["status"] == cs.bmc(files)["status"] == "pass"
    assert cs.formal([str(tmp_path), *files, str(tmp_path / "3.json")])["status"] == "fail"
