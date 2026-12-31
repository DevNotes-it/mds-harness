#!/usr/bin/env python3
"""Fixture tests for MetricsCliTest."""

import json
import os
import shutil
import unittest

import mds_metrics

from metrics_test_base import MetricsTestBase

class MetricsCliTest(MetricsTestBase):
    def test_doctor_discovers_legacy_flat_metrics(self):
        import io
        from contextlib import redirect_stdout

        workspace = self.tmp / "doctor-ws"
        (workspace / ".mds-harness").mkdir(parents=True)
        task = (workspace / ".worktrees" / "proj" / "task-x" / "sdlc" /
                "proj" / "tasks" / "task-x")
        task.mkdir(parents=True)
        metrics = task / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "source": "opencode", "ts": "2026-12-29T10:00:00Z",
        }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "doctor", "--workspace", str(workspace), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["captured_total"], 1)
        self.assertIn(str(metrics), report["captured"])

    def test_doctor_from_task_worktree_uses_outer_workspace(self):
        import io
        from contextlib import redirect_stdout

        workspace = (self.tmp / "doctor-task-ws").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        repo = task_root / "repo"
        task = (task_root / ".mds-harness" / "sdlc" / "proj" / "tasks" /
                "task-x")
        repo.mkdir(parents=True)
        task.mkdir(parents=True)
        metrics = task / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "source": "opencode", "ts": "2026-12-31T10:00:00Z",
        }) + "\n")
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            output = io.StringIO()
            with redirect_stdout(output):
                rc = mds_metrics.main(["doctor", "--json"])
        finally:
            os.chdir(old_cwd)

        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["workspace"], str(workspace))
        self.assertEqual(report["captured_total"], 1)
        self.assertIn(str(metrics), report["captured"])

    def test_doctor_discovers_one_level_flat_metrics(self):
        import io
        from contextlib import redirect_stdout

        workspace = self.tmp / "doctor-one-level-ws"
        (workspace / ".mds-harness").mkdir(parents=True)
        task = (workspace / ".worktrees" / "task-x" / "sdlc" / "proj" /
                "tasks" / "task-x")
        task.mkdir(parents=True)
        metrics = task / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "source": "opencode", "ts": "2026-12-29T10:00:00Z",
        }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "doctor", "--workspace", str(workspace), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["captured_total"], 1)
        self.assertIn(str(metrics), report["captured"])

    def test_flush_auto_resolution(self):
        import os
        old_cwd = os.getcwd()
        try:
            # build a convention workspace: <ws>/.worktrees/proj/task-y/repo
            ws2 = self.tmp / "ws2"
            repo = ws2 / ".worktrees" / "proj" / "task-y" / "repo"
            task = repo / "sdlc" / "proj" / "tasks" / "task-y"
            (ws2 / ".mds-harness").mkdir(parents=True)
            task.mkdir(parents=True)
            db = self.tmp / "auto.db"
            self.make_opencode_db(db, directory=str(repo))
            os.chdir(repo)
            rc = mds_metrics.main(["flush", "--source", "opencode", "--auto",
                                   "--opencode-db", str(db),
                                   "--state-file", str(self.state_dir / "state.json")])
            self.assertEqual(rc, 0)
            self.assertEqual(len(self.read_task(task)), 1)
            # cwd outside a task worktree: silent no-op
            os.chdir(self.tmp)
            rc = mds_metrics.main(["flush", "--source", "opencode", "--auto",
                                   "--opencode-db", str(db),
                                   "--state-file", str(self.state_dir / "state.json")])
            self.assertEqual(rc, 0)
        finally:
            os.chdir(old_cwd)

    def test_flush_auto_uses_task_root_artifacts_and_workspace_state(self):
        old_cwd = os.getcwd()
        try:
            workspace = self.tmp / "canonical-ws"
            task_root = workspace / ".worktrees" / "proj" / "task-y"
            repo = task_root / "repo"
            task = (task_root / ".mds-harness" / "sdlc" / "proj" /
                    "tasks" / "task-y")
            repo.mkdir(parents=True)
            task.mkdir(parents=True)
            db = self.tmp / "canonical-auto.db"
            self.make_opencode_db(db, directory=str(repo))
            os.chdir(repo)
            rc = mds_metrics.main(["flush", "--source", "opencode", "--auto",
                                   "--opencode-db", str(db)])
            self.assertEqual(rc, 0)
            self.assertEqual(len(self.read_task(task)), 1)
            state = workspace / ".mds-harness" / ".metrics" / "state.json"
            self.assertTrue(state.is_file())
            self.assertFalse(
                (task_root / ".mds-harness" / ".metrics" / "state.json").exists())
        finally:
            os.chdir(old_cwd)

    def test_flush_json_flag_after_subcommand(self):
        import io
        from contextlib import redirect_stdout
        db = self.tmp / "json.db"
        self.make_opencode_db(db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = mds_metrics.main(["flush", "--source", "opencode",
                                   "--task", str(self.task_dir),
                                   "--worktree", str(self.worktree),
                                   "--state-file", str(self.state_dir / "state.json"),
                                   "--opencode-db", str(db), "--json"])
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["appended"], 1)

    def test_rollup(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        # rollup expects a repo with sdlc/ — point it at a fake repo
        repo = self.tmp / "repo"
        task = repo / "sdlc" / "proj" / "tasks" / "task-x"
        task.mkdir(parents=True)
        shutil.copy(self.task_dir / "metrics.jsonl", task / "metrics.jsonl")
        mds_metrics.main(["rollup", "--repo", str(repo)])

    def test_rollup_keys_include_project_to_avoid_task_collisions(self):
        import io
        from contextlib import redirect_stdout

        repo = self.tmp / "rollup-collisions"
        for project in ("proj-a", "proj-b"):
            task = repo / "sdlc" / project / "tasks" / "shared"
            task.mkdir(parents=True)
            (task / "metrics.jsonl").write_text(json.dumps({
                "v": 1, "source": "opencode", "task": "shared",
                "session": project, "message": "message-1", "agent": "main",
                "model": "model", "provider": "provider",
                "tokens": {"input": 10, "output": 2},
            }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "rollup", "--repo", str(repo), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(set(report["by_task"]),
                         {"proj-a/shared", "proj-b/shared"})
        self.assertEqual(report["by_task"]["proj-a/shared"], 1)
        self.assertEqual(report["by_task"]["proj-b/shared"], 1)
        self.assertEqual(report["calls"], 2)
        self.assertEqual(report["input"], 20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
