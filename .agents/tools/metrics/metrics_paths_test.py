#!/usr/bin/env python3
"""Fixture tests for MetricsPathsTest."""

import os
import unittest

import metrics_paths as paths

from metrics_test_base import MetricsTestBase

class MetricsPathsTest(MetricsTestBase):
    def test_workspace_from_path_uses_outer_workspace(self):
        workspace = (self.tmp / "workspace-from-path").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        repo = task_root / "repo"
        harness = task_root / ".mds-harness"
        repo.mkdir(parents=True)
        harness.mkdir()

        self.assertEqual(paths.workspace_from_path(repo), workspace)
        self.assertEqual(paths.workspace_from_path(harness), workspace)

    def test_resolve_task_context_prefers_canonical_artifacts(self):
        workspace = (self.tmp / "canonical-context").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        repo = task_root / "repo"
        harness = task_root / ".mds-harness"
        canonical = (harness / "sdlc" / "proj" / "tasks" / "task-x")
        shared = (workspace / ".mds-harness" / "sdlc" / "proj" / "tasks" /
                  "task-x")
        repo.mkdir(parents=True)
        canonical.mkdir(parents=True)
        shared.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], canonical)
        self.assertEqual(context["worktree"], repo)
        self.assertEqual(context["workspace"], workspace)
        self.assertEqual(context["task_root"], task_root)

    def test_resolve_task_context_from_harness_worktree(self):
        workspace = (self.tmp / "harness-context").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        harness = task_root / ".mds-harness"
        canonical = (harness / "sdlc" / "proj" / "tasks" / "task-x")
        canonical.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(harness)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], canonical)
        self.assertEqual(context["worktree"], harness)
        self.assertEqual(context["workspace"], workspace)

    def test_resolve_task_context_falls_back_to_shared(self):
        workspace = (self.tmp / "shared-context").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        repo = task_root / "repo"
        shared = (workspace / ".mds-harness" / "sdlc" / "proj" / "tasks" /
                  "task-x")
        repo.mkdir(parents=True)
        shared.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], shared)

    def test_resolve_task_context_falls_back_to_repo_local(self):
        workspace = (self.tmp / "repo-local-context").resolve()
        task_root = workspace / ".worktrees" / "proj" / "task-x"
        repo = task_root / "repo"
        repo_local = repo / "sdlc" / "proj" / "tasks" / "task-x"
        repo_local.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], repo_local)

    def test_resolve_task_context_with_epic_prefixed_slug(self):
        workspace = (self.tmp / "epic-prefixed-context").resolve()
        task_id = "hermes-multi-project-d0-architecture-decision"
        task_root = workspace / ".worktrees" / "proj" / task_id
        repo = task_root / "repo"
        harness = task_root / ".mds-harness"
        canonical = harness / "sdlc" / "proj" / "tasks" / task_id
        repo.mkdir(parents=True)
        canonical.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], canonical)
        self.assertEqual(context["worktree"], repo)
        self.assertEqual(context["task_root"], task_root)

    def test_epic_prefixed_slug_falls_back_to_shared(self):
        workspace = (self.tmp / "epic-shared-context").resolve()
        task_id = "hermes-multi-project-k1-knowledge-base"
        task_root = workspace / ".worktrees" / "proj" / task_id
        repo = task_root / "repo"
        shared = (workspace / ".mds-harness" / "sdlc" / "proj" / "tasks" /
                  task_id)
        repo.mkdir(parents=True)
        shared.mkdir(parents=True)
        old_cwd = os.getcwd()
        try:
            os.chdir(repo)
            context = paths.resolve_task_context_from_cwd()
        finally:
            os.chdir(old_cwd)

        self.assertEqual(context["task_dir"], shared)

    def test_epic_prefixed_and_legacy_ids_do_not_collide(self):
        workspace = (self.tmp / "epic-legacy-ids").resolve()
        task_ids = ("hermes-multi-project-h1-homelab-foundation",
                    "hermes-h1-homelab-foundation")
        expected = {}
        for task_id in task_ids:
            harness = (workspace / ".worktrees" / "proj" / task_id /
                       ".mds-harness")
            canonical = harness / "sdlc" / "proj" / "tasks" / task_id
            canonical.mkdir(parents=True)
            expected[task_id] = canonical

        for task_id in task_ids:
            harness = (workspace / ".worktrees" / "proj" / task_id /
                       ".mds-harness")
            old_cwd = os.getcwd()
            try:
                os.chdir(harness)
                context = paths.resolve_task_context_from_cwd()
            finally:
                os.chdir(old_cwd)
            self.assertEqual(context["task_dir"], expected[task_id])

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
