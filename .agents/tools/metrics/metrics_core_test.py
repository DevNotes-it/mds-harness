#!/usr/bin/env python3
"""Fixture tests for MetricsCoreTest."""

import json
import sqlite3
import unittest

import metrics_core as core

from metrics_test_base import MetricsTestBase

class MetricsCoreTest(MetricsTestBase):
    def test_oversized_numeric_timestamps_are_safe(self):
        self.assertIsNone(core.epoch_to_iso(10 ** 1000))
        db = self.tmp / "opencode-huge-timestamp.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        data = {
            "role": "assistant", "tokens": {"input": 1, "output": 2},
            "modelID": "model", "providerID": "provider",
            "time": 10 ** 1000,
        }
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (json.dumps(data),))
        con.commit()
        con.close()
        self.assertEqual(self.flush("opencode", opencode_db=db), 0)
        self.assertEqual(len(self.entries()), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
