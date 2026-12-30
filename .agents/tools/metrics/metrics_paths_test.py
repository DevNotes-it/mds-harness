#!/usr/bin/env python3
"""Fixture tests for MetricsPathsTest."""

import unittest

import metrics_paths as paths

from metrics_test_base import MetricsTestBase

class MetricsPathsTest(MetricsTestBase):
    def test_malformed_file_uri_is_ignored(self):
        self.assertIsNone(paths._cursor_uri_path("file://[::1"))
        db = self.tmp / "cursor-malformed-uri.db"
        self.make_cursor_db(db, {"composer-1": {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": "file://[::1",
            },
        }})
        self.assertEqual(self.flush("cursor", cursor_db=db), 0)
        self.assertEqual(self.entries(), [])

    def test_under_or_equal_handles_filesystem_root(self):
        self.assertTrue(paths.under_or_equal("/tmp/example", "/"))
        self.assertTrue(paths.under_or_equal("/tmp/example", "/tmp/example"))
        self.assertFalse(paths.under_or_equal("/tmp2/example", "/tmp"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
