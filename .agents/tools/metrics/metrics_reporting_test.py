#!/usr/bin/env python3
"""Fixture tests for MetricsReportingTest."""

import json
import unittest
from pathlib import Path

import mds_metrics
import metrics_reporting as reporting

from metrics_test_base import MetricsTestBase

class MetricsReportingTest(MetricsTestBase):
    def test_metrics_read_error_is_fatal_for_flush_and_render(self):
        from unittest import mock

        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "v": 1, "ts": "2026-12-29T10:00:00Z", "source": "opencode",
            "task": "task-x", "session": "ses", "message": "msg",
            "agent": "main", "model": "model", "provider": "provider",
            "tokens": {"input": 1, "output": 2},
        }) + "\n")
        original_read_bytes = Path.read_bytes

        def deny_metrics_read(path, *args, **kwargs):
            if path == metrics:
                raise PermissionError(13, "simulated read failure", str(path))
            return original_read_bytes(path, *args, **kwargs)

        with mock.patch.object(Path, "read_bytes", deny_metrics_read):
            self.assertEqual(self.flush("opencode"), 1)
            self.assertEqual(mds_metrics.main([
                "render", "--task", str(self.task_dir), "--json"]), 1)
            self.assertEqual(mds_metrics.main([
                "summary", "--task", str(self.task_dir), "--json"]), 1)

    def test_nested_malformed_metrics_do_not_crash_reporting(self):
        row = {
            "v": 1, "ts": {"bad": 1}, "source": "vscode",
            "task": ["task-x"], "session": {"id": "session"},
            "message": ["accounting:x"], "agent": {"id": "agent"},
            "model": ["model"], "provider": {"id": "provider"},
            "tokens": {"input": [], "output": {}, "cache_read": None,
                       "cache_write": "bad"},
            "reasoning_tokens": {"bad": 1},
        }
        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text(json.dumps(row) + "\n")
        entries = reporting._read_metrics(self.task_dir)
        self.assertEqual(len(entries), 1)
        stats = reporting._render_stats(entries)
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["input"], 0)
        self.assertEqual(mds_metrics.main([
            "summary", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "render", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "doctor", "--workspace", str(self.ws), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "rollup", "--repo", str(self.worktree), "--json"]), 0)

    def test_render(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        mds_metrics.main(["render", "--task", str(self.task_dir)])
        rendered = self.task_dir / "metrics.md"
        self.assertTrue(rendered.is_file())
        text = rendered.read_text()
        self.assertIn("# Metrics — task-x", text)
        self.assertIn("60", text)  # input tokens total
        self.assertIn("test-model", text)

    def test_render_separates_estimated_snapshots(self):
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({
                "v": 1, "source": "opencode", "session": "ses", "message": "m1",
                "task": "task-x", "model": "actual", "provider": "p",
                "agent": "main", "tokens": {"input": 100, "output": 10},
            }) + "\n" + json.dumps({
                "v": 1, "source": "cursor", "session": "composer", "message": "c1",
                "task": "task-x", "model": "unknown", "provider": "unknown",
                "agent": "unknown", "status": "estimated",
                "granularity": "snapshot",
                "tokens": {"input": 5000, "output": 0},
            }) + "\n")
        mds_metrics.main(["render", "--task", str(self.task_dir)])
        text = (self.task_dir / "metrics.md").read_text()
        self.assertIn("Estimated snapshots (not included in totals)", text)
        self.assertIn("5,000", text)
        stats = reporting._render_stats([
            json.loads(line) for line in
            (self.task_dir / "metrics.jsonl").read_text().splitlines()
        ])
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["input"], 100)
        self.assertEqual(stats["estimated"]["calls"], 1)
        self.assertEqual(stats["estimated"]["input"], 5000)

    def test_summary_includes_models_and_estimates(self):
        import io
        from contextlib import redirect_stdout
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({
                "v": 1, "source": "opencode", "session": "ses", "message": "m1",
                "task": "task-x", "model": "actual", "provider": "p",
                "agent": "main", "tokens": {"input": 100, "output": 10},
            }) + "\n" + json.dumps({
                "v": 1, "source": "cursor", "session": "composer", "message": "c1",
                "task": "task-x", "model": "unknown", "provider": "unknown",
                "agent": "unknown", "status": "estimated",
                "granularity": "snapshot",
                "tokens": {"input": 5000, "output": 0},
            }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main(["summary", "--task", str(self.task_dir)])
        self.assertEqual(rc, 0)
        summary = output.getvalue()
        self.assertIn("1 actual calls", summary)
        self.assertIn("actual (p): 100 in / 10 out", summary)
        self.assertIn("1 estimated snapshot(s) excluded", summary)

    def test_summary_without_metrics_is_nonblocking(self):
        import io
        from contextlib import redirect_stdout
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main(["summary", "--task", str(self.task_dir)])
        self.assertEqual(rc, 0)
        self.assertIn("no metrics captured", output.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
