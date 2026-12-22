import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent
REPO = EVIDENCE.parents[1] / 'wt-i2c-contract'
sys.path[:0] = [str(REPO / part) for part in ('sw', 'sw/rp2350')]
from replay_check import check, image_of


def replay(name, bundle, telemetry):
    return check(name, image_of(name, bundle), telemetry['replay'])


def dump(name, content):
    (EVIDENCE / name).write_bytes((json.dumps(content, separators=(',', ':')) + '\n').encode())


def main():
    bundles = {bundle['name']: bundle for path in (EVIDENCE / 'stage/bundles').glob('*.json')
               for bundle in [json.loads(path.read_bytes())]}
    proof = {}
    for batch in (0, 1):
        batch_proof = json.loads((EVIDENCE / f'proof-batch-{batch}.json').read_bytes())
        assert len(batch_proof) == 48 and not (proof.keys() & batch_proof.keys())
        proof.update(batch_proof)
    assert proof.keys() == bundles.keys() and len(proof) == 96
    dump('proof-raw.json', proof)
    errors = []
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        pending = {pool.submit(replay, name, bundles[name], row): name for name, row in proof.items()
                   if row['kind'] == 'replay'}
        for future in as_completed(pending):
            name = pending[future]
            ok, detail = future.result()
            print(name, 'PASS' if ok else 'FAIL', detail, flush=True)
            proof[name].update(digest_ok=ok, replay_checked=True)
    counts = collections.Counter()
    for name, row in proof.items():
        bundle = bundles[name]
        kind = row['kind']
        library = name.endswith('.asm')
        if kind != bundle['expect']['kind'] or not row['digest_ok']:
            errors.append((name, 'digest or kind'))
        if kind == 'none' and library:
            errors.append((name, 'library program without a model prediction'))
        if kind == 'replay' and not row.get('replay_checked'):
            errors.append((name, 'missing replay verdict'))
        for ctx, status, bound in bundle['cert']:
            if status != 'CHECKED' or (bound is not None and (row['tele'][ctx] >> 16) < bound):
                errors.append((name, f'certificate or lead for context {ctx}'))
        counts['library' if library else 'fixture', kind] += 1
    dump('proof.json', proof)
    print(dict(counts), flush=True)
    if errors:
        print(errors, flush=True)
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main())
