"""sdf_audit.py LOG PREP_DIR: every SDF error and warning of an SDF-annotated gate-level run must be
a known, harmless kind (make gl-test SDF=..., which runs this after the simulation).

Icarus Verilog reports a problem in an SDF file and carries on: the run passes whatever it
printed, and one error stops it reading the rest of the file (docs/24-TOOL-BUGS.md). sdf_prep.py
removes every cause known to do that, so what remains must be accounted for line by line. One
kind is allowed: "Could not find intermodpath" on an INTERCONNECT from a cell's pin to a
top-level port that the netlist drives through an `assign` (Icarus does not follow the assign;
version 3.4 has two, uo_out[3] and uo_out[5], 3 ps each). Icarus names only the SDF file and
line, so each error is looked up in the prepared SDF (PREP_DIR, as test/Makefile writes it) and
the port in the prepared netlist. Any other error, any warning, or an error naming another file
fails, and so does a log in which no simulation ran.

python3 sdf_audit.py --self-test: each rule against a small made-up SDF, netlist and log.
"""
import re
import sys
import tempfile
from pathlib import Path

LINE = re.compile(r"SDF (ERROR|WARNING): (.*)")
LOCATED = re.compile(r"^(\S+?):(\d+): (.*)$")
INTERCONNECT = re.compile(r"^\s*\(INTERCONNECT\s+(\S+)\s+(\S+)\s")


def audit(log_text: str, prep: Path) -> tuple[list[str], list[str]]:
    """(accepted, rejected): one line each per SDF error or warning in the log."""
    ok, bad = [], []
    sdfs = {p.name: p for p in prep.glob("*.sdf")}
    net = (prep / "gate_level_netlist.v").read_text() if (prep / "gate_level_netlist.v").exists() else ""
    assigned = set(re.findall(r"^\s*assign\s+(\S+)\s*=", net, re.M))
    cache: dict[str, list[str]] = {}
    for kind, rest in LINE.findall(log_text):
        rest = rest.strip()
        m = LOCATED.match(rest)
        if kind != "ERROR" or not m:
            bad.append(f"SDF {kind}: {rest}")
            continue
        path, no, msg = m.group(1), int(m.group(2)), m.group(3)
        name = Path(path).name
        if name not in sdfs or msg.strip() != "Could not find intermodpath!":
            bad.append(f"SDF {kind}: {rest}")
            continue
        lines = cache.setdefault(name, sdfs[name].read_text().split("\n"))
        im = INTERCONNECT.match(lines[no - 1]) if 0 < no <= len(lines) else None
        dest = im.group(2) if im else ""
        if im and "." not in dest and "\\" not in dest and dest in assigned:
            ok.append(f"{name}:{no}: {im.group(1)} -> {dest} (a port behind an assign)")
        else:
            bad.append(f"SDF {kind}: {rest} [{lines[no - 1].strip() if 0 < no <= len(lines) else 'no such line'}]")
    return ok, bad


def main(log: str, prep: str) -> int:
    text = Path(log).read_text(errors="replace")
    ok, bad = audit(text, Path(prep))
    ran = re.search(r"TESTS=(\d+) PASS=\d+ FAIL=\d+", text)
    for a in ok:
        print(f"sdf_audit: allowed  {a}")
    for b in bad:
        print(f"sdf_audit: REJECTED {b}")
    if not ran or ran.group(1) == "0":
        print("sdf_audit: no test ran in this log")
        return 1
    print(f"sdf_audit: {len(ok)} allowed, {len(bad)} rejected: {'PASS' if not bad else 'FAIL'}")
    return 1 if bad else 0


SELF_SDF = """(DELAYFILE
 (CELL (CELLTYPE "top") (INSTANCE)
  (DELAY (ABSOLUTE
    (INTERCONNECT wire1.X uo_out[3] (0.003:0.003:0.003) (0.003:0.003:0.003))
    (INTERCONNECT wire2.X uo_out[4] (0.003:0.003:0.003) (0.003:0.003:0.003))
    (INTERCONNECT wire3.X _77_.A (0.003:0.003:0.003) (0.003:0.003:0.003))
 )))
)
"""
SELF_NET = "module top;\n  assign uo_out[3] = net1;\n  assign uo_out[4] = uo_out[3];\nendmodule\n"
PASSED = "** TESTS=12 PASS=12 FAIL=0 SKIP=0 **\n"


def self_test() -> int:
    with tempfile.TemporaryDirectory() as d:
        prep = Path(d)
        (prep / "c.sdf").write_text(SELF_SDF)
        (prep / "gate_level_netlist.v").write_text(SELF_NET)
        f = str(prep / "c.sdf")
        e = lambda n, msg="Could not find intermodpath!": f"SDF ERROR: {f}:{n}: {msg}\n"  # noqa: E731
        cases = [  # (name, log, must pass)
            ("the known kind", e(4) + PASSED, True),
            ("two ports behind assigns", e(4) + e(5) + PASSED, True),
            ("an instance pin", e(6) + PASSED, False),
            ("another message", e(4, "Too many errors: syntax error") + PASSED, False),
            ("unlocated error", "SDF ERROR: Too many errors\n" + PASSED, False),
            ("a warning", "SDF WARNING: something\n" + PASSED, False),
            ("another file", e(4).replace("c.sdf", "other.sdf") + PASSED, False),
            ("a line that is no interconnect", e(1) + PASSED, False),
            ("no test ran", e(4), False),
            ("clean", PASSED, True),
        ]
        good = True
        for name, text, want in cases:
            (prep / "log").write_text(text)
            got = main(str(prep / "log"), str(prep)) == 0
            print(f"  {name}: {'pass' if got else 'fail'} (must {'pass' if want else 'fail'})")
            good &= got == want
        # a port with no assign is rejected
        (prep / "gate_level_netlist.v").write_text("module top;\nendmodule\n")
        (prep / "log").write_text(e(4) + PASSED)
        got = main(str(prep / "log"), str(prep)) == 0
        print(f"  port without an assign: {'pass' if got else 'fail'} (must fail)")
        good &= not got
    print("self-test:", "PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        sys.exit(self_test())
    if len(sys.argv) != 3:
        sys.exit("usage: sdf_audit.py LOG PREP_DIR | --self-test")
    sys.exit(main(sys.argv[1], sys.argv[2]))
