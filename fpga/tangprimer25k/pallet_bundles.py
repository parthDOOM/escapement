#!/usr/bin/env python3
"""The Pico W's files for palletbench.py: the controller and the regulator of firmware/pallet, with understudies and without.

    python pallet_bundles.py [DIR]        # build/pallet"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "sw"))
from escasm import assemble_file, paged, understudy  # noqa: E402
from escert import certify  # noqa: E402

FW = HERE.parents[1] / "firmware" / "pallet"


def write(to: Path) -> dict:
    a, law = (assemble_file(FW / f"{n}.asm") for n in ("controller", "law"))
    out = {"pairs": paged({0: understudy(a), 1: understudy(law)}), "alone": paged({0: a, 1: law})}
    to.mkdir(parents=True, exist_ok=True)
    for name, i in out.items():
        certs = certify(i)
        assert all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
        cfg = [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask,
               i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]
        last = max(k for k, w in enumerate(i.words) if w) + 1
        (to / f"{name}.json").write_text(json.dumps({"kind": "pallet", "words": i.words[:last], "tape": i.tape, "cfg": cfg}), encoding="utf-8", newline="\n")
        print(f"{name}: {last} words, contexts {[c.ctx for c in certs]} certified")
    return out


if __name__ == "__main__":
    write(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "build" / "pallet")
