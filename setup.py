"""The package carries copies of the files in sw/escapement/packaged.txt, laid out as in the repository, and their
SHA-256. Everything else about it is in pyproject.toml."""
import hashlib
import json
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

ROOT = Path(__file__).resolve().parent


def listed():
    lines = (ROOT / "sw" / "escapement" / "packaged.txt").read_text(encoding="utf-8").splitlines()
    return [x.strip() for x in lines if x.strip() and not x.startswith("#")]


class WithTools(build_py):
    def run(self):
        super().run()
        home, files = Path(self.build_lib) / "escapement", {}
        for name in listed():
            data = (ROOT / name).read_bytes()
            files[name] = hashlib.sha256(data).hexdigest()
            out = home / "_tools" / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        (home / "_built.json").write_bytes((json.dumps({"files": files}, indent=1) + "\n").encode())


class WithSources(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        for name in listed():
            out = Path(base_dir) / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes((ROOT / name).read_bytes())


setup(cmdclass={"build_py": WithTools, "sdist": WithSources})
