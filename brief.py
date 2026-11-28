#!/usr/bin/env python3
"""TraceBrief CLI entry point. Thin shim: adds src/ to the path and runs
the real CLI in tracebrief.cli. Run from the repo root:

    python3 brief.py --mock
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "src"))

from tracebrief.cli import main

if __name__ == "__main__":
    sys.exit(main())
