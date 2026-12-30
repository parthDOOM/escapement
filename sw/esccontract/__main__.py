"""esccontract command line.

  python -m esccontract compile CONTRACT --out DIR [--edit RULE=TIME ...] [--compare]
      compile, validate, and with --compare judge the contract's hand-written reference
      firmware with the same suites; writes the assembly, image, report and any witness
  python -m esccontract validate CONTRACT (--image IMAGE.json | --reference)
  python -m esccontract replay CONTRACT --image IMAGE.json --witness WITNESS.json
  python -m esccontract rules CONTRACT      the contract's rules as a Markdown table

Run from the repository root with sw/ on PYTHONPATH. Exit status 0 means PASS (for
replay: the witness still shows its violation).
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from escasm import Image

from . import ContractError, edited, load, reference_image, rule_rows
from . import i2c, spi
from .validate import replay, validate, validate_spi


def is_spi(contract):
    return contract.name == "spi-memory-read"


def check_image(image, contract, trials, reference=False):
    if not is_spi(contract):
        return validate(image, contract, trials)
    ref = contract.reference if reference else {}
    return validate_spi(image, contract, trials, ctx=ref.get("context"), bank=ref.get("bank"), pins=ref.get("pins"))


def image_digest(image):
    config = json.loads(image.to_json())
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write(path: Path, text: str):
    path.write_text(text, encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="esccontract", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("compile")
    p.add_argument("contract")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--edit", action="append", default=[], metavar="RULE=TIME")
    p.add_argument("--trials", type=int, default=40)
    p.add_argument("--budget", type=int, default=12)
    p.add_argument("--compare", action="store_true")
    p.add_argument("--ignore-peer", action="store_true",
                   help="an ablation: schedule from the controller rules only (for the REFUTED example)")
    v = sub.add_parser("validate")
    v.add_argument("contract")
    group = v.add_mutually_exclusive_group(required=True)
    group.add_argument("--image", type=Path)
    group.add_argument("--reference", action="store_true")
    v.add_argument("--trials", type=int, default=40)
    r = sub.add_parser("replay")
    r.add_argument("contract")
    r.add_argument("--image", type=Path, required=True)
    r.add_argument("--witness", type=Path, required=True)
    t = sub.add_parser("rules")
    t.add_argument("contract")
    args = parser.parse_args(argv)

    try:
        contract = load(args.contract)
    except ContractError as e:
        print(f"{args.contract}: {e}", file=sys.stderr)
        return 1
    if args.cmd == "rules":
        print("| Rule | Bound | Ticks | Source | Assumption | Checked by |\n| --- | --- | ---: | --- | --- | --- |")
        for row in rule_rows(contract):
            print(f"| `{row['rule']}` | {row['bound']} | {row['ticks']} | {row['source']} | {row['assumption']} | {row['checked_by']} |")
        return 0
    if args.cmd == "replay":
        image = Image.from_json(args.image.read_text(encoding="utf-8"))
        witness = json.loads(args.witness.read_text(encoding="utf-8"))
        found = replay(image, contract, witness.get("witness", witness))
        print(json.dumps(found[:2], indent=1))
        return 0 if found else 1
    if args.cmd == "validate":
        image = reference_image(contract) if args.reference else Image.from_json(args.image.read_text(encoding="utf-8"))
        report = check_image(image, contract, args.trials, reference=args.reference)
        report["image_sha256"] = image_digest(image)
        print(json.dumps(report, indent=1))
        return 0 if report["verdict"] == "PASS" else 1

    try:
        edits = dict(e.split("=", 1) for e in args.edit)
        if edits:
            contract = edited(contract, **edits)
    except (KeyError, ValueError) as e:
        parser.error(f"--edit takes RULE=TIME, such as controller.t_low=\"1.3 us\": {e}")
    args.out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    if is_spi(contract):
        result = spi.compile_contract(contract)
    else:
        result = i2c.compile_contract(contract, budget=args.budget, respect_peer=not args.ignore_peer)
    compile_s = round(time.time() - started, 2)
    report = {"contract": contract.path, "edits": edits, "verdict": result.verdict, "reason": result.reason,
              "params": result.params, "resources": result.resources,
              "candidates_tried": result.candidates_tried, "compile_seconds": compile_s}
    status = 0 if result.verdict == "PASS" else 1
    if result.verdict == "PASS":
        name = Path(contract.path).stem if contract.path else contract.name
        write(args.out / f"{name}.asm", result.source)
        write(args.out / f"{name}.image.json", result.image.to_json())
        report["image_sha256"] = image_digest(result.image)
        report["certificate"] = result.certificate.splitlines()[0]
        checked = check_image(result.image, contract, args.trials)
        report["validation"] = checked
        if checked["verdict"] != "PASS":
            report["verdict"] = "REFUTED"
            report["reason"] = checked["reason"]
            write(args.out / "witness.json", json.dumps(checked["witness"], indent=1) + "\n")
            status = 1
        if args.compare and contract.reference:
            ref = reference_image(contract)
            report["reference"] = {"source": contract.reference, "image_sha256": image_digest(ref),
                                   "words": ref.used_words,
                                   "validation": check_image(ref, contract, args.trials, reference=True)}
    write(args.out / "report.json", json.dumps(report, indent=1) + "\n")
    print(f"{contract.path}: {report['verdict']}: {report['reason']}")
    if "validation" in report:
        val = report["validation"]
        print(f"  generated: {result.resources['words']} words, period {result.resources.get('period_ticks', '-')} "
              f"ticks, {val.get('runs', 0)} oracle runs in {val.get('seconds')} s")
        for b in val.get("bounds_from_host_write_ticks", []):
            print(f"    command {b['command']:#010x}: reply <= {b['reply']}, STOP <= {b['stop']} ticks")
    if "reference" in report:
        val = report["reference"]["validation"]
        print(f"  reference: {report['reference']['words']} words, verdict {val['verdict']} "
              f"{val.get('reason', '')}, structure: {val.get('structure', {}).get('failed', 'accepted')}")
    return status


if __name__ == "__main__":
    sys.exit(main())
