#!/usr/bin/env python3
"""Every file the documents point at, and every file a bench record lists, is in the repository.

Two checks, on the files git tracks or would add (an ignored file counts as missing):

* each relative link in a Markdown file names a file or folder that is there, and each `#anchor`
  into a Markdown file names one of its headings;
* each `SHA256SUMS` of a bench record lists files that are there with that hash. A checksum list
  kept inside the record (`*SHA256SUMS.txt`) may also name raw captures, which must then appear in
  the record's `NOT-INCLUDED.sha256`.

The 22 December 2026 bench record was first committed without its logs, because `.gitignore` drops
`*.log`: 37 links led nowhere and the site could not be built. Nothing looked for that.

    python scripts/check_records.py
"""

import collections
import hashlib
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
HEADING = re.compile(r"\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")


def repo_files(root=ROOT):
    """The files git tracks or would add, as forward-slash paths. Ignored files are left out."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-c", "-o",
                          "--exclude-standard"], capture_output=True, check=True).stdout
    return {f for f in out.decode().split("\0") if f and (root / f).is_file()}


def slug(heading):
    """The anchor GitHub gives a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def prose(text):
    """(line number, line) of a Markdown text outside its fenced code."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            yield number, line


def anchors(text):
    seen, found = collections.Counter(), set()
    for _, line in prose(text):
        match = HEADING.match(line)
        if match:
            name = slug(match[1])
            found.add(f"{name}-{seen[name]}" if seen[name] else name)
            seen[name] += 1
    return found | set(re.findall(r'(?:id|name)="([^"]+)"', text))


def check_links(root, files):
    """(links read, problems)."""
    folders = {str(p).replace("\\", "/") for f in files for p in Path(f).parents}
    text = {f: (root / f).read_text(encoding="utf-8", errors="replace")
            for f in files if f.endswith(".md")}
    known, count, bad = {}, 0, []
    for name in sorted(text):
        for number, line in prose(text[name]):
            for match in LINK.finditer(CODE.sub("", line)):
                url = urllib.parse.unquote(match[1])
                if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", url) or url.startswith("/"):
                    continue
                count += 1
                path, _, anchor = url.partition("#")
                target = (os.path.normpath(os.path.join(os.path.dirname(name), path))
                          .replace("\\", "/") if path else name)
                if target not in files and target not in folders:
                    bad.append(f"{name}:{number}: {url}: not in the repository")
                elif anchor and target in text:
                    if target not in known:
                        known[target] = anchors(text[target])
                    if anchor not in known[target]:
                        bad.append(f"{name}:{number}: {url}: no such heading")
    return count, bad


def sums(path):
    """(hash, listed path) of each line of a checksum list."""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            digest, name = line.split(None, 1)
            yield digest.lower(), os.path.normpath(name.strip().lstrip("*")).replace("\\", "/")


def check_sums(root, files):
    """(files checked, problems)."""
    count, bad = 0, []
    for name in sorted(files):
        folder, base = os.path.split(name)
        if base == "SHA256SUMS":
            for digest, item in sums(root / name):
                count += 1
                target = f"{folder}/{item}" if folder else item
                if target not in files:
                    bad.append(f"{name}: {item}: not in the repository")
                elif hashlib.sha256((root / target).read_bytes()).hexdigest() != digest:
                    bad.append(f"{name}: {item}: the file has another hash")
        elif base.endswith("SHA256SUMS.txt"):
            record = next((p for p in Path(name).parents
                           if f"{p.as_posix()}/NOT-INCLUDED.sha256" in files), None)
            left_out = ({d for d, _ in sums(root / record / "NOT-INCLUDED.sha256")}
                        if record else set())
            here = {hashlib.sha256((root / f).read_bytes()).hexdigest() for f in files
                    if record and f.startswith(f"{record.as_posix()}/")}
            for digest, item in sums(root / name):
                count += 1
                if digest not in left_out and digest not in here:
                    bad.append(f"{name}: {item}: neither in the record nor in NOT-INCLUDED.sha256")
    return count, bad


def main():
    files = repo_files()
    links, bad_links = check_links(ROOT, files)
    listed, bad_sums = check_sums(ROOT, files)
    for problem in bad_links + bad_sums:
        print(problem)
    print(f"{links} links, {len(bad_links)} broken; {listed} listed files, {len(bad_sums)} wrong")
    if not links or not listed:
        print("nothing to check: is this the repository?")
        return 1
    return 1 if bad_links or bad_sums else 0


if __name__ == "__main__":
    sys.exit(main())
