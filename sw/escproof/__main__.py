"""escproof command line.

  python -m escproof certify IMAGE.json --clock HZ --out CERT.json
  python -m escproof admit IMAGE.json CERT.json --clock HZ        exit 0 when admitted
  python -m escproof corpus [--out REPORT.json]    kernel and escert on firmware/*.asm

Run from the repository root with sw/ on PYTHONPATH.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from escasm import Image, assemble
from escert import certify as escert

from . import admit, certify
from .kernel import Rejected

ROOT = Path(__file__).resolve().parents[2]


def corpus():
    rows = []
    for path in sorted((ROOT / "firmware").glob("*.asm")):
        try:
            image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=path.name)
        except Exception as error:          # a module that needs parameters to assemble
            rows.append({"firmware": path.name, "escert": None, "kernel": f"not assembled: {error}"})
            continue
        statuses = [c.status for c in escert(image)]
        started = time.time()
        try:
            cert = certify(image, 25_000_000)
            summary = admit(image, json.loads(json.dumps(cert)), 25_000_000)
            verdict = "accepted"
            states = sum(summary["states_checked"].values())
        except Rejected as error:
            verdict, states = f"refused: {error}", 0
        rows.append({"firmware": path.name, "escert": statuses, "kernel": verdict, "states": states,
                     "seconds": round(time.time() - started, 3)})
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(prog="escproof", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("certify")
    c.add_argument("image", type=Path)
    c.add_argument("--clock", type=int, required=True)
    c.add_argument("--out", type=Path, required=True)
    a = sub.add_parser("admit")
    a.add_argument("image", type=Path)
    a.add_argument("certificate", type=Path)
    a.add_argument("--clock", type=int, required=True)
    k = sub.add_parser("corpus")
    k.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.cmd == "corpus":
        rows = corpus()
        accepted = [r for r in rows if r["kernel"] == "accepted"]
        unsound = [r for r in accepted if r["escert"] and any(s != "CHECKED" for s in r["escert"])]
        summary = {"firmware": len(rows), "accepted": len(accepted),
                   "accepted_without_escert_checked": len(unsound), "rows": rows}
        if args.out:
            args.out.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
        for r in rows:
            print(f"{r['firmware']:24} escert {r['escert']}  kernel {r['kernel'][:80]}")
        print(f"accepted {len(accepted)} of {len(rows)}; accepted without escert CHECKED: {len(unsound)}")
        return 1 if unsound else 0
    image = Image.from_json(args.image.read_text(encoding="utf-8"))
    if args.cmd == "certify":
        cert = certify(image, args.clock)
        args.out.write_text(json.dumps(cert) + "\n", encoding="utf-8", newline="\n")
        print(f"certificate for {cert['binding']['image_sha256']}: "
              f"{ {k: len(v) for k, v in cert['contexts'].items()} } states")
        return 0
    try:
        cert = json.loads(args.certificate.read_text(encoding="utf-8"))
        print(json.dumps(admit(image, cert, args.clock)))
        return 0
    except (Rejected, ValueError) as error:
        print(f"REFUSED: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
