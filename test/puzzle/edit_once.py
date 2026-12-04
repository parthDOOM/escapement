"""Replace one exact string in a file, once; fail if it is not there (for proof controls).

    python3 edit_once.py FILE OLD NEW
"""

import sys
from pathlib import Path

path, old, new = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = path.read_text()
if text.count(old) != 1:
    sys.exit(f"{path}: expected exactly one {old!r}, found {text.count(old)}")
path.write_text(text.replace(old, new), newline="\n")
print(f"control: {old!r} -> {new!r}")
