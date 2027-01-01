"""Is the bundle of held-out round 3 still the one that was published before its draw? It only reads.

    python heldout/check_round3.py                      # both from Git's history, which needs a full clone
    python heldout/check_round3.py --bundle heldout/round3 --files COMMIT

pool.json was published in commit ff69df0, a day before the random number. Its hash is written here, and everything else
hangs on it: the pool has the hashes of the rules, the briefs, their conventions, draw.py and the manifest, and the
manifest those of the chip's sources and tools at the commit it names. --bundle and --files take a commit or a folder.

It does not look at the random number or at what was drawn: that is draw.py's work."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROUND = "heldout/round3"
PUBLISHED = "ff69df03168045e003759ef8a46e803b5410aecd"
POOL = "e27421b94ea8dff2542b8ddf8877f010f748824933239a3b48d21d6f6c1f4b4b"
ONE_EACH = {"README.md": "rules_sha256", "MANIFEST.json": "manifest_sha256", "briefs/README.md": "conventions_sha256",
            "draw.py": "draw_sha256"}


class Refused(Exception):
    """Something is not what was published."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reader(where: str, base: str = ""):
    """path -> bytes, from a folder or from a commit."""
    if Path(where).is_dir():
        def read(path):
            try:
                return (Path(where) / path).read_bytes()
            except OSError:
                raise Refused(f"{path} is missing in {where}") from None
    else:
        def read(path):
            r = subprocess.run(["git", "cat-file", "blob", f"{where}:{base}{path}"], cwd=REPO, capture_output=True)
            if r.returncode:
                raise Refused(f"{base}{path} is missing in commit {where[:12]}")
            return r.stdout
    return read


def check(bundle, files=None, pool_sha=POOL):
    """All that is wrong, as a list, and what was compared. `files` is a reader, or None for the commit in the manifest."""
    wrong, seen = [], []

    def same(read, path, want, kind):
        try:
            got = digest(read(path))
        except Refused as e:
            wrong.append(str(e))
            return False
        seen.append(kind)
        if got != want:
            wrong.append(f"{kind} {path} has changed: {got[:12]}, published {want[:12]}")
        return got == want

    if not same(bundle, "pool.json", pool_sha, "the pool"):
        return wrong, seen                           # nothing that it says counts any more
    pool = json.loads(bundle("pool.json"))
    for path, field in ONE_EACH.items():
        same(bundle, path, pool[field], "a page of the round")
    for task in pool["tasks"]:
        same(bundle, f"briefs/{task['id']}.md", task["sha256"], "a brief")
    if not any("MANIFEST.json" in w for w in wrong):
        manifest = json.loads(bundle("MANIFEST.json"))
        read = files or reader(manifest["commit"])
        for path, want in manifest["files"].items():
            same(read, path, want, "a tool or source")
        image = manifest["fpga_image"]
        try:
            if image["sha256"] not in read(image["record"]).decode():
                wrong.append(f"{image['record']} does not name the FPGA image {image['sha256'][:12]}")
        except Refused as e:
            wrong.append(str(e))
    return wrong, seen


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bundle", default=PUBLISHED, help="commit or folder of the round's files")
    ap.add_argument("--files", help="commit or folder of the chip's sources and tools; the manifest's commit if left out")
    a = ap.parse_args(argv)
    wrong, seen = check(reader(a.bundle, ROUND + "/"), reader(a.files) if a.files else None)
    for w in wrong:
        print("REFUSED:", w)
    print(", ".join(f"{seen.count(k)} x {k}" for k in dict.fromkeys(seen)) + " compared")
    if not wrong:
        print("The bundle is as published. The FPGA image is known by the hash in its record: the file is not in the "
              "repository.\nEXCLUDED.md and examples.py have no hash in the pool; the commit alone fixes them.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
