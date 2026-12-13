"""Which packages from requirements.txt are not installed for THIS Python (v1.0.28).

  python -m hark_manager.req_check [requirements.txt]
prints one missing package per line and exits 1 when any is missing, 0 when all are there. Used by
RUN_HARK_MANAGER.bat (then pip install -r requirements.txt with the same Python); stdlib only, imports nothing it checks."""
import os
import re
import sys
from importlib import metadata


def requirements(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            name = re.split(r"[<>=!~;\[\s]", line, 1)[0].strip()
            if name:
                out.append(name)
    return out


def missing(path):
    bad = []
    for name in requirements(path):
        try:
            metadata.version(name)
        except metadata.PackageNotFoundError:
            bad.append(name)
    return bad


if __name__ == "__main__":
    p = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "requirements.txt")
    m = missing(p)
    for n in m:
        print(n)
    sys.exit(1 if m else 0)
