#!/usr/bin/env python3
"""Fixture tests for MetricsClaudeTest."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics

from metrics_test_base import MetricsTestBase

class MetricsClaudeTest(MetricsTestBase):
    def test_claude_duplicate_message_id_uses_last_occurrence(self):
        projects = self.tmp / "claude-last-wins"
        slug = str(self.worktree).replace("/", "-")
        project = projects / slug
        project.mkdir(parents=True)
        transcript = project / "session.jsonl"
        first = {
            "type": "assistant", "uuid": "u1",
            "timestamp": "2026-12-17T09:00:05Z",
            "message": {
                "id": "msg_duplicate", "model": "claude-test",
                "usage": {"input_tokens": 1, "output_tokens": 2},
            },
        }
        replacement = {
            "type": "assistant", "uuid": "u2",
            "timestamp": "2026-12-17T09:00:06Z",
            "message": {
                "id": "msg_duplicate", "model": "claude-test",
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        }
        transcript.write_text(
            json.dumps(first) + "\n" + json.dumps(replacement) + "\n")

        self.flush("claude-code", claude_projects=projects)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"]["input"], 10)
        self.assertEqual(entries[0]["tokens"]["output"], 20)

        with transcript.open("a") as handle:
            handle.write(json.dumps({
                "type": "assistant", "uuid": "u3",
                "timestamp": "2026-12-17T09:00:07Z",
                "message": {
                    "id": "msg_duplicate", "model": "claude-test",
                    "usage": {"input_tokens": 100, "output_tokens": 200},
                },
            }) + "\n")
        self.flush("claude-code", claude_projects=projects)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"]["input"], 100)
        self.assertEqual(entries[0]["tokens"]["output"], 200)

    def test_claude_flush(self):
        projects = self.tmp / "claude-projects"
        self.make_claude_transcript(projects)
        self.flush("claude-code", claude_projects=projects)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["source"], "claude-code")
        self.assertEqual(entry["session"], "sess-claude")
        self.assertEqual(entry["message"], "msg_claude_1")
        self.assertEqual(entry["tokens"],
                         {"input": 3, "output": 7, "cache_read": 100,
                          "cache_write": 50})
        self.assertEqual(entry["reasoning_tokens"], 12)
        self.flush("claude-code", claude_projects=projects)
        self.assertEqual(len(self.entries()), 1)

    def test_claude_legacy_empty_id_dedup(self):
        projects = self.tmp / "claude-projects"
        self.make_claude_transcript(projects)
        slug = str(self.worktree).replace("/", "-")
        path = projects / slug / "sess-claude.jsonl"

        def remove_native_id():
            records = [json.loads(line) for line in path.read_text().splitlines()]
            records[1]["message"]["id"] = None
            records[1]["uuid"] = None
            path.write_text("\n".join(json.dumps(record) for record in records) + "\n")

        self.assert_legacy_empty_id_dedup(
            "claude-code", remove_native_id, claude_projects=projects)

    def test_claude_offsets_are_isolated_per_worktree(self):
        projects = self.tmp / "claude-projects"
        other_worktree, other_task = self.make_other_task()
        self.make_claude_transcript(projects, session_id="sess-x")
        self.make_claude_transcript(projects, session_id="sess-y",
                                    worktree=other_worktree)
        current_file = projects / str(self.worktree).replace("/", "-") / "sess-x.jsonl"
        other_file = projects / str(other_worktree).replace("/", "-") / "sess-y.jsonl"
        state_file = self.state_dir / "state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"claude-code": {"files": {
            str(current_file): {"offset": current_file.stat().st_size},
            str(other_file): {"offset": other_file.stat().st_size},
        }}}))
        self.flush("claude-code", claude_projects=projects)
        rc = mds_metrics.main([
            "flush", "--source", "claude-code", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--claude-projects", str(projects),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        self.flush("claude-code", claude_projects=projects)
        mds_metrics.main([
            "flush", "--source", "claude-code", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--claude-projects", str(projects),
        ])
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
