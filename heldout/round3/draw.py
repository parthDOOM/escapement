"""Pick two tasks of each group with a public random number that was named before it existed.

    python heldout/round3/draw.py POOL.json PULSE.json CHAIN_HASH
    python heldout/round3/draw.py --selftest

PULSE.json is the drand answer for the round that POOL.json names, saved as it came. This script does not check its
signature: do that first, with a drand client and the hash of the chain."""
import hashlib
import json
import re
import sys
from pathlib import Path

GROUPS = ("responder", "turnaround", "stream")
HEX = re.compile("[0-9a-f]{64}")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def once(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "a JSON key appears twice")
    return d


def draw(pool_bytes: bytes, pulse_bytes: bytes, chain: str, root: Path | None = None) -> dict:
    pool, pulse = (json.loads(b.decode("utf-8"), object_pairs_hook=once) for b in (pool_bytes, pulse_bytes))
    require(HEX.fullmatch(chain) and pool["chain"] == chain, "another chain")
    require(type(pool["round"]) is int and pool["round"] > 0 and pulse["round"] == pool["round"], "another round")
    seed = pulse["randomness"]
    require(HEX.fullmatch(seed), "the random number is not 64 lowercase hex digits")
    if "signature" in pulse:
        require(digest(bytes.fromhex(pulse["signature"])) == seed, "the number is not the hash of its signature")
    tasks = pool["tasks"]
    require(len(tasks) == 12 and len({t["id"] for t in tasks}) == 12, "twelve different tasks are needed")
    require(len({t["sha256"] for t in tasks}) == 12, "two briefs are the same")
    require(HEX.fullmatch(pool["rules_sha256"]), "no hash of the rules")
    if root:
        require(digest((root / "README.md").read_bytes()) == pool["rules_sha256"], "the rules have changed")
        for t in tasks:
            require(digest((root / "briefs" / f"{t['id']}.md").read_bytes()) == t["sha256"], f"{t['id']} has changed")
    out = {"pool_sha256": digest(pool_bytes), "pulse_sha256": digest(pulse_bytes), "chain": chain,
           "round": pool["round"], "randomness": seed, "groups": {}}
    for g in GROUPS:
        rows = sorted((digest("\n".join(("escapement-draw-v1", out["pool_sha256"], seed, g, t["id"],
                                         t["sha256"])).encode("ascii")), t["id"]) for t in tasks if t["group"] == g)
        require(len(rows) == 4, f"four tasks are needed in {g}")
        out["groups"][g] = {"ranked": rows, "selected": [name for _, name in rows[:2]]}
    return out


def selftest():
    tasks = [{"group": g, "id": g + str(i), "sha256": digest((g + str(i)).encode())} for g in GROUPS for i in range(4)]
    pool = {"rules_sha256": "b" * 64, "chain": "a" * 64, "round": 1, "tasks": tasks}
    sig = "00" * 96
    pulse = {"round": 1, "randomness": digest(bytes.fromhex(sig)), "signature": sig}

    def run(p=pool, b=pulse, c="a" * 64):
        return draw(json.dumps(p).encode(), json.dumps(b).encode(), c)

    assert run() == run() and len({x for g in run()["groups"].values() for x in g["selected"]}) == 6
    bad = [dict(c="c" * 64), dict(b=dict(pulse, round=2)), dict(b=dict(pulse, randomness="0" * 64)),
           dict(b=dict(pulse, randomness="x" * 64)), dict(p=dict(pool, tasks=tasks[:-1])),
           dict(p=dict(pool, tasks=tasks[:-1] + [tasks[0]])),
           dict(p=dict(pool, tasks=tasks[:-1] + [dict(tasks[-1], group="stream2")]))]
    for args in bad:
        try:
            run(**args)
        except ValueError:
            continue
        raise AssertionError(f"accepted: {list(args)}")
    print(f"the draw repeats, and {len(bad)} faulty inputs are refused")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    elif len(sys.argv) == 4:
        path = Path(sys.argv[1])
        print(json.dumps(draw(path.read_bytes(), Path(sys.argv[2]).read_bytes(), sys.argv[3],
                              path.resolve().parent), indent=2))
    else:
        raise SystemExit(__doc__)
