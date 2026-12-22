"""Bench item 12: the I2C controller compiled from contracts/i2c-measured-50mhz.yaml, on the FPGA
against the chip's own bench target, in the measured bench's three cases.

    python contract_i2c_bundles.py OUT_DIR

The measured bench (probebench 'measured', fpga/tangprimer25k/README.md, "Measured controller
and a target at the timing limits") pairs the hand-written firmware/i2c_ctrl.asm on context 0
(SCL uio[2], SDA uio[3]) with i2c_limit_target.asm on context 1 (uio[6], uio[7]), joined by the
two J6 bridges. Here context 0 is instead the controller esccontract compiled from the contract
(the same command word and pins), and each case's target settings are the measured bench's
(escprobe.controller.LIMIT_CASES). Each composed image must be escert CHECKED on both contexts;
its outcome on the ISS, with the two ideal open-drain bridges (replay_measured_i2c.simulate_pair),
is written into the bundle as `iss_outcome`, so the bench result is compared with the model's,
not with the hand-written controller's.
"""

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2] / "wt-i2c-contract"
sys.path[:0] = [str(REPO / "sw"), str(REPO / "fpga" / "tangprimer25k")]

from escasm import assemble  # noqa: E402
from escert import certify  # noqa: E402
from esccontract import i2c, load  # noqa: E402
from escprobe import controller  # noqa: E402
from replay_measured_i2c import PROFILE, simulate_pair  # noqa: E402


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    contract_path = REPO / "contracts" / "i2c-measured-50mhz.yaml"
    built = i2c.compile_contract(load(contract_path))
    assert built.verdict == "PASS", built.reason
    (out / "generated_i2c.asm").write_text(built.source, encoding="utf-8", newline="\n")
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    summary = {"contract": str(contract_path.relative_to(REPO)),
               "contract_sha256": hashlib.sha256(contract_path.read_bytes()).hexdigest(),
               "generated_source_sha256": hashlib.sha256(built.source.encode()).hexdigest(),
               "params": built.params, "cases": {}}
    for case, (delay, release, advance) in controller.LIMIT_CASES.items():
        source = (built.source + f"\n.equ i2c_limit_target.DELAY, {delay}\n"
                  f".equ i2c_limit_target.RELEASE, {release}\n"
                  f".equ i2c_limit_target.RISE_ADVANCE, {advance}\n"
                  '.include "../fpga/tangprimer25k/i2c_limit_target.asm"\n')
        img = assemble(source, base_dir=controller.FIRMWARE, name="generated_i2c_pair.asm")
        certs = certify(img)
        assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
        machine, result = simulate_pair(img, profile, controller.LIMIT_COMMAND)
        assert not machine.ff.valid, f"{case}: ISS fault"
        used = [i for i, w in enumerate(img.words) if w]
        doc = {"name": f"measured-{case}.json", "mode": "measured",
               "command": controller.LIMIT_COMMAND,
               "timing": {"generated_from": summary["contract"], **built.params},
               "target": {"delay": delay, "release": release, "rise_advance": advance},
               "source": "esccontract-generated controller + i2c_limit_target",
               "iss_outcome": result["outcome"],
               "words": img.words[: max(used) + 1],
               "tape": {str(a): img.tape[a] for a in img.tape_used},
               "cfg": [img.ctx_enable_mask, img.entry_pcs_packed, img.pin_owned_mask,
                       img.pin_owner_packed, img.pin_od_mask, img.ctx_bank_mask, img.ctx_pair_mask],
               "cert": [[c.ctx, c.status, int(c.min_lead)] for c in certs]}
        path = out / doc["name"]
        path.write_text(json.dumps(doc), encoding="utf-8", newline="\n")
        summary["cases"][case] = {"iss_outcome": result["outcome"], "cert": doc["cert"],
                                  "words": len(doc["words"]),
                                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        print(f"{case}: {len(doc['words'])} words, escert {doc['cert']}, ISS {result['outcome']}")
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
