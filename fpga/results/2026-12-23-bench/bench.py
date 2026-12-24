import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent
STAGE = EVIDENCE / 'stage'
PORT = __import__('os').environ.get('ESC_PICO', 'COM8')


def pico(*args, log=None, check=True):
    result = subprocess.run(['mpremote', 'connect', PORT, *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf-8', errors='replace', timeout=900)
    if log:
        with (EVIDENCE / log).open('a', encoding='utf-8', newline='\n') as output:
            output.write(result.stdout)
    if check and result.returncode:
        raise RuntimeError(f'Pico {args[0]} exited {result.returncode}: {result.stdout[-1000:]}')
    return result


def hashes(mapping, log):
    records = pico('fs', 'sha256sum', *mapping, log=log).stdout
    got = dict(re.findall(r'^sha256sum (:.+)\s*\n([0-9a-f]{64})\s*$', records, re.MULTILINE))
    mismatches = [remote for remote, path in mapping.items()
                  if got.get(remote) != hashlib.sha256(path.read_bytes()).hexdigest()]
    if mismatches:
        raise RuntimeError(f'Pico hash mismatches: {mismatches}')
    print(f'Verified {len(mapping)} Pico files by SHA-256', flush=True)


def stage(code, log):
    result = pico('mount', STAGE, 'exec', "import sys, gc\nsys.path.insert(0, '/remote')\ngc.collect()\n"
                  "import bringup\ngc.collect()\nimport barepico, protocol\ngc.collect()\n"
                  "assert all(m.__file__.startswith('/remote/') for m in (barepico, bringup, protocol))\n"
                  "print(bringup.__file__, protocol.__file__)\n" + code, log=log, check=False)
    for line in result.stdout.splitlines():
        if line.startswith('[') or line.startswith('bring-up ') or 'Traceback' in line:
            print(line, flush=True)
    return not result.returncode and 'bring-up PASSED' in result.stdout


def run_batch(batch, prefix):
    root = f'{prefix}_{batch}'
    directory, proof = root + '/bundles', root + '/proof.json'
    files = {f':{directory}/{path.name}': path for path in sorted((STAGE / f'batch-{batch}').iterdir())}
    expected = {json.loads(path.read_bytes())['name'] for path in files.values() if path.suffix == '.json'}
    assert 0 < len(expected) <= 40
    deploy = f'deploy-batch-{batch}.log'
    saved = EVIDENCE / f'proof-batch-{batch}.json'
    pico('exec', f'import os; os.mkdir({root!r}); os.mkdir({directory!r})', log=deploy)
    try:
        pico('fs', '--no-verbose', 'cp', *files.values(), f':{directory}/', log=deploy)
        hashes(files, deploy)
        passed = stage(f"bringup.run(io=barepico.open_io(sys_hz=125000000), "
                       f"bundles={directory!r}, proof={proof!r}, stages=[5], keep_going=True)",
                       f'bringup-batch-{batch}.log')
        pico('fs', 'cp', f':{proof}', saved, log=deploy)
        hashes({f':{proof}': saved}, deploy)
        actual = set(json.loads(saved.read_bytes()))
        if actual != expected:
            raise RuntimeError(f'Batch {batch} missing records: {expected - actual}; extra: {actual - expected}')
        return passed
    finally:
        cleanup = (f'import os\nfor file in os.listdir({directory!r}):\n os.remove({directory!r}+"/"+file)\n'
                   f'os.rmdir({directory!r})\nif "proof.json" in os.listdir({root!r}):\n os.remove({proof!r})\n'
                   f'os.rmdir({root!r})')
        pico('exec', cleanup, log=deploy)


def main():
    command = sys.argv[1]
    if command == 'bringup':
        return 0 if stage("bringup.run(io=barepico.open_io(sys_hz=125000000), stages=[0,1,2,3,4], proof=None)",
                          'bringup-25mhz.log') else 1
    if command == 'refusal':
        result = pico('mount', STAGE, 'exec', "import sys, gc\nsys.path.insert(0, '/remote')\ngc.collect()\n"
                      "import bringup\ngc.collect()\nimport latebench\ngc.collect()\n"
                      "assert latebench.__file__.startswith('/remote/')\n"
                      "assert latebench.run(bundles='/remote/refused') == []",
                      log='refusal-25mhz.log', check=False)
        print(result.stdout, end='', flush=True)
        return result.returncode
    if command != 'firmware':
        raise ValueError(command)
    inspect = "import os; print(sorted(os.listdir('/'))); print(os.statvfs('/')[3])"
    before = pico('exec', inspect, log='pico-before.txt').stdout
    prefix = f'/esc_bench1224_{int(time.time())}'
    results = []
    try:
        for batch in range(3):
            try:
                results.append(run_batch(batch, prefix))
            except Exception as error:
                results.append(False)
                print(f'Batch {batch} error: {error}', flush=True)
    finally:
        after = pico('exec', inspect, log='pico-after.txt').stdout
        if before != after:
            raise RuntimeError('Pico listing or available flash blocks changed')
        print('Pico listing and available flash blocks unchanged', flush=True)
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
