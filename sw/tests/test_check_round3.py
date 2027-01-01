"""heldout/check_round3.py accepts the published bundle of held-out round 3 and refuses one with anything changed."""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ROUND3 = REPO / "heldout" / "round3"
spec = importlib.util.spec_from_file_location("check_round3", REPO / "heldout" / "check_round3.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def files_of(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def copy(tmp_path):
    """The bundle, and the files that its manifest lists: three small ones here, so that the manifest and the pool are
    written for them. Returns the two folders and the hash of this pool."""
    bundle, tree = tmp_path / "round3", tmp_path / "tree"
    shutil.copytree(ROUND3, bundle, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = json.loads((bundle / "MANIFEST.json").read_bytes())
    manifest["files"] = {}
    for name in ("docs/32-UNDERSTUDY.md", "src/esc_core.v", "sw/escasm/asm.py"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes(name.encode())
        manifest["files"][name] = C.digest(name.encode())
    record = tree / manifest["fpga_image"]["record"]
    record.parent.mkdir(parents=True)
    record.write_bytes(b"chip.fs " + manifest["fpga_image"]["sha256"].encode())
    (bundle / "MANIFEST.json").write_bytes(json.dumps(manifest).encode())
    return bundle, tree, rehash(bundle)


def rehash(bundle):
    """The pool with the hashes of what is there now, as a forger would write it."""
    pool = json.loads((bundle / "pool.json").read_bytes())
    for path, field in C.ONE_EACH.items():
        pool[field] = C.digest((bundle / path).read_bytes())
    for t in pool["tasks"]:
        t["sha256"] = C.digest((bundle / "briefs" / f"{t['id']}.md").read_bytes())
    (bundle / "pool.json").write_bytes(json.dumps(pool).encode())
    return C.digest((bundle / "pool.json").read_bytes())


def wrong(bundle, tree, pool_sha):
    return C.check(C.reader(str(bundle)), C.reader(str(tree)), pool_sha)[0]


def test_the_pages_in_the_tree_are_the_published_ones():
    """With the hash of the pool as published. What the manifest lists is compared at its own commit, by the command."""
    before = files_of(ROUND3)
    nothing = C.check(C.reader(str(ROUND3)), lambda path: b"")[0]
    assert all(" a tool or source " in f" {w}" or "FPGA image" in w for w in nothing)
    assert files_of(ROUND3) == before


def test_an_untouched_copy_passes(copy):
    assert wrong(*copy) == []


@pytest.mark.parametrize("path, says", [
    ("README.md", "a page of the round README.md"), ("MANIFEST.json", "a page of the round MANIFEST.json"),
    ("briefs/README.md", "a page of the round briefs/README.md"), ("draw.py", "a page of the round draw.py"),
    *[(f"briefs/{t['id']}.md", f"a brief briefs/{t['id']}.md")
      for t in json.loads((ROUND3 / "pool.json").read_bytes())["tasks"]],
    ("docs/32-UNDERSTUDY.md", "a tool or source docs/32"), ("src/esc_core.v", "a tool or source src/esc_core.v"),
    ("sw/escasm/asm.py", "a tool or source sw/escasm/asm.py")])
def test_one_changed_byte_or_a_missing_file_is_refused_by_name(copy, path, says):
    bundle, tree, sha = copy
    f = (bundle if (bundle / path).exists() else tree) / path
    was = f.read_bytes()
    f.write_bytes(was + b"\n")
    assert [w for w in wrong(bundle, tree, sha) if w.startswith(says)] and len(wrong(bundle, tree, sha)) == 1
    f.unlink()
    assert wrong(bundle, tree, sha) == [f"{path} is missing in {bundle if f.is_relative_to(bundle) else tree}"]
    f.write_bytes(was)
    assert wrong(bundle, tree, sha) == []


def test_another_pool_is_refused_even_if_all_its_hashes_are_right(copy):
    bundle, tree, sha = copy
    (bundle / "briefs" / "adb.md").write_bytes(b"an easier task")
    forged = rehash(bundle)
    assert wrong(bundle, tree, forged) == []         # consistent in itself
    assert len(wrong(bundle, tree, sha)) == 1 and wrong(bundle, tree, sha)[0].startswith("the pool pool.json has changed")


def test_a_record_of_another_fpga_image_is_refused(copy):
    bundle, tree, sha = copy
    f = tree / json.loads((bundle / "MANIFEST.json").read_bytes())["fpga_image"]["record"]
    f.write_bytes(b"chip.fs " + b"0" * 64)
    assert len(wrong(bundle, tree, sha)) == 1 and "FPGA image" in wrong(bundle, tree, sha)[0]
