"""puzzlebench.py through the bare Pico on the simulated chip, four of puzzle_bundles.py's
sequences on both images, and a chip, an expectation, an image, a clock or an observation
that must fail.

    PYTHONPATH=../../sw python -m pytest -q test_puzzlebench.py
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "sw"))
sys.path.insert(0, str(HERE.parents[1] / "sw" / "tests"))
sys.path.insert(0, str(HERE.parents[1] / "sw" / "rp2350"))

import barepico  # noqa: E402
import puzzle_bundles  # noqa: E402
import puzzlebench  # noqa: E402
from demoboard_mock import MockBoard, SimChip  # noqa: E402
from test_barepico import GpioMachine  # noqa: E402

# a clock the simulation runs quickly and still within the rating (low 37, high 10 and
# period 142 ticks: 1.48, 0.40 and 5.68 us)
LOW_US, HIGH_US = 6, 3


@pytest.fixture(scope="module")
def puzzle(tmp_path_factory):
    d = tmp_path_factory.mktemp("puzzle")
    puzzle_bundles.main(d, quick=True)
    return d


def copy(src, dst):
    for f in src.glob("*.json*"):
        shutil.copy(f, dst / f.name)
    return dst


def run(d, low_us=LOW_US, high_us=HIGH_US, op_ns=1000, **chip_kw):
    chip = SimChip(**chip_kw)
    board = MockBoard(chip, op_ns=op_ns)
    io = barepico.open_io(machine=GpioMachine(board), time_mod=board.time_mod,
                          sys_hz=puzzlebench.SYS_HZ)
    lines = []
    fails = puzzlebench.run(d=str(d), io=io, out=lines.append, low_us=low_us, high_us=high_us)
    (Path(d) / "console.log").write_text("\n".join(lines) + "\n")
    return fails, "\n".join(x for x in lines if not x.startswith(puzzlebench.OBS))


@pytest.fixture(scope="module")
def passing(puzzle, tmp_path_factory):
    d = copy(puzzle, tmp_path_factory.mktemp("passing"))
    fails, log = run(d)
    return d, fails, log


def test_both_images_are_the_model(passing, capsys):
    """Every sequence on both images as the model says, the control told apart, no fault, the
    leads at their certificates, tripwires clear; and the laptop's judge agrees from the
    sequences alone, reading the console."""
    d, fails, log = passing
    assert fails == [], log
    assert log.count("4 of 4 sequences as the model says") == 2, log
    assert "control: 1 of 1 sequences whose reply net_589 changes show 0, not 1" in log, log
    assert "control: 1 of 1 sequences whose reply net_589 changes show 1, not 0" in log, log
    assert log.endswith("with net_589 at 0 and at 1"), log
    assert puzzle_bundles.judge(d, d / "console.log") == 0
    out = capsys.readouterr().out
    assert "judge: 8 runs of 4 sequences" in out and "judge: control: 2 of 2 runs" in out, out


def test_the_judge_catches_a_changed_observation(passing, tmp_path, capsys):
    """The laptop's judge, from the model alone, fails an observation the Pico passed."""
    d, _, _ = passing
    lines = (d / "console.log").read_text().splitlines()
    k = next(i for i, x in enumerate(lines) if x.startswith(puzzlebench.OBS))
    o = json.loads(lines[k][len(puzzlebench.OBS):])
    o["obs"] = o["obs"][:-1] + ("1" if o["obs"][-1] == "0" else "0")
    lines[k] = puzzlebench.OBS + json.dumps(o)
    (tmp_path / "console.log").write_text("\n".join(lines) + "\n")
    copy(d, tmp_path)
    assert puzzle_bundles.judge(tmp_path, tmp_path / "console.log") == 1
    assert "1 differ from the model" in capsys.readouterr().out


def test_the_judge_pairs_by_order_not_name(passing, tmp_path, capsys):
    """Names repeat in the full set (near_miss, raw ...): with two sequences renamed to one
    name, the judge must still pair each observation with its own line, and pass. (The
    first judge keyed by name and failed the bench's first real run, on 4 December 2026.)"""
    d, _, _ = passing
    seqs = (d / "seqs.jsonl").read_text().splitlines()
    first = json.loads(seqs[0])["name"]
    renamed = []
    for x in seqs:
        s = json.loads(x)
        if s["name"] == "empty_sky":
            s["name"] = first
        renamed.append(json.dumps(s))
    (tmp_path / "seqs.jsonl").write_text("\n".join(renamed) + "\n")
    lines = (d / "console.log").read_text().splitlines()
    lines = [x.replace('"name": "empty_sky"', '"name": "%s"' % first) for x in lines]
    (tmp_path / "console.log").write_text("\n".join(lines) + "\n")
    for f in ("puzzle_chip.json", "puzzle_chip_float1.json"):
        shutil.copy(d / f, tmp_path / f)
    assert puzzle_bundles.judge(tmp_path, tmp_path / "console.log") == 0, capsys.readouterr().out
    # and an observation moved out of order is a failure, not a match by name
    obs = [i for i, x in enumerate(lines) if x.startswith(puzzlebench.OBS) and "timing_us" not in x]
    lines[obs[0]], lines[obs[1]] = lines[obs[1]], lines[obs[0]]
    (tmp_path / "console.log").write_text("\n".join(lines) + "\n")
    assert puzzle_bundles.judge(tmp_path, tmp_path / "console.log") == 1


def test_a_wrong_expectation_fails(puzzle, tmp_path):
    """One byte of one expectation changed: the bench names the sequence and the edge."""
    d = copy(puzzle, tmp_path)
    lines = (d / "seqs.jsonl").read_text().splitlines()
    s = json.loads(lines[0])
    k = 3 * 130                                  # edge 131: inside the reply
    s["exp0"] = s["exp0"][:k] + ("%02x" % (int(s["exp0"][k:k + 2], 16) ^ 1)) + s["exp0"][k + 2:]
    lines[0] = json.dumps(s)
    (d / "seqs.jsonl").write_text("\n".join(lines) + "\n")
    fails, log = run(d)
    assert len(fails) == 2 and all("before edge 131" in f for f in fails), log


def test_success_stuck_low_fails(puzzle, tmp_path):
    """A chip whose success pin (bank B output 4) never rises fails the solution."""
    d = copy(puzzle, tmp_path)
    fails, log = run(d, ob_stuck=(4, 0))
    assert fails and any("solution: before edge" in f for f in fails), log


def test_one_image_twice_fails_the_control(puzzle, tmp_path):
    """The net_589 = 0 image loaded as the net_589 = 1 one: the control must fail."""
    d = copy(puzzle, tmp_path)
    b = json.loads((d / "puzzle_chip.json").read_text())
    b["floating"], b["name"] = 1, "puzzle_chip_float1.json"
    (d / "puzzle_chip_float1.json").write_text(json.dumps(b))
    fails, log = run(d)
    assert any(f.startswith("puzzle_chip_float1.json: control: 0 of 1") for f in fails), log


def test_a_clock_faster_than_the_rating_is_refused(puzzle, tmp_path):
    """No wait in either phase, and each board call a fifth of its usual cost: the period is
    the simulated Pico's own overhead, shorter than the rated 5.68 us, so the run proves
    nothing and says so."""
    d = copy(puzzle, tmp_path)
    fails, log = run(d, low_us=0, high_us=0, op_ns=200)
    assert any("faster than the firmware's rating" in f for f in fails), log
