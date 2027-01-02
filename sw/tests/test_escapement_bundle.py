"""A project in one file (sw/escapement/bundle.py): what goes in comes out, and nothing in it is believed."""
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from escapement import Problem, Project, Simulator
from escapement import bundle as P
from escapement.project import pretty

REPO = Path(__file__).resolve().parents[2]
KINDS = ("uart-send", "i2c-eeprom")


@pytest.fixture(scope="module")
def packed():
    return {k: P.pack(Project.new(k, name=f"a folder of {k}"))[0] for k in KINDS}


def parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def sealed(files, **manifest):
    """The files with a manifest whose hashes are right, as anyone can write it."""
    m = {**json.loads(files["manifest.json"]), **manifest}
    m["files"] = {k: {"sha256": P._sha(v), "bytes": len(v)} for k, v in files.items() if k != "manifest.json"}
    return P.archive({**files, "manifest.json": P._json(m)})


def refused(data, code, field=None, by=P.verify):
    with pytest.raises(Problem) as e:
        by(data)
    assert e.value.code == code, e.value
    if field:
        assert e.value.field == field
    return e.value


@pytest.mark.parametrize("kind", KINDS)
def test_what_goes_in_comes_out_and_holds(packed, kind, tmp_path):
    steps, run = P.verify(packed[kind])
    assert run.passed and len(steps) == 6
    P.unpack(packed[kind], tmp_path / "again")
    again, made = Project.open(tmp_path / "again"), Project.new(kind)
    assert again.files == made.files and P.pack(again)[0] == packed[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_nothing_of_the_machine_or_the_folder_is_in_it(packed, kind):
    assert P.pack(Project.new(kind, name="other"))[0] == packed[kind]
    text = packed[kind].replace(b"github.com/parthDOOM", b"").lower()
    for private in (str(Path.home()), str(REPO), os.environ.get("USERNAME", "-none-"), "a folder of"):
        assert private.lower().encode() not in text and private.replace("\\", "/").lower().encode() not in text


def test_the_certificate_is_there_if_the_image_is_admitted(packed, monkeypatch):
    assert all("made/certificate.json" in parts(packed[k]) for k in KINDS)

    def refuse(*a):
        raise P.escproof.Rejected("PC 7: LINE is outside the supported subset")
    monkeypatch.setattr(P.escproof, "admit", refuse)
    data, run = P.pack(Project.new("uart-send"))
    assert run.passed and run.checked.admission["status"] == "UNSUPPORTED" and "made/certificate.json" not in parts(data)
    steps, _ = P.verify(data)
    assert len(steps) == 5


def test_a_run_that_failed_is_kept_as_a_failure():
    p = Project.new("i2c-eeprom").changed(address=0x52)
    data, run = P.pack(p)
    steps, again = P.verify(data)
    assert not run.passed and not again.passed and again.mismatch == run.mismatch and "FAIL" in steps[-1]


# ---- changes, each caught by the step that it concerns

def change(data, name, edit, seal):
    files = parts(data)
    files[name] = edit(files[name])
    return sealed(files) if seal else P.archive(files)


EDITS = {
    "project/contents.bin": lambda b: b[:-1] + b"F",
    "project/project.json": lambda b: b.replace(b'"clock_hz": 25000000', b'"clock_hz": 24000000'),
    "project/peer.json": lambda b: b.replace(b'"data": "03"', b'"data": "04"'),
    "made/image.json": lambda b: b.replace(b'"10": "0000004a"', b'"10": "0000004b"').replace(b'"used_words": 188', b'"used_words": 189'),
    "made/program.asm": lambda b: b.replace(b"DEV, 81", b"DEV, 82"),
    "made/result.json": lambda b: b.replace(b'"received": "03"', b'"received": "04"'),
    "sources/firmware/i2c_eeprom.asm": lambda b: b + b"; more\n"}


@pytest.mark.parametrize("name", EDITS)
def test_a_changed_file_is_found_by_its_hash_and_with_a_new_hash_by_making_it_again(packed, name):
    assert refused(change(packed["i2c-eeprom"], name, EDITS[name], seal=False), "bundle.damaged", name)
    e = refused(change(packed["i2c-eeprom"], name, EDITS[name], seal=True), "bundle.stale")
    wanted = {"project/contents.bin": "project.sha256", "project/project.json": "project.sha256", "project/peer.json": "project.sha256"}
    assert e.field == wanted.get(name, name)


def test_a_certificate_of_something_else_is_not_accepted(packed):
    other = P.pack(Project.new("uart-send").changed(tx=1))[0]
    files = {**parts(packed["uart-send"]), "made/certificate.json": parts(other)["made/certificate.json"]}
    refused(sealed(files), "bundle.stale", "made/certificate.json")
    c = json.loads(parts(packed["uart-send"])["made/certificate.json"])
    c["contexts"]["0"].pop(sorted(c["contexts"]["0"])[3])
    refused(sealed({**files, "made/certificate.json": P._json(c)}), "bundle.stale", "made/certificate.json")
    files.pop("made/certificate.json")
    refused(sealed(files), "bundle.stale", "made/certificate.json")


def test_results_of_other_tools_or_another_design_are_not_compared(packed):
    files = parts(packed["uart-send"])
    e = refused(sealed(files, tools="0" * 64), "bundle.other-tools", "manifest.tools")
    assert "escapement 0.1.0" in e.next
    r = json.loads(files["made/result.json"])
    r["target"]["isa"] = "4.0-other"
    refused(sealed({**files, "made/result.json": P._json(r)}), "bundle.stale", "target.isa")


def test_another_project_with_everything_made_again_is_valid_and_is_another_project(packed):
    data, _ = P.pack(Project.new("uart-send").changed(tx=3))
    steps, run = P.verify(data)
    assert run.passed and data != packed["uart-send"]


@pytest.mark.parametrize("change, code, field", [
    ({"schema": 2}, "bundle.schema", "manifest.schema"), ({"format": "zip"}, "bundle.malformed", "manifest.format"),
    ({"extra": 1}, "project.unknown-field", "manifest.extra"), ({"complete": "yes"}, "bundle.malformed", None)])
def test_a_manifest_of_another_kind(packed, change, code, field):
    refused(sealed(parts(packed["uart-send"]), **change), code, field)


# ---- archives made to do harm

def zipped(*entries, base=None):
    """A zip with entries (name or ZipInfo, data), after those of `base`."""
    out = io.BytesIO(base or b"")
    with zipfile.ZipFile(out, "a") as z:
        for name, data in entries:
            z.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("name", ["../evil", "/etc/evil", "project/../../evil", "project/a/b", "C:/evil", "project/a:b",
                                  "made/run.py", "sources/firmware/../evil.asm", "evil.exe", "project/"])
def test_a_name_that_does_not_belong_is_refused(packed, name):
    e = refused(zipped((name, b"x"), base=packed["uart-send"]), "bundle.malformed")
    assert "belong" in e.message


def test_a_backslash_in_a_name_is_refused_on_every_system(packed):
    data = zipped(("project/evil", b"x"), base=packed["uart-send"]).replace(b"project/evil", b"project\\evil")
    assert "belong" in refused(data, "bundle.malformed").message


def test_a_name_that_is_there_twice_is_refused(packed):
    with pytest.warns(UserWarning):
        data = zipped(("project/project.json", b"{}"), base=packed["uart-send"])
    refused(data, "bundle.malformed", "project/project.json")
    refused(zipped(("project/PROJECT.json", b"{}"), base=packed["uart-send"]), "bundle.malformed", "project/PROJECT.json")


def test_links_folders_and_oversize_files_are_refused(packed):
    link = zipfile.ZipInfo("project/link")
    link.create_system, link.external_attr = 3, 0o120777 << 16
    refused(zipped((link, b"/etc/passwd"), base=packed["uart-send"]), "bundle.malformed", "project/link")
    bomb = zipfile.ZipInfo("project/zeros")
    bomb.compress_type = zipfile.ZIP_DEFLATED
    refused(zipped((bomb, b"\0" * (P.ENTRY_BYTES + 1)), base=packed["uart-send"]), "bundle.malformed", "project/zeros")
    refused(zipped(*((f"project/{i}", b"") for i in range(30)), base=packed["uart-send"]), "bundle.malformed")
    many = [zipfile.ZipInfo(f"project/{i}") for i in range(6)]
    for i in many:
        i.compress_type = zipfile.ZIP_DEFLATED
    refused(zipped(*((i, b"\0" * P.ENTRY_BYTES) for i in many), base=packed["uart-send"]), "bundle.malformed")


def test_a_size_that_is_not_true_is_refused(packed):
    """The directory says 10 bytes, and there are more."""
    data = bytearray(zipped(("project/more", b"A" * 1000)))
    at = data.rindex(b"PK\x01\x02")
    data[at + 24:at + 28] = (10).to_bytes(4, "little")
    refused(bytes(data), "bundle.malformed")


@pytest.mark.parametrize("data", [b"", b"PK", b"not a zip at all", b"PK\x05\x06" + b"\0" * 18])
def test_what_is_no_bundle_is_refused(data):
    refused(data, "bundle.malformed")


def test_every_cut_and_every_changed_byte_is_refused(packed):
    """1 byte in 97 of a small bundle changed, and the file cut off at 40 places. Never anything but a Problem."""
    data = packed["uart-send"]
    for at in range(0, len(data), 97):
        bad = bytearray(data)
        bad[at] ^= 0x41
        try:
            P.read(bytes(bad))
        except Problem:
            continue
        assert parts(bytes(bad)) == parts(data)                  # a byte of a header that says nothing about the files
    for cut in range(0, len(data), len(data) // 40):
        refused(data[:cut], "bundle.malformed", by=P.read)


def test_a_changed_byte_in_a_compressed_copy_is_refused(packed):
    """`esc export` does not compress, but a file may have been packed again on its way."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts(packed["uart-send"]).items():
            z.writestr(name, data)
    whole = out.getvalue()
    for at in range(0, len(whole), 97):
        bad = bytearray(whole)
        bad[at] ^= 0x41
        try:
            P.read(bytes(bad))
        except Problem:
            continue
        assert parts(bytes(bad)) == parts(whole)


def test_a_file_that_the_project_does_not_name(packed):
    files = {**parts(packed["uart-send"]), "project/notes.txt": b"x"}
    refused(sealed(files), "bundle.malformed", "project/notes.txt")


# ---- without the data

def test_a_file_without_its_data_says_so(packed, tmp_path):
    p = Project.new("i2c-eeprom")
    data, _ = P.pack(p, without_data=True)
    assert set(parts(data)) == {"manifest.json", "README.txt", "project/project.json", "sources/isa/isa.yaml", "sources/firmware/i2c_eeprom.asm"}
    assert b"JANE" not in data and b"4A 41 4E 45" not in data and b"0000004a" not in data
    refused(data, "bundle.without-data")
    refused(data, "bundle.without-data", by=lambda d: P.unpack(d, tmp_path / "x"))


# ---- the command, and the other bundle format

def esc(*args):
    r = subprocess.run([sys.executable, "-m", "escapement", *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONPATH": str(REPO / "sw")})
    assert "Traceback" not in r.stderr
    return r


def test_the_command(tmp_path):
    esc("new", "uart-send", tmp_path / "p")
    out = tmp_path / "p.esc"
    assert esc("export", tmp_path / "p", "--out", out).returncode == 0
    assert out.read_bytes() == P.pack(Project.new("uart-send"))[0]
    assert esc("export", tmp_path / "p", "--out", out).returncode == 2                 # never over another file
    r = esc("verify", out)
    assert r.returncode == 0 and "admitted again" in r.stdout and "saw the same again: PASS" in r.stdout
    assert esc("import", out, tmp_path / "q").returncode == 0 and esc("import", out, tmp_path / "q").returncode == 2
    peer = tmp_path / "q" / "peer.json"
    peer.write_bytes(peer.read_bytes().replace(b'"expect": "48 69 21"', b'"expect": "48 69 20"'))
    assert esc("export", tmp_path / "q", "--out", tmp_path / "fails.esc").returncode == 0
    r = esc("verify", tmp_path / "fails.esc")
    assert r.returncode == 1 and "saw the same again: FAIL" in r.stdout and "step 1, byte 3" in r.stderr
    assert esc("verify", tmp_path / "nothing.esc").returncode == 2


def test_the_demo_board_s_bundle_has_the_same_image():
    """sw/rp2350/make_bundle.py builds the library's program by itself."""
    sys.path.insert(0, str(REPO / "sw" / "rp2350"))
    import make_bundle
    theirs = make_bundle.bundle(REPO / "firmware" / "uart_tx_gen.asm")
    i = Project.new("uart-send").check().image
    used = max(k for k, w in enumerate(i.words) if w) + 1
    assert theirs["words"] == i.words[:used] and theirs["tape"] == {str(a): i.tape[a] for a in i.tape_used}
    assert theirs["cfg"] == [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask]


def test_pretty_json_is_read_back_the_same():
    for k in KINDS:
        for name, data in Project.new(k).files.items():
            if name.endswith(".json"):
                assert pretty(json.loads(data)) == data


def test_the_run_of_an_imported_project_is_the_run_of_the_first(packed, tmp_path):
    a = Simulator().run(Project.new("i2c-eeprom")).record
    P.unpack(packed["i2c-eeprom"], tmp_path / "x")
    assert Simulator().run(Project.open(tmp_path / "x")).record == a
