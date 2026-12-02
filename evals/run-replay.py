#!/usr/bin/env python3
"""Run the offline replay suite from the repository root.

    python evals/run-replay.py --all
    python evals/run-replay.py --case n03-intermediate-hop --trajectory oracle

Exits non-zero when an observed outcome disagrees with the case oracle.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "v0.1"))

from harness.runner import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
