#!/usr/bin/env python3
"""Discover and run the split metrics fixture suite."""

import sys
import unittest
from pathlib import Path

if __name__ == "__main__":
    start = str(Path(__file__).resolve().parent)
    unittest.main(
        module=None,
        argv=[sys.argv[0], "discover", "-s", start, "-t", start,
              "-p", "metrics_*_test.py", "-v"],
    )
