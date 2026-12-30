#!/usr/bin/env python3
"""Fixture tests for MetricsStateTest."""

import json
import sqlite3
import unittest

import mds_metrics
import metrics_paths as paths
import metrics_state as state_mod
import metrics_reporting as reporting
import metrics_readers_opencode as opencode_reader
import metrics_readers_omp as omp_reader
import metrics_readers_copilot as copilot_reader
import metrics_readers_cursor as cursor_reader
import metrics_readers_vscode as vscode_reader

from metrics_test_base import MetricsTestBase

class MetricsStateTest(MetricsTestBase):
    def test_dedup_by_message_id(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({"v": 1, "source": "opencode", "session": "ses_1",
                        "message": "msg_1"}) + "\n")
        self.flush("opencode", opencode_db=db)
        self.assertEqual(len(self.entries()), 1)  # pre-existing entry kept

    def test_file_readers_have_worktree_scoped_offsets(self):
        sessions = self.tmp / "grok-sessions"
        other_worktree = (
            self.ws / ".worktrees" / "proj" / "task-y" / "repo")
        other_task = (
            other_worktree / "sdlc" / "proj" / "tasks" / "task-y")
        other_task.mkdir(parents=True)
        self.make_grok_session(
            sessions, str(self.worktree),
            records=[self.grok_record("prompt-x")])
        self.make_grok_session(
            sessions, str(other_worktree), session_id="grok-other",
            records=[self.grok_record("prompt-y")])
        state_file = self.state_dir / "state.json"
        self.flush("grok", grok_sessions=sessions)
        rc = mds_metrics.main([
            "flush", "--source", "grok", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--grok-sessions", str(sessions),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)
        self.flush("grok", grok_sessions=sessions)
        mds_metrics.main([
            "flush", "--source", "grok", "--task", str(other_task),
            "--worktree", str(other_worktree), "--state-file", str(state_file),
            "--grok-sessions", str(sessions),
        ])
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(len(self.read_task(other_task)), 1)

    def test_flush_resets_malformed_sqlite_watermarks(self):
        opencode_db = self.tmp / "opencode-state-watermark.db"
        self.make_opencode_db(opencode_db)
        state_file = self.state_dir / "opencode-watermark.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({
            "opencode": {str(opencode_db): {"worktrees": {
                str(self.worktree): {"wm_v1": [], "wm_v2": {}},
            }}},
        }))
        self.assertEqual(mds_metrics.main([
            "flush", "--source", "opencode", "--task", str(self.task_dir),
            "--worktree", str(self.worktree), "--state-file", str(state_file),
            "--opencode-db", str(opencode_db),
        ]), 0)
        self.assertEqual(len(self.entries()), 1)

        copilot_db = self.tmp / "copilot-state-watermark.db"
        self.make_copilot_db(copilot_db, [{}])
        state_file = self.state_dir / "copilot-watermark.json"
        state_file.write_text(json.dumps({
            "copilot-cli": {str(copilot_db): {"worktrees": {
                str(self.worktree): {"wm": "1"},
            }}},
        }))
        self.assertEqual(mds_metrics.main([
            "flush", "--source", "copilot-cli", "--task", str(self.task_dir),
            "--worktree", str(self.worktree), "--state-file", str(state_file),
            "--copilot-db", str(copilot_db),
        ]), 0)
        self.assertEqual(len(self.entries()), 2)

    def test_jsonl_readers_skip_damage_and_preserve_partial_bytes(self):
        valid = {
            "v": 1, "source": "opencode", "task": "task-x",
            "session": "ses", "message": "msg", "agent": "main",
            "model": "model", "provider": "provider",
            "tokens": {"input": 10, "output": 2},
            "ts": "2026-12-29T10:00:00Z",
        }
        valid_bytes = json.dumps(valid).encode("utf-8")
        damaged = (
            valid_bytes + b"\n" + b"\xff\n" + b"[]\n" + b"null\n" +
            b'"text"\n' + b"42\n" + b"{not-json}\n" +
            b'{"source":"opencode","message":"\xf0\x9f\x98"}\n' +
            b'{"source":"opencode","message":"partial'
        )
        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_bytes(damaged)
        entries = reporting._read_metrics(self.task_dir)
        self.assertEqual(entries, [valid])
        self.assertEqual(reporting._render_stats(entries)["calls"], 1)
        self.assertEqual(len(state_mod.load_existing_message_ids(
            self.task_dir)["entries"]), 1)
        self.assertEqual(vscode_reader._vscode_existing_accounting_rows(
            [metrics]), {})
        # Readers never truncate or rewrite a crash-damaged final line.
        self.assertTrue(metrics.read_bytes().endswith(
            b'{"source":"opencode","message":"partial'))
        self.assertEqual(mds_metrics.main([
            "summary", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "render", "--task", str(self.task_dir), "--json"]), 0)

    def test_malformed_state_json_shapes_do_not_crash_flush(self):
        payloads = (
            [], None, "text", 42,
            {"vscode": None}, {"vscode": []},
            {"vscode": {"ledger": []}},
            {"vscode": {"ledger": {"bad": {
                "status": "pending", "accounting": [], "entry": {},
            }}}},
        )
        for index, payload in enumerate(payloads):
            with self.subTest(payload=payload):
                state_file = self.state_dir / f"malformed-{index}.json"
                state_file.parent.mkdir(parents=True, exist_ok=True)
                state_file.write_text(json.dumps(payload))
                rc = mds_metrics.main([
                    "flush", "--source", "vscode",
                    "--task", str(self.task_dir),
                    "--worktree", str(self.worktree),
                    "--state-file", str(state_file),
                    "--vscode-sessions", str(self.tmp / "empty-sessions"),
                    "--copilot-session-state", str(self.tmp / "empty-events"),
                ])
                self.assertEqual(rc, 0)

    def test_native_jsonl_readers_skip_invalid_utf8_and_non_objects(self):
        sessions = self.tmp / "omp-damaged-sessions"
        path = sessions / "proj" / "2026-12-17_abc123.jsonl"
        self.make_omp_session(path)
        with path.open("ab") as fh:
            fh.write(b"\xff\n[]\nnull\n\"text\"\n42\n")
        entries = list(omp_reader.read_omp(
            sessions, self.worktree, {}))
        self.assertEqual(len(entries), 1)

    def test_non_string_metric_ids_are_deduplicated_safely(self):
        row = {
            "source": "vscode", "session": {"id": "session"},
            "message": ["accounting:x"], "tokens": {},
        }
        seen = {"ids": set(), "legacy": {}, "entries": []}
        self.assertFalse(state_mod.entry_is_duplicate(row, seen))
        self.assertTrue(state_mod.entry_is_duplicate(row, seen))

    def test_oversized_file_offsets_are_reset(self):
        sessions = self.tmp / "omp-oversized-offset"
        path = sessions / "proj" / "offset.jsonl"
        self.make_omp_session(path)
        stat = path.stat()
        states = {str(path): {
            "inode": stat.st_ino, "size": stat.st_size,
            "offset": 10 ** 1000,
        }}
        entries = list(omp_reader.read_omp(
            sessions, self.worktree, states))
        self.assertEqual(len(entries), 1)
        self.assertEqual(states[str(path)]["offset"], stat.st_size)

    def test_oversized_json_integer_loaders_fail_closed(self):
        huge = "1" * 5000
        payload = '{"value":' + huge + '}'
        self.assertIs(cursor_reader._cursor_json(payload),
                      cursor_reader._CURSOR_INVALID_JSON)
        self.assertIsNone(vscode_reader._vscode_json_value(payload))
        self.assertEqual(list(state_mod._iter_jsonl_bytes(
            (payload + "\n").encode("utf-8"))), [])

        state_file = self.state_dir / "oversized-state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(payload)
        self.assertEqual(state_mod.load_state(state_file), {})

        # The registry has two independent loaders. Both must tolerate the
        # plain ValueError raised by Python's oversized-integer safeguard.
        registry_state = self.state_dir / "oversized-registry.json"
        registry = vscode_reader._vscode_task_registry_path(registry_state)
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text('{"tasks":[' + huge + ']}')
        self.assertEqual(
            vscode_reader._vscode_registered_metrics_files(registry_state), [])
        vscode_reader._vscode_register_task(registry_state, self.task_dir)
        self.assertEqual(json.loads(registry.read_text()), {
            "tasks": [str(self.task_dir.resolve())],
        })

        # The OpenCode SQLite loader follows the same fail-closed path.
        db = self.tmp / "oversized-opencode.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        con.execute("UPDATE message SET data = ?", (payload,))
        con.commit()
        con.close()
        self.assertEqual(list(opencode_reader.read_opencode(
            db, self.worktree)), [])

    def test_sqlite_watermarks_reject_malformed_values(self):
        opencode_db = self.tmp / "opencode-malformed-watermark.db"
        self.make_opencode_db(opencode_db)
        copilot_db = self.tmp / "copilot-malformed-watermark.db"
        self.make_copilot_db(copilot_db, [{}])
        for value in ("1", True, -1, [], {}, 10 ** 1000):
            with self.subTest(source="opencode", value=value):
                rows = list(opencode_reader.read_opencode(
                    opencode_db, self.worktree, value, value))
                self.assertEqual(len(rows), 1)
            with self.subTest(source="copilot-cli", value=value):
                rows = list(copilot_reader.read_copilot(
                    copilot_db, self.worktree, value))
                self.assertEqual(len(rows), 1)

    def test_state_atomic_writes_do_not_share_suffix_temp_files(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        paths = [self.state_dir / name
                 for name in ("state.json", "state.yaml", "state")]
        barrier = Barrier(len(paths))

        def write(item):
            index, path = item
            barrier.wait()
            state_mod.save_state(path, {"index": index})

        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            list(pool.map(write, enumerate(paths)))
        for index, path in enumerate(paths):
            self.assertTrue(path.is_file())
            self.assertEqual(json.loads(path.read_text()), {"index": index})

    def test_typed_metric_ids_do_not_collide(self):
        seen = {"ids": set(), "legacy": {}, "entries": []}

        def row(message):
            return {"source": "vscode", "session": "session",
                    "message": message}

        values = (1, "1", ["a"], '["a"]', {"a": 1}, '{"a":1}',
                  0, False, [], {})
        for value in values:
            with self.subTest(value=value):
                candidate = row(value)
                self.assertFalse(state_mod.entry_is_duplicate(
                    candidate, seen))
                self.assertTrue(state_mod.entry_is_duplicate(
                    candidate, seen))


if __name__ == "__main__":
    unittest.main(verbosity=2)
