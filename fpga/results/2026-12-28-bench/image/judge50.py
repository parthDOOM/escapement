"""judge50.py: the 50 MHz run's recorded programs against the model (firmware50/seed13), as judge.py does for the 25 MHz run"""
import collections, json, os, sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
H = Path(__file__).resolve().parent; F = H / "firmware50/seed13"
sys.path[:0] = [str(H / "repo/sw"), str(H / "repo/sw/rp2350")]
sys.argv = sys.argv[:1]
from replay_check import check, image_of
def replay(name, bundle, row): return check(name, image_of(name, bundle), row["replay"])
if __name__ == "__main__":
    bundles = {b["name"]: b for p in (H / "stage/bundles").glob("*.json") for b in [json.loads(p.read_bytes())]}
    proof = {}
    for n in range(3): proof.update(json.loads((F / f"proof-batch-{n}.json").read_bytes()))
    late = json.loads((F / "late/proof.json").read_bytes()); assert set(late) == {n for n, r in proof.items() if not r["digest_ok"]}, set(late)
    proof.update(late); assert proof.keys() == bundles.keys() and len(proof) == 112
    bad = 0
    with ProcessPoolExecutor(max_workers=6) as pool:
        jobs = {pool.submit(replay, n, bundles[n], r): n for n, r in proof.items() if r["kind"] == "replay"}
        for f in as_completed(jobs):
            ok, detail = f.result(); bad += not ok; print(jobs[f], "PASS" if ok else "FAIL", detail, flush=True); proof[jobs[f]]["digest_ok"] = ok
    fix = {"eth_edges", "eth_rx_bench", "eth_rx_bench_one", "eth_trx", "logic_analyzer_stream"}
    print(dict(collections.Counter(("fixture" if Path(n).stem in fix else "library", r["kind"], r["digest_ok"]) for n, r in proof.items())), "failed", bad)
    sys.exit(bool(bad))
