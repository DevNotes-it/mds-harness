#!/usr/bin/env python3
"""Discover and run the split metrics fixture suite."""

import sys
import unittest
from pathlib import Path

def _load_tests(start):
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.discover(
        str(start), pattern="metrics_*_test.py", top_level_dir=str(start)))
    suite.addTests(loader.discover(
        str(start / "ade"), pattern="*_test.py", top_level_dir=str(start)))
    return suite


if __name__ == "__main__":
    start = Path(__file__).resolve().parent
    result = unittest.TextTestRunner(verbosity=2).run(_load_tests(start))
    sys.exit(0 if result.wasSuccessful() else 1)
