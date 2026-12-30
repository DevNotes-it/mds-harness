#!/usr/bin/env python3
"""Fixture tests for MetricsCopilotTest."""

import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics
import metrics_core as core

from metrics_test_base import MetricsTestBase

class MetricsCopilotTest(MetricsTestBase):
    def test_copilot_flush_fields_and_idempotency(self):
        db = self.tmp / "copilot.db"
        self.make_copilot_db(db, [{
            "session_id": "ses_copilot", "event_id": "event-1",
            "agent_id": "agent-1", "model": "copilot-model",
            "input_tokens": 100, "output_tokens": 20,
            "cache_read_tokens": 30, "cache_write_tokens": 40,
            "reasoning_tokens": 5, "duration_ms": 1234,
            "time_to_first_token_ms": 56.7, "finish_reason": "stop",
            "created_at": "2026-12-29T10:00:00Z",
        }])
        self.flush("copilot-cli", copilot_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["source"], "copilot-cli")
        self.assertEqual(entry["session"], "ses_copilot")
        self.assertEqual(entry["message"], "event-1")
        self.assertEqual(entry["agent"], "agent-1")
        self.assertEqual(entry["model"], "copilot-model")
        self.assertEqual(entry["provider"], "unknown")
        self.assertEqual(entry["tokens"], {
            "input": 100, "output": 20, "cache_read": 30, "cache_write": 40,
        })
        self.assertEqual(entry["reasoning_tokens"], 5)
        self.assertEqual(entry["duration_ms"], 1234)
        self.assertEqual(entry["ttft_ms"], 56.7)
        self.assertEqual(entry["status"], "stop")
        self.assertEqual(entry["ts"], "2026-12-29T10:00:00Z")
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual(len(self.entries()), 1)

    def test_copilot_naive_timestamp_is_utc(self):
        db = self.tmp / "copilot.db"
        self.make_copilot_db(db, [{"created_at": "2026-12-29T10:00:00"}])
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual(self.entries()[0]["ts"], "2026-12-29T10:00:00Z")

        epoch_db = self.tmp / "copilot-epoch.db"
        self.make_copilot_db(epoch_db, [{
            "session_id": "ses_epoch", "event_id": "event-epoch",
            "created_at": "1798018469000",
        }])
        self.flush("copilot-cli", copilot_db=epoch_db)
        self.assertEqual(self.entries()[-1]["ts"],
                         core.epoch_to_iso(1798018469000))

    def test_copilot_unattributed_row_does_not_advance_watermark(self):
        db = self.tmp / "copilot.db"
        self.make_copilot_db(db, [
            {"session_id": "ses_missing", "cwd": None,
             "event_id": "event-missing"},
            {"session_id": "ses_current", "cwd": str(self.worktree),
             "event_id": "event-current"},
        ])
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual([entry["message"] for entry in self.entries()],
                         ["event-current"])
        state = json.loads(self.state_dir.joinpath("state.json").read_text())
        worktree_state = state["copilot-cli"][str(db)]["worktrees"][str(self.worktree)]
        self.assertEqual(worktree_state["wm"], 0)

        con = sqlite3.connect(db)
        con.execute("UPDATE sessions SET cwd = ? WHERE id = 'ses_missing'",
                    (str(self.worktree),))
        con.commit()
        con.close()
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual({entry["message"] for entry in self.entries()},
                         {"event-missing", "event-current"})
        self.assertEqual(len(self.entries()), 2)
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual(len(self.entries()), 2)

    def test_copilot_watermark_recovers_when_row_belongs_elsewhere(self):
        db = self.tmp / "copilot-other.db"
        other_worktree, other_task = self.make_other_task()
        self.make_copilot_db(db, [
            {"session_id": "ses_missing", "cwd": None,
             "event_id": "event-missing"},
            {"session_id": "ses_current", "cwd": str(self.worktree),
             "event_id": "event-current"},
        ])
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual(len(self.entries()), 1)
        con = sqlite3.connect(db)
        con.execute("UPDATE sessions SET cwd = ? WHERE id = 'ses_missing'",
                    (str(other_worktree),))
        con.commit()
        con.close()
        self.flush("copilot-cli", copilot_db=db)
        self.assertEqual(len(self.entries()), 1)
        state = json.loads(self.state_dir.joinpath("state.json").read_text())
        worktree_state = state["copilot-cli"][str(db)]["worktrees"][str(self.worktree)]
        self.assertEqual(worktree_state["wm"], 2)

        def flush_other():
            return mds_metrics.main([
                "flush", "--source", "copilot-cli", "--task", str(other_task),
                "--worktree", str(other_worktree),
                "--state-file", str(self.state_dir / "state.json"),
                "--copilot-db", str(db),
            ])

        self.assertEqual(flush_other(), 0)
        self.assertEqual([entry["message"] for entry in self.read_task(other_task)],
                         ["event-missing"])
        self.assertEqual([entry["message"] for entry in self.entries()],
                         ["event-current"])
        self.assertEqual(flush_other(), 0)
        self.assertEqual(len(self.read_task(other_task)), 1)

    def test_copilot_watermarks_are_isolated_per_worktree(self):
        db = self.tmp / "copilot.db"
        other_worktree = (
            self.ws / ".worktrees" / "proj" / "task-y" / "repo")
        other_task = (
            other_worktree / "sdlc" / "proj" / "tasks" / "task-y")
        other_task.mkdir(parents=True)
        self.make_copilot_db(db, [
            {"session_id": "ses_y", "event_id": "event-y",
             "cwd": str(other_worktree)},
            {"session_id": "ses_x", "event_id": "event-x",
             "cwd": str(self.worktree)},
        ])
        state_file = self.state_dir / "state.json"
        self.flush("copilot-cli", copilot_db=db)

        def flush_other():
            return mds_metrics.main([
                "flush", "--source", "copilot-cli", "--task", str(other_task),
                "--worktree", str(other_worktree),
                "--state-file", str(state_file), "--copilot-db", str(db),
            ])

        self.assertEqual(flush_other(), 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        self.flush("copilot-cli", copilot_db=db)
        flush_other()
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        state = json.loads(state_file.read_text())
        self.assertEqual(
            len(state["copilot-cli"][str(db)]["worktrees"]), 2)

    def test_non_finite_copilot_tokens_are_rejected(self):
        db = self.tmp / "copilot-nonfinite.db"
        self.make_copilot_db(db, [{"event_id": "event-inf"}])
        con = sqlite3.connect(db)
        con.execute("""
            UPDATE assistant_usage_events
            SET input_tokens = CAST('9e999' AS REAL)
            WHERE event_id = 'event-inf'
        """)
        con.commit()
        con.close()

        self.assertEqual(self.flush("copilot-cli", copilot_db=db), 1)
        self.assertFalse((self.task_dir / "metrics.jsonl").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
