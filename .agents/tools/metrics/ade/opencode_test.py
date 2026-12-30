#!/usr/bin/env python3
"""Fixture tests for MetricsOpenCodeTest."""

import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics
import metrics_core as core

from metrics_test_base import MetricsTestBase

class MetricsOpenCodeTest(MetricsTestBase):
    def test_opencode_flush_and_idempotency(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["source"], "opencode")
        self.assertEqual(entry["task"], "task-x")
        self.assertEqual(entry["session"], "ses_1")
        self.assertEqual(entry["message"], "msg_1")
        self.assertEqual(entry["agent"], "build")
        self.assertEqual(entry["model"], "test-model")
        self.assertEqual(entry["tokens"],
                         {"input": 60, "output": 10, "cache_read": 7,
                          "cache_write": 3})
        self.assertEqual(entry["reasoning_tokens"], 5)
        # second flush: nothing new
        self.flush("opencode", opencode_db=db)
        self.assertEqual(len(self.entries()), 1)

    def test_opencode_ignores_other_directories(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db, directory="/some/other/place")
        self.flush("opencode", opencode_db=db)
        self.assertEqual(self.entries(), [])

    def test_opencode_in_place_token_update_is_reconciled(self):
        db = self.tmp / "opencode-update.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        self.assertEqual(self.entries()[0]["tokens"]["input"], 60)

        con = sqlite3.connect(db)
        data = json.loads(con.execute(
            "SELECT data FROM message WHERE id = 'msg_1'").fetchone()[0])
        data["tokens"]["input"] = 100
        data["tokens"]["output"] = 20
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (json.dumps(data),))
        con.commit()
        con.close()

        self.flush("opencode", opencode_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"],
                         {"input": 100, "output": 20, "cache_read": 7,
                          "cache_write": 3})

    def test_opencode_invalid_utf8_blobs_are_skipped(self):
        db = self.tmp / "opencode-invalid-utf8.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INTEGER, data BLOB)")
        con.execute("INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
                    ("bad-v2", "ses_1", "assistant", 1,
                     sqlite3.Binary(b"\xff")))
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (sqlite3.Binary(b"\xff"),))
        con.commit()
        con.close()
        self.assertEqual(self.flush("opencode", opencode_db=db), 0)
        self.assertEqual(self.entries(), [])

    def test_opencode_legacy_empty_id_dedup(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)

        def remove_native_id():
            con = sqlite3.connect(db)
            con.execute("UPDATE message SET id = NULL")
            con.commit()
            con.close()

        self.assert_legacy_empty_id_dedup(
            "opencode", remove_native_id, opencode_db=db)

    def test_opencode_non_finite_non_token_field_is_skipped(self):
        db = self.tmp / "opencode-infinite-agent.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        raw = con.execute(
            "SELECT data FROM message WHERE id = 'msg_1'").fetchone()[0]
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (raw.replace('"agent": "build"', '"agent": 1e999'),))
        con.commit()
        con.close()

        self.flush("opencode", opencode_db=db)
        self.assertEqual(self.entries(), [])

    def test_opencode_null_tokens_do_not_leak_into_metrics(self):
        db = self.tmp / "opencode-null-tokens.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        data = json.loads(con.execute(
            "SELECT data FROM message WHERE id = 'msg_1'").fetchone()[0])
        data["tokens"]["input"] = None
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (json.dumps(data),))
        con.commit()
        con.close()

        self.flush("opencode", opencode_db=db)
        entry = self.entries()[0]
        self.assertEqual(entry["tokens"]["input"], 0)
        self.assertIsInstance(entry["tokens"]["input"], int)

    def test_opencode_skips_non_assistant_and_tokenless(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        con.execute("INSERT INTO message VALUES (?, ?, ?, 2)",
                    ("msg_2", "ses_1",
                     json.dumps({"role": "user", "text": "hi"})))
        con.commit()
        con.close()
        self.flush("opencode", opencode_db=db)
        self.assertEqual(len(self.entries()), 1)

    def test_opencode_v1_timestamp_shapes_are_preserved(self):
        cases = (
            (1797000000000,
             core.epoch_to_iso(1797000000000)),
            ("1797000000000",
             core.epoch_to_iso(1797000000000)),
            ("2026-12-17T10:00:00Z",
             "2026-12-17T10:00:00Z"),
            ({"completed": "1797000000000"},
             core.epoch_to_iso(1797000000000)),
        )
        for index, (time_value, expected) in enumerate(cases):
            with self.subTest(time=time_value):
                db = self.tmp / f"opencode-time-{index}.db"
                con = sqlite3.connect(db)
                con.executescript("""
                    CREATE TABLE session (id TEXT PRIMARY KEY,
                                          directory TEXT, path TEXT);
                    CREATE TABLE message (id TEXT PRIMARY KEY,
                                          session_id TEXT, data TEXT,
                                          time_created INTEGER);
                """)
                data = {
                    "role": "assistant",
                    "tokens": {"input": 10, "output": 2},
                    "modelID": "model", "providerID": "provider",
                    "time": time_value,
                }
                con.execute("INSERT INTO session VALUES (?, ?, NULL)",
                            ("ses_1", str(self.worktree)))
                con.execute("INSERT INTO message VALUES (?, ?, ?, 1)",
                            ("msg_1", "ses_1", json.dumps(data)))
                con.commit()
                con.close()
                state = self.state_dir / f"state-{index}.json"
                self.assertEqual(mds_metrics.main([
                    "flush", "--source", "opencode", "--task",
                    str(self.task_dir), "--worktree", str(self.worktree),
                    "--state-file", str(state), "--opencode-db", str(db),
                ]), 0)
                entries = [json.loads(line) for line in
                           (self.task_dir / "metrics.jsonl").read_text()
                           .splitlines() if line.strip()]
                self.assertEqual(entries[-1]["ts"], expected)
                (self.task_dir / "metrics.jsonl").unlink()

    def test_opencode_v2_filters_by_session_message_type(self):
        db = self.tmp / "opencode-v2-types.db"
        con = sqlite3.connect(db)
        con.executescript("""
            CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT,
                                          type TEXT, seq INTEGER, data TEXT);
        """)
        con.execute("INSERT INTO session_v2 VALUES (?, ?, NULL)",
                    ("ses_v2", str(self.worktree)))
        payload = {
            "tokens": {"input": 10, "output": 2},
            "model": {"id": "v2-model", "providerID": "v2-provider"},
        }
        rows = (
            # The table type is authoritative even with a stale JSON role.
            ("msg_assistant", "assistant", "user"),
            ("msg_user", "user", "assistant"),
            ("msg_system", "system", None),
            ("msg_compaction", "compaction", None),
        )
        for message_id, message_type, role in rows:
            data = dict(payload)
            if role is not None:
                data["role"] = role
            con.execute("INSERT INTO session_message VALUES (?, ?, ?, 1, ?)",
                        (message_id, "ses_v2", message_type, json.dumps(data)))
        con.commit()
        con.close()
        self.flush("opencode", opencode_db=db)
        entries = self.entries()
        self.assertEqual([entry["message"] for entry in entries],
                         ["msg_assistant"])

    def test_opencode_v2_session_message(self):
        # V2-only database: session_message + session_v2, no V1 tables
        db = self.tmp / "opencode-v2.db"
        con = sqlite3.connect(db)
        con.executescript("""
            CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT,
                                          type TEXT, seq INTEGER, data TEXT);
        """)
        con.execute("INSERT INTO session_v2 VALUES (?, ?, NULL)",
                    ("ses_v2", str(self.worktree)))
        data = {
            "agent": "build", "content": [], "cost": 0, "finish": "tool-calls",
            "model": {"id": "v2-model", "providerID": "v2-provider",
                      "variant": "high"},
            "time": {"created": 1797466738508, "firstToken": 1797466739484,
                     "streamed": 1797466747711, "completed": 1797466747752},
            "tokens": {"input": 236980, "output": 341, "reasoning": 555,
                       "cache": {"read": 1000, "write": 200}},
        }
        con.execute("INSERT INTO session_message VALUES (?, ?, 'assistant', 1, ?)",
                    ("msg_v2_1", "ses_v2", json.dumps(data)))
        con.commit()
        con.close()
        self.flush("opencode", opencode_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["model"], "v2-model")
        self.assertEqual(entry["provider"], "v2-provider")
        self.assertEqual(entry["tokens"]["cache_read"], 1000)
        self.assertEqual(entry["reasoning_tokens"], 555)
        self.assertEqual(entry["ttft_ms"], 976)
        self.assertEqual(entry["duration_ms"], 9244)
        self.flush("opencode", opencode_db=db)
        self.assertEqual(len(self.entries()), 1)

    def test_opencode_watermarks_are_isolated_per_worktree(self):
        db = self.tmp / "opencode.db"
        con = sqlite3.connect(db)
        con.executescript("""
            CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, data TEXT,
                                  time_created INTEGER);
        """)
        other_worktree = (
            self.ws / ".worktrees" / "proj" / "task-y" / "repo")
        other_task = (
            other_worktree / "sdlc" / "proj" / "tasks" / "task-y")
        other_task.mkdir(parents=True)
        # Insert the other task first. A database-global watermark would skip
        # its row when the current task is flushed first.
        rows = (
            ("ses_y", "msg_y", str(other_worktree)),
            ("ses_x", "msg_x", str(self.worktree)),
        )
        for session, message, directory in rows:
            con.execute("INSERT INTO session VALUES (?, ?, NULL)",
                        (session, directory))
            data = {
                "role": "assistant",
                "tokens": {"input": 10, "output": 2},
                "modelID": "test-model", "providerID": "test-provider",
            }
            con.execute("INSERT INTO message VALUES (?, ?, ?, 1)",
                        (message, session, json.dumps(data)))
        con.commit()
        con.close()

        state_file = self.state_dir / "state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        # A legacy database-global watermark must not suppress either task.
        state_file.write_text(json.dumps({
            "opencode": {str(db): {"wm_v1": 2, "wm_v2": 0}},
        }))
        self.flush("opencode", opencode_db=db)
        rc = mds_metrics.main([
            "flush", "--source", "opencode", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--opencode-db", str(db),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)

        # Both task-scoped watermarks must remain idempotent on a second pass.
        self.flush("opencode", opencode_db=db)
        mds_metrics.main([
            "flush", "--source", "opencode", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--opencode-db", str(db),
        ])
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        state = json.loads(state_file.read_text())
        self.assertEqual(
            len(state["opencode"][str(db)]["worktrees"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
