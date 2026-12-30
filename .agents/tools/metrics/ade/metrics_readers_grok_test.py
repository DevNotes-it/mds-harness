#!/usr/bin/env python3
"""Fixture tests for MetricsGrokTest."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metrics_core as core

from metrics_test_base import MetricsTestBase

class MetricsGrokTest(MetricsTestBase):
    def test_grok_flush_partial_lines_and_idempotency(self):
        sessions = self.tmp / "grok-sessions"
        path = self.make_grok_session(sessions, str(self.worktree))
        first = json.dumps(self.grok_record("prompt-1")) + "\n"
        second = json.dumps(self.grok_record("prompt-2"))
        split = len(second) // 2
        path.write_text(first + second[:split])
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(len(self.entries()), 1)
        with path.open("a") as fh:
            fh.write(second[split:] + "\n")
        self.flush("grok", grok_sessions=sessions)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        entry = entries[0]
        self.assertEqual(entry["source"], "grok")
        self.assertEqual(entry["session"], "grok-session")
        self.assertEqual(entry["message"], "prompt-1:grok-model")
        self.assertEqual(entry["model"], "grok-model")
        self.assertEqual(entry["tokens"], {
            "input": 100, "output": 20, "cache_read": 30, "cache_write": 4,
        })
        self.assertEqual(entry["reasoning_tokens"], 5)
        self.assertEqual(entry["duration_ms"], 1234)
        self.assertEqual(entry["status"], "stop")
        self.assertEqual(entry["granularity"], "turn")
        self.assertEqual(entry["model_calls"], 1)
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(len(self.entries()), 2)

    def test_grok_headless_parent_cwd_is_not_guessed(self):
        sessions = self.tmp / "grok-sessions"
        path = self.make_grok_session(
            sessions, str(self.ws), session_id="grok-parent",
            records=[self.grok_record("prompt-parent")])
        (path.parent / "summary.json").write_text(json.dumps({
            "info": {"cwd": str(self.ws)},
            "session_kind": "headless",
        }))
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(self.entries(), [])

    def test_grok_headless_turn_completed_is_captured(self):
        sessions = self.tmp / "grok-sessions"
        path = self.make_grok_session(
            sessions, str(self.worktree), session_id="grok-headless",
            records=[self.grok_record("prompt-headless")])
        (path.parent / "summary.json").write_text(json.dumps({
            "info": {"cwd": str(self.worktree)},
            "session_kind": "headless",
        }))
        self.flush("grok", grok_sessions=sessions)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["session"], "grok-headless")
        self.assertEqual(entry["message"], "prompt-headless:grok-model")
        self.assertEqual(entry["tokens"]["input"], 100)
        self.assertEqual(entry["tokens"]["output"], 20)
        self.assertEqual(entry["granularity"], "turn")
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(len(self.entries()), 1)

    def test_grok_ignores_other_cwd(self):
        sessions = self.tmp / "grok-sessions"
        self.make_grok_session(sessions, "/elsewhere")
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(self.entries(), [])

    def test_grok_numeric_timestamp_string_is_normalized(self):
        sessions = self.tmp / "grok-sessions"
        record = self.grok_record()
        record["timestamp"] = "1798018469"
        record.pop("timestamp_us")
        self.make_grok_session(sessions, str(self.worktree), records=[record])
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(self.entries()[0]["ts"],
                         core.epoch_to_iso(1798018469))

    def test_grok_per_model_turn_entries(self):
        sessions = self.tmp / "grok-sessions"
        record = self.grok_record()
        model_usage = record["params"]["update"]["usage"]["modelUsage"]
        other = dict(model_usage["grok-model"])
        other["inputTokens"] = 50
        other["outputTokens"] = 5
        model_usage["other-model"] = other
        self.make_grok_session(
            sessions, str(self.worktree), records=[record])
        self.flush("grok", grok_sessions=sessions)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual({entry["model"] for entry in entries},
                         {"grok-model", "other-model"})
        self.assertEqual(entries[0]["tokens"]["input"], 100)
        self.assertEqual(entries[1]["tokens"]["input"], 50)

    def test_grok_same_inode_rewrite_uses_last_usage(self):
        sessions = self.tmp / "grok-rewrite"
        path = self.make_grok_session(
            sessions, str(self.worktree),
            records=[self.grok_record("prompt-rewrite")])
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(self.entries()[0]["tokens"]["input"], 100)

        revised = self.grok_record("prompt-rewrite")
        values = revised["params"]["update"]["usage"]
        values["inputTokens"] = 200
        values["outputTokens"] = 30
        values["modelUsage"]["grok-model"]["inputTokens"] = 200
        values["modelUsage"]["grok-model"]["outputTokens"] = 30
        inode_before = path.stat().st_ino
        path.write_text(json.dumps(revised) + "\n")
        self.assertEqual(path.stat().st_ino, inode_before)

        self.flush("grok", grok_sessions=sessions)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"]["input"], 200)
        self.assertEqual(entries[0]["tokens"]["output"], 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
