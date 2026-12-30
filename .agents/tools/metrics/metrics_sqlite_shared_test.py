#!/usr/bin/env python3
"""Fixture tests for MetricsSQLiteSharedTest."""

import unittest

import metrics_core as core
import metrics_readers_opencode as opencode_reader
import metrics_readers_copilot as copilot_reader
import metrics_readers_vscode as vscode_reader

from metrics_test_base import MetricsTestBase

class MetricsSQLiteSharedTest(MetricsTestBase):
    def test_corrupt_sqlite_stores_fail_closed(self):
        corrupt = self.tmp / "corrupt-store.db"
        corrupt.write_bytes(b"this is not a SQLite database\n")

        with self.assertRaises(core.MetricsSourceError):
            list(opencode_reader.read_opencode(
                corrupt, self.worktree))
        with self.assertRaises(core.MetricsSourceError):
            list(copilot_reader.read_copilot(
                corrupt, self.worktree))

        sessions = self.tmp / "vscode-sessions"
        group = sessions / "group"
        group.mkdir(parents=True)
        (group / "session.db").write_bytes(corrupt.read_bytes())
        with self.assertRaises(core.MetricsSourceError):
            list(vscode_reader.read_vscode(
                sessions, self.tmp / "vscode-state", self.worktree))

    def test_sqlite_database_replacement_is_not_suppressed(self):
        db = self.tmp / "opencode-replaced.db"
        self.make_opencode_db(db, message_id="msg_old")
        self.flush("opencode", opencode_db=db)
        db.unlink()
        self.make_opencode_db(db, message_id="msg_new")
        self.flush("opencode", opencode_db=db)
        self.assertEqual([entry["message"] for entry in self.entries()],
                         ["msg_old", "msg_new"])

        copilot_db = self.tmp / "copilot-replaced.db"
        self.make_copilot_db(copilot_db, [{"event_id": "event_old"}])
        self.flush("copilot-cli", copilot_db=copilot_db)
        copilot_db.unlink()
        self.make_copilot_db(copilot_db, [{"event_id": "event_new"}])
        self.flush("copilot-cli", copilot_db=copilot_db)
        messages = {entry["message"] for entry in self.entries()}
        self.assertIn("event_old", messages)
        self.assertIn("event_new", messages)

    def test_sqlite_reader_escapes_query_and_fragment_paths(self):
        for character in ("?", "#"):
            with self.subTest(character=character):
                db = self.tmp / f"odd{character}reader.db"
                self.make_opencode_db(db, session_id=f"ses_{character}")
                rows = list(opencode_reader.read_opencode(
                    db, self.worktree))
                self.assertEqual([entry["message"] for _, _, entry in rows],
                                 ["msg_1"])
                self.assertFalse((self.tmp / "odd.db").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
