"""Thin launcher so `python3 -m bounty_hunter` works from the repo root.

The real package lives in src/bounty_hunter/ (Python 3.10+ stdlib only).
This file only puts src/ on sys.path and hands off to the real CLI.
"""

import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_ROOT, "src"))

# If this launcher itself was registered under the package name, drop it so
# the real package in src/ can be imported.
sys.modules.pop("bounty_hunter", None)

if __name__ == "__main__":
    import importlib

    _main = importlib.import_module("bounty_hunter.__main__")
    raise SystemExit(_main.main())
