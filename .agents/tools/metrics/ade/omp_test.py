#!/usr/bin/env python3
"""Fixture tests for MetricsOmpTest."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics
from ade import omp as omp_reader

from metrics_test_base import MetricsTestBase

class MetricsOmpTest(MetricsTestBase):
    def test_omp_flush_partial_line_and_idempotency(self):
        sessions = self.tmp / "omp-sessions"
        project = sessions / "proj"
        session_file = project / "2026-12-17_abc123.jsonl"
        self.make_omp_session(session_file, complete=False)
        self.flush("omp", omp_sessions=sessions)
        # complete lines captured; the partial trailing line is skipped
        self.assertEqual(len(self.entries()), 1)
        # complete the line
        with session_file.open("a") as fh:
            fh.write('age","id":"e2","timestamp":"2026-12-17T10:01:00.000Z",'
                     '"message":{"role":"assistant","model":"omp-model",'
                     '"provider":"p","usage":{"input":1,"output":2}}}')
            fh.write("\n")
        self.flush("omp", omp_sessions=sessions)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["session"], "abc123")
        self.assertEqual(entries[0]["tokens"]["cache_read"], 40)
        # third flush: nothing new
        self.flush("omp", omp_sessions=sessions)
        self.assertEqual(len(self.entries()), 2)

    def test_omp_ignores_other_cwd(self):
        sessions = self.tmp / "omp-sessions"
        session_file = sessions / "proj" / "2026-12-17_xyz.jsonl"
        self.make_omp_session(session_file, session_id="xyz",
                              cwd="/elsewhere/entirely")
        self.flush("omp", omp_sessions=sessions)
        self.assertEqual(self.entries(), [])

    def test_omp_legacy_empty_id_dedup(self):
        sessions = self.tmp / "omp-sessions"
        path = sessions / "proj" / "2026-12-17_abc123.jsonl"
        self.make_omp_session(path)

        def remove_native_id():
            records = [json.loads(line) for line in path.read_text().splitlines()]
            records[2]["id"] = None
            path.write_text("\n".join(json.dumps(record) for record in records) + "\n")

        self.assert_legacy_empty_id_dedup("omp", remove_native_id,
                                          omp_sessions=sessions)

    def test_omp_offsets_are_isolated_per_worktree(self):
        sessions = self.tmp / "omp-sessions"
        current_file = sessions / "proj" / "2026-12-17_task-x.jsonl"
        other_file = sessions / "proj" / "2026-12-17_task-y.jsonl"
        other_worktree, other_task = self.make_other_task()
        self.make_omp_session(current_file, session_id="task-x",
                              cwd=str(self.worktree))
        self.make_omp_session(other_file, session_id="task-y",
                              cwd=str(other_worktree))
        state_file = self.state_dir / "state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        # Legacy file-global offsets must not consume either task's file.
        state_file.write_text(json.dumps({"omp": {"files": {
            str(current_file): {"offset": current_file.stat().st_size},
            str(other_file): {"offset": other_file.stat().st_size},
        }}}))
        self.flush("omp", omp_sessions=sessions)
        rc = mds_metrics.main([
            "flush", "--source", "omp", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--omp-sessions", str(sessions),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        self.flush("omp", omp_sessions=sessions)
        mds_metrics.main([
            "flush", "--source", "omp", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--omp-sessions", str(sessions),
        ])
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)

    def test_omp_reader_skips_nested_wrong_shapes(self):
        sessions = self.tmp / "omp-nested-shapes"
        path = sessions / "proj" / "2026-12-17_abc123.jsonl"
        self.make_omp_session(path)
        malformed = [
            {"type": "message", "message": []},
            {"type": "message", "message": {
                "role": "assistant", "usage": [],
            }},
            {"type": "message", "message": {
                "role": "assistant", "usage": {"input": []},
            }},
        ]
        with path.open("a") as fh:
            for record in malformed:
                fh.write(json.dumps(record) + "\n")
        entries = list(omp_reader.read_omp(sessions, self.worktree, {}))
        self.assertEqual(len(entries), 1)

    def test_omp_same_inode_rewrite_is_reconciled(self):
        sessions = self.tmp / "omp-rewrite"
        path = sessions / "proj" / "rewrite.jsonl"
        self.make_omp_session(path, session_id="rewrite")
        self.assertEqual(self.flush("omp", omp_sessions=sessions), 0)
        self.assertEqual(self.entries()[0]["tokens"]["input"], 100)
        inode_before = path.stat().st_ino

        original_lines = path.read_bytes().splitlines(keepends=True)
        revised = json.dumps({
            "type": "message", "id": "e1", "timestamp":
            "2026-12-17T10:00:06.000Z",
            "message": {
                "role": "assistant", "model": "omp-model",
                "provider": "omp-provider",
                "usage": {"input": 200, "output": 30},
            },
        }).encode() + b"\n"
        appended = json.dumps({
            "type": "message", "id": "e2-after-rewrite", "timestamp":
            "2026-12-17T10:00:07.000Z",
            "message": {
                "role": "assistant", "model": "omp-model",
                "provider": "omp-provider",
                "usage": {"input": 300, "output": 40},
            },
        }).encode() + b"\n"
        path.write_bytes(b"".join(original_lines[:2]) + revised + appended)
        self.assertEqual(path.stat().st_ino, inode_before)

        self.assertEqual(self.flush("omp", omp_sessions=sessions), 0)
        entries = self.entries()
        self.assertEqual([entry["message"] for entry in entries],
                         ["e1", "e2-after-rewrite"])
        self.assertEqual(entries[0]["tokens"]["input"], 200)
        self.assertEqual(entries[1]["tokens"]["input"], 300)


if __name__ == "__main__":
    unittest.main(verbosity=2)
