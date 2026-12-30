#!/usr/bin/env python3
"""Fixture tests for MetricsCursorTest."""

import json
import os
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics
import metrics_core as core
import metrics_paths as paths
import metrics_state as state_mod
import metrics_reporting as reporting
from ade import cursor as cursor_reader
import metrics_commands as commands

from metrics_test_base import MetricsTestBase

class MetricsCursorTest(MetricsTestBase):
    def test_cursor_conflicting_workspace_ids_are_skipped(self):
        db = self.tmp / "cursor-conflict.db"
        other_worktree, other_task = self.make_other_task()
        metadata = [
            {"workspaceId": "workspace-current",
             "folderUri": {"fsPath": str(self.worktree)},
             "worktreeInfo": {"isWorktree": True}},
            {"workspaceId": "workspace-other",
             "folderUri": {"fsPath": str(other_worktree)},
             "worktreeInfo": {"isWorktree": True}},
        ]
        self.make_cursor_db(db, {
            "conflict": {
                "contextTokensUsed": 10,
                "workspaceIdentifier": {
                    "id": "workspace-other",
                    "uri": {"fsPath": str(other_worktree)},
                },
                "_header": {"workspaceId": "workspace-current"},
            },
        }, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(self.entries(), [])
        rc = mds_metrics.main([
            "flush", "--source", "cursor", "--task", str(other_task),
            "--worktree", str(other_worktree),
            "--state-file", str(self.state_dir / "state.json"),
            "--cursor-db", str(db),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(self.read_task(other_task), [])

    def test_cursor_cross_store_conflicting_paths_are_globally_skipped(self):
        import os
        from unittest import mock

        first = self.tmp / "cursor-conflict-first.db"
        second = self.tmp / "cursor-conflict-second.db"
        other_worktree, other_task = self.make_other_task()
        workspace_id = "workspace-shared"

        def data():
            return {
                "contextTokensUsed": 100,
                "workspaceIdentifier": {"id": workspace_id},
                "_header": {"workspaceId": workspace_id},
            }

        def metadata(path):
            return [{
                "workspaceId": workspace_id,
                "folderUri": {"fsPath": path},
                "worktreeInfo": {"isWorktree": True},
            }]

        self.make_cursor_db(
            first, {"composer-shared": data()},
            metadata=metadata(str(self.worktree)))
        self.make_cursor_db(
            second, {"composer-shared": data()},
            metadata=metadata(str(other_worktree)))

        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                  return_value=[first, second]):
            self.assertEqual(self.flush("cursor"), 0)
            rc = mds_metrics.main([
                "flush", "--source", "cursor", "--task", str(other_task),
                "--worktree", str(other_worktree),
                "--state-file", str(self.state_dir / "state.json"),
            ])
            self.assertEqual(rc, 0)

        # Neither per-store attribution nor a later flush may capture either
        # side of a globally conflicting conversation/workspace group.
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.read_task(other_task), [])

    def test_cursor_damaged_workspace_metadata_vetoes_multi_store(self):
        first = self.tmp / "cursor-metadata-valid.db"
        second = self.tmp / "cursor-metadata-damaged.db"
        workspace_id = "workspace-metadata-shared"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {"id": workspace_id},
        }
        metadata = [{
            "workspaceId": workspace_id,
            "folderUri": {"fsPath": str(self.worktree)},
            "worktreeInfo": {"isWorktree": True},
        }]
        self.make_cursor_db(first, {"composer-shared": data},
                            metadata=metadata)
        self.make_cursor_db(second, {"composer-shared": data})
        # The valid store alone authorizes attribution through its metadata.
        self.assertEqual(len(list(cursor_reader.read_cursor_databases(
            [first], self.worktree))), 1)
        con = sqlite3.connect(second)
        con.execute(
            "INSERT INTO ItemTable VALUES (?, ?)",
            ("workspaceMetadata.entries", "{not-json"))
        con.commit()
        con.close()
        # Ignoring the second row would let the first store's valid metadata
        # authorize both observations. The aggregate must veto instead.
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [first, second], self.worktree)), [])

    def test_cursor_damaged_workspace_metadata_vetoes_single_store(self):
        huge = "1" * 5000
        damaged_rows = (
            ("invalid-utf8", sqlite3.Binary(b"\xff")),
            ("malformed-json", "{not-json"),
            ("oversized-integer", '{"entries":[' + huge + ']}'),
            ("wrong-top-level-shape", json.dumps([])),
            ("wrong-entries-shape",
             json.dumps({"entries": {"workspace": {}}})),
            ("wrong-item-shape", json.dumps({"entries": [1]})),
            (
                "wrong-is-worktree-shape",
                json.dumps({"entries": [{
                    "workspaceId": "workspace-metadata-damage",
                    "worktreeInfo": {"isWorktree": []},
                }]}),
            ),
            (
                "wrong-folder-uri-fs-path-shape",
                json.dumps({"entries": [{
                    "workspaceId": "workspace-metadata-damage",
                    "folderUri": {"fsPath": []},
                }]}),
            ),
            (
                "wrong-path-uri-fs-path-shape",
                json.dumps({"entries": [{
                    "workspaceId": "workspace-metadata-damage",
                    "paths": [{"uri": {"fsPath": 1}}],
                }]}),
            ),
        )
        for name, raw in damaged_rows:
            with self.subTest(damage=name):
                db = self.tmp / f"cursor-metadata-{name}.db"
                data = {
                    "contextTokensUsed": 100,
                    "workspaceIdentifier": {
                        "id": "workspace-metadata-damage",
                        "uri": {"fsPath": str(self.worktree)},
                    },
                }
                self.make_cursor_db(db, {"composer-1": data})
                # The direct URI is a valid attribution control. Damaging the
                # metadata row must not be hidden by that otherwise valid row.
                self.assertEqual(len(list(cursor_reader.read_cursor_databases(
                    [db], self.worktree))), 1)
                con = sqlite3.connect(db)
                con.execute(
                    "INSERT INTO ItemTable VALUES (?, ?)",
                    ("workspaceMetadata.entries", raw))
                con.commit()
                con.close()
                self.assertEqual(list(cursor_reader.read_cursor_databases(
                    [db], self.worktree)), [])
                self.assertIs(cursor_reader._cursor_workspace_metadata({
                    "workspaceMetadata.entries": raw,
                }), cursor_reader._CURSOR_INVALID_JSON)
                self.assertFalse(cursor_reader._cursor_workspace_details(
                    data, {}, cursor_reader._CURSOR_INVALID_JSON)["valid"])

    def test_cursor_default_db_finds_wsl_windows_store(self):
        import os
        from unittest import mock

        home = self.tmp / "home"
        db = (self.tmp / "mnt" / "c" / "Users" / "dariu" / "AppData" /
              "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb")
        db.parent.mkdir(parents=True)
        db.write_bytes(b"")
        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}):
            selected = cursor_reader.default_cursor_db(
                home=home, wsl_root=self.tmp / "mnt")
        self.assertEqual(selected, db)

    def test_cursor_direct_legacy_equal_timestamp_recurrence_is_retained(self):
        def legacy(value):
            data = {"contextTokensUsed": value, "contextTokenLimit": 8192}
            digest = cursor_reader._cursor_snapshot_digest(data)
            entry = core.make_entry(
                source="cursor", task="task-x", session="composer-legacy",
                message=f"composer-legacy:{digest}", agent="unknown",
                model="unknown", provider="unknown",
                tokens={"input": value, "output": 0,
                        "cache_read": 0, "cache_write": 0},
                ts="2026-12-29T10:00:00Z", status="estimated")
            entry["granularity"] = "snapshot"
            entry["context_token_limit"] = 8192
            # No snapshot_observation: this is opaque legacy history.
            return entry

        first = legacy(100)
        second = legacy(200)
        third = legacy(100)
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps(first) + "\n" + json.dumps(second) + "\n")
        seen = state_mod.load_existing_message_ids(self.task_dir)

        # Equal normalized timestamps must not turn L3 into a duplicate of L1.
        self.assertFalse(cursor_reader._cursor_entry_is_duplicate(third, seen))
        self.assertEqual(third["tokens"]["input"], 100)
        self.assertIn(":repeat-", third["message"])
        self.assertEqual(len(seen["entries"]), 3)

    def test_cursor_estimated_snapshots_and_idempotency(self):
        db = self.tmp / "cursor.db"
        workspace_id = "workspace-task"
        uri = {"fsPath": str(self.worktree)}
        data = {
            "contextTokensUsed": 1234, "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {"id": workspace_id, "uri": uri},
        }
        self.make_cursor_db(db, {"composer-1": data})
        self.flush("cursor", cursor_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["source"], "cursor")
        self.assertEqual(entry["status"], "estimated")
        self.assertEqual(entry["granularity"], "snapshot")
        self.assertEqual(entry["tokens"], {
            "input": 1234, "output": 0, "cache_read": 0, "cache_write": 0,
        })
        self.assertEqual(entry["context_token_limit"], 8192)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)

        data["contextTokensUsed"] = 1500
        data["lastUpdatedAt"] = 1798018470000
        self.make_cursor_db(db, {"composer-1": data})
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 2)
        self.assertEqual(self.entries()[-1]["tokens"]["input"], 1500)

    def test_cursor_estimates_use_latest_and_peak_per_conversation(self):
        def snapshot(session, message, ts, input_tokens):
            return {
                "v": 1, "source": "cursor", "session": session,
                "message": message, "task": "task-x", "agent": "unknown",
                "model": "unknown", "provider": "unknown",
                "tokens": {"input": input_tokens, "output": 0,
                           "cache_read": 0, "cache_write": 0},
                "status": "estimated", "granularity": "snapshot", "ts": ts,
            }

        entries = [
            snapshot("a", "a1", "2026-12-29T10:00:00Z", 100),
            snapshot("a", "a2", "2026-12-29T11:00:00Z", 300),
            snapshot("a", "a3", "2026-12-29T12:00:00Z", 200),
            snapshot("b", "b1", "2026-12-29T10:30:00Z", 50),
        ]
        stats = reporting._render_stats(entries)
        estimated = stats["estimated"]
        self.assertEqual(stats["calls"], 0)
        self.assertEqual(estimated["snapshots"], 4)
        self.assertEqual(estimated["conversations"], 2)
        self.assertEqual(estimated["latest_input"], 250)
        self.assertEqual(estimated["peak_input"], 350)
        # The compatibility input field is peak occupancy, not the raw sum 650.
        self.assertEqual(estimated["input"], 350)
        self.assertEqual(estimated["by_source"]["cursor"]["latest_input"], 250)
        self.assertEqual(estimated["by_source"]["cursor"]["peak_input"], 350)

        # The same native conversation in two task files is still one
        # conversation for rollup estimate accounting.
        cross_task = snapshot("a", "a4", "2026-12-29T13:00:00Z", 400)
        cross_task["task"] = "task-y"
        cross_stats = reporting._render_stats(entries + [cross_task])
        self.assertEqual(cross_stats["estimated"]["conversations"], 2)
        self.assertEqual(cross_stats["estimated"]["snapshots"], 5)
        self.assertEqual(cross_stats["estimated"]["latest_input"], 450)
        self.assertEqual(cross_stats["estimated"]["peak_input"], 450)

    def test_cursor_flush_reads_all_discovered_databases(self):
        import os
        from unittest import mock

        first = self.tmp / "cursor-linux.db"
        second = self.tmp / "cursor-windows.db"
        data = {
            "contextTokensUsed": 50,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(first, {"composer-linux": data})
        self.make_cursor_db(second, {"composer-windows": data})
        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                  return_value=[first, second]):
            self.flush("cursor")
            self.flush("cursor")
        self.assertEqual(
            {entry["session"] for entry in self.entries()},
            {"composer-linux", "composer-windows"})
        self.assertEqual(len(self.entries()), 2)

    def test_cursor_flush_requires_state_outside_workspace(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        outside = self.tmp / "outside-workspace"
        task = outside / "task"
        worktree = outside / "repo"
        task.mkdir(parents=True)
        worktree.mkdir(parents=True)
        db = self.tmp / "cursor-no-state.db"
        self.make_cursor_db(db, {"composer-1": {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-outside",
                "uri": {"fsPath": str(worktree)},
            },
        }})
        argv = [
            "flush", "--source", "cursor", "--task", str(task),
            "--worktree", str(worktree), "--cursor-db", str(db),
        ]
        errors = io.StringIO()
        with redirect_stderr(errors):
            rc = mds_metrics.main(argv)
        self.assertNotEqual(rc, 0)
        self.assertIn("persistent state file", errors.getvalue())
        self.assertFalse((task / "metrics.jsonl").exists())
        self.assertEqual(list(task.rglob("state.json")), [])

        # Dry runs remain read-only and do not require or save a state file.
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main(argv + ["--dry-run"])
        self.assertEqual(rc, 0)
        self.assertFalse((task / "metrics.jsonl").exists())
        self.assertEqual(list(task.rglob("state.json")), [])

    def test_cursor_header_only_recurrence_is_captured_and_idempotent(self):
        db = self.tmp / "cursor-header-recurrence.db"
        workspace_id = "workspace-task"
        data = {
            "contextTokenLimit": 8192,
            # Keep the composerData timestamp fixed: only composerHeaders
            # native version fields distinguish these observations.
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": workspace_id,
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        for value, header_timestamp in (
                (100, 1798018469000),
                (200, 1798018470000),
                (100, 1798018469500)):
            data["contextTokensUsed"] = value
            data["_header"] = {
                "workspaceId": workspace_id,
                "lastUpdatedAt": header_timestamp,
                "checkpointAt": header_timestamp,
            }
            self.make_cursor_db(db, {"composer-1": data})
            self.flush("cursor", cursor_db=db)

        entries = self.entries()
        self.assertEqual([entry["tokens"]["input"] for entry in entries],
                         [100, 200, 100])
        # The recurrence has the same semantic snapshot ID as the first
        # occupancy, but a distinct native observation and repeat suffix.
        self.assertEqual(
            entries[0]["message"].split(":repeat-")[0],
            entries[2]["message"].split(":repeat-")[0])
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 3)

    def test_cursor_identical_observation_emits_if_any_store_history_differs(self):
        data = {
            "contextTokensUsed": 100,
            "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": "workspace-identical-history",
                "uri": {"fsPath": str(self.worktree)},
            },
        }

        def entry(store):
            return cursor_reader._cursor_snapshot_entry(
                data, {}, "composer-1", store_id=store,
                worktree=str(self.worktree))

        snapshot = cursor_reader._cursor_entry_fingerprint(entry("store-a"))
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                # Both stores have the same native O and semantic S. Store A
                # already has S, while store B has a different prior S. The
                # representative-only policy incorrectly suppressed this case.
                cursor_state = {
                    "ledger": {},
                    "last": {
                        "store-a": {"composer-1": snapshot},
                        "store-b": {"composer-1": "different-snapshot"},
                    },
                    "observations": {},
                }
                candidates = [entry("store-a"), entry("store-b")]
                if reverse:
                    candidates.reverse()
                seen = {"ids": set(), "legacy": {}, "entries": []}
                emitted = cursor_reader._cursor_capture_cursor_entries(
                    candidates, seen, cursor_state)
                self.assertEqual(len(emitted), 1)
                self.assertEqual(
                    cursor_state["last"]["store-b"]["composer-1"], snapshot)
                self.assertIsNotNone(
                    cursor_state["ledger"]["composer-1"][
                        emitted[0]["snapshot_observation"]]["message"])

                # Exact (composer,O) idempotency remains global on later reads.
                repeated = cursor_reader._cursor_capture_cursor_entries(
                    [entry("store-a"), entry("store-b")],
                    {"ids": set(), "legacy": {}, "entries": emitted},
                    cursor_state)
                self.assertEqual(repeated, [])

    def test_cursor_identical_observation_updates_all_store_histories(self):
        import os
        from unittest import mock

        def run(reverse):
            first = self.tmp / f"cursor-identical-{reverse}-first.db"
            second = self.tmp / f"cursor-identical-{reverse}-second.db"
            task = self.tmp / f"cursor-identical-task-{reverse}"
            task.mkdir()
            state_file = self.tmp / f"cursor-identical-state-{reverse}.json"

            def data(timestamp):
                return {
                    "contextTokensUsed": 100,
                    "contextTokenLimit": 8192,
                    "lastUpdatedAt": timestamp,
                    "workspaceIdentifier": {
                        "id": "workspace-identical",
                        "uri": {"fsPath": str(self.worktree)},
                    },
                }

            self.make_cursor_db(
                first, {"composer-1": data(1798018469000)})
            self.make_cursor_db(
                second, {"composer-1": data(1798018469000)})
            databases = [second, first] if reverse else [first, second]

            def flush():
                with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                        mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                          return_value=databases):
                    return mds_metrics.main([
                        "flush", "--source", "cursor", "--task", str(task),
                        "--worktree", str(self.worktree),
                        "--state-file", str(state_file),
                    ])

            # The exact same native observation in both stores emits only one
            # row, but both stores must retain that observation and last_S.
            self.assertEqual(flush(), 0)
            self.assertEqual(len(self.read_task(task)), 1)
            # Change only store B's native timestamp. Its new O has the same S
            # and must be ledgered and suppressed, not emitted a second time.
            self.make_cursor_db(
                second, {"composer-1": data(1798018470000)})
            self.assertEqual(flush(), 0)
            self.assertEqual(len(self.read_task(task)), 1)
            self.assertEqual(flush(), 0)
            self.assertEqual(len(self.read_task(task)), 1)

            state = json.loads(state_file.read_text())
            cursor_state = state["cursor"]["tasks"][str(task)][
                "worktrees"][str(self.worktree)]
            first_store = str(first.resolve())
            second_store = str(second.resolve())
            self.assertEqual(set(cursor_state["last"]),
                             {first_store, second_store})
            self.assertEqual(len(cursor_state["ledger"]["composer-1"]), 2)
            self.assertEqual(len(cursor_state["observations"][second_store][
                "composer-1"]), 2)

        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                run(reverse)

    def test_cursor_invalid_occupancy_rows_still_reject_global_conflicts(self):
        import os
        from unittest import mock

        first = self.tmp / "cursor-invalid-first.db"
        second = self.tmp / "cursor-invalid-second.db"
        other_worktree, other_task = self.make_other_task()
        missing = object()
        invalid_values = (missing, -1, "100", True)
        valid_rows = {}
        invalid_rows = {}
        for index, value in enumerate(invalid_values):
            composer = f"composer-invalid-{index}"
            workspace_id = f"workspace-invalid-{index}"

            def data(context, include=True):
                row = {
                    "workspaceIdentifier": {
                        "id": workspace_id,
                        "uri": {"fsPath": str(self.worktree)},
                    },
                    "_header": {"workspaceId": workspace_id},
                }
                if include:
                    row["contextTokensUsed"] = context
                return row

            valid_rows[composer] = data(100)
            invalid = data(value, include=value is not missing)
            invalid["workspaceIdentifier"]["uri"]["fsPath"] = str(
                other_worktree)
            invalid_rows[composer] = invalid

        self.make_cursor_db(first, valid_rows)
        self.make_cursor_db(second, invalid_rows)
        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                  return_value=[first, second]):
            self.flush("cursor")
            self.flush("cursor")
            rc = mds_metrics.main([
                "flush", "--source", "cursor", "--task", str(other_task),
                "--worktree", str(other_worktree),
                "--state-file", str(self.state_dir / "state.json"),
            ])
            self.assertEqual(rc, 0)

        # Each invalid row has a disjoint path from its valid peer. Filtering
        # those rows before attribution would incorrectly emit the valid rows.
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.read_task(other_task), [])

    def test_cursor_invalid_utf8_row_vetoes_global_attribution(self):
        first = self.tmp / "cursor-utf8-first.db"
        second = self.tmp / "cursor-utf8-second.db"
        other_worktree, _ = self.make_other_task()
        workspace_id = "workspace-utf8"

        def data(path):
            return {
                "contextTokensUsed": 100,
                "workspaceIdentifier": {
                    "id": workspace_id, "uri": {"fsPath": path},
                },
            }

        self.make_cursor_db(
            first, {"composer-shared": data(str(self.worktree))})
        invalid_data = data(str(other_worktree))
        self.make_cursor_db(
            second, {"composer-shared": invalid_data})
        raw = json.dumps(invalid_data).encode("utf-8")
        raw = raw[:-1] + b',"damaged":"\xff"}'
        con = sqlite3.connect(second)
        con.execute(
            "UPDATE cursorDiskKV SET value = ? WHERE key = ?",
            (sqlite3.Binary(raw), "composerData:composer-shared"))
        con.commit()
        con.close()

        # The valid store alone is attributable. The damaged store must remain
        # in the global group as an invalid observation; dropping it would let
        # the valid store hide a conflicting native attribution.
        self.assertEqual(len(list(cursor_reader.read_cursor_databases(
            [first], self.worktree))), 1)
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [first, second], self.worktree)), [])

    def test_cursor_invalid_utf8_text_metadata_vetoes_aggregate(self):
        first = self.tmp / "cursor-text-valid.db"
        second = self.tmp / "cursor-text-damaged.db"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-invalid-text",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(first, {"composer-valid": data})
        self.make_cursor_db(second, {"composer-damaged": data})
        con = sqlite3.connect(second)
        # CAST produces invalid SQLite TEXT, rather than a BLOB handled by the
        # JSON reader. SQLite raises during row decoding before the metadata
        # veto can see the value.
        con.execute(
            "INSERT INTO ItemTable VALUES (?, CAST(x'ff' AS TEXT))",
            ("workspaceMetadata.entries",))
        con.commit()
        con.close()

        # The valid store is attributable by its direct URI. The damaged store
        # is not attributable on its own, and either store order must veto the
        # aggregate instead of letting the valid store authorize a guess.
        self.assertEqual(len(list(cursor_reader.read_cursor_databases(
            [first], self.worktree))), 1)
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [second], self.worktree)), [])
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [first, second], self.worktree)), [])
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [second, first], self.worktree)), [])

    def test_cursor_legacy_subsecond_recurrence_is_not_suppressed(self):
        db = self.tmp / "cursor-legacy-subsecond.db"
        data = {
            "contextTokensUsed": 100,
            "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        digest = cursor_reader._cursor_snapshot_digest(data)
        legacy = core.make_entry(
            source="cursor", task="task-x", session="composer-1",
            message=f"composer-1:{digest}", agent="unknown",
            model="unknown", provider="unknown",
            tokens={"input": 100, "output": 0,
                    "cache_read": 0, "cache_write": 0},
            ts=core.epoch_to_iso(1798018469000), status="estimated")
        legacy["granularity"] = "snapshot"
        legacy["context_token_limit"] = 8192
        # Deliberately no snapshot_observation: this is a legacy JSONL row.
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps(legacy) + "\n")

        # Both native timestamps normalize to the same second, but 1.5 is a
        # new observation rather than a duplicate of the legacy row.
        data["lastUpdatedAt"] = 1798018469500
        self.make_cursor_db(db, {"composer-1": data})
        self.flush("cursor", cursor_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertNotIn("snapshot_observation", entries[0])
        self.assertIn("snapshot_observation", entries[1])
        self.assertEqual(entries[0]["ts"], entries[1]["ts"])
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 2)

    def test_cursor_nested_malformed_policy_state_is_recovered(self):
        db = self.tmp / "cursor-malformed-policy.db"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(db, {"composer-1": data})
        state_file = self.state_dir / "cursor-policy.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({
            "cursor": {"tasks": {str(self.task_dir): {"worktrees": {
                str(self.worktree): {
                    "ledger": {"composer-1": None},
                    "last": {"store": None},
                    "observations": {"store": None},
                },
            }}}},
        }))
        rc = mds_metrics.main([
            "flush", "--source", "cursor", "--task", str(self.task_dir),
            "--worktree", str(self.worktree), "--state-file", str(state_file),
            "--cursor-db", str(db),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.entries()), 1)

    def test_cursor_non_finite_exponent_is_not_serialized(self):
        db = self.tmp / "cursor-infinite-json.db"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-infinite",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(db, {"composer-1": data})
        con = sqlite3.connect(db)
        con.execute("""
            UPDATE cursorDiskKV SET value = ?
            WHERE key = 'composerData:composer-1'
        """, ('{"contextTokensUsed":1e999,'
              '"workspaceIdentifier":{"id":"workspace-infinite",'
              '"uri":{"fsPath":"%s"}}}' % self.worktree,))
        con.commit()
        con.close()

        self.assertEqual(list(cursor_reader.read_cursor(
            db, self.worktree)), [])

    def test_cursor_nonworktree_metadata_and_empty_window_are_conservative(self):
        db = self.tmp / "cursor-conservative.db"
        metadata = [
            {"workspaceId": "not-a-worktree",
             "folderUri": {"fsPath": str(self.worktree)},
             "worktreeInfo": {"isWorktree": False}},
            {"workspaceId": "workspace-task",
             "folderUri": {"fsPath": str(self.worktree)},
             "worktreeInfo": {"isWorktree": True}},
        ]
        self.make_cursor_db(db, {
            "not-worktree": {
                "contextTokensUsed": 10,
                "workspaceIdentifier": {
                    "id": "not-a-worktree",
                    "uri": {"fsPath": str(self.worktree)},
                },
                "_header": {"workspaceId": "not-a-worktree"},
            },
            "stale-empty": {
                "contextTokensUsed": 20,
                "workspaceIdentifier": {"id": "empty-window"},
                "_header": {"workspaceId": "workspace-task"},
            },
        }, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(self.entries(), [])

    def test_cursor_null_optional_metadata_containers_are_absent(self):
        workspace_id = "workspace-null-optional"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": workspace_id,
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        metadata_cases = {
            "entries": {"entries": None},
            "folder-uri": {"entries": [{
                "workspaceId": workspace_id, "folderUri": None,
            }]},
            "paths": {"entries": [{
                "workspaceId": workspace_id, "paths": None,
            }]},
            "path-uri": {"entries": [{
                "workspaceId": workspace_id, "paths": [{"uri": None}],
            }]},
            "worktree-info": {"entries": [{
                "workspaceId": workspace_id, "worktreeInfo": None,
            }]},
            "nested-uri": {"entries": [{
                "workspaceId": workspace_id,
                "folderUri": {"fsPath": None},
            }]},
        }
        for name, metadata in metadata_cases.items():
            with self.subTest(optional_field=name):
                db = self.tmp / f"cursor-null-{name}.db"
                self.make_cursor_db(db, {"composer-1": data},
                                    metadata=metadata)
                # The direct URI independently authorizes attribution. Null
                # optional metadata must not turn that valid row into a veto.
                self.assertEqual(len(list(cursor_reader.read_cursor_databases(
                    [db], self.worktree))), 1)

    def test_cursor_occupancy_recurrence_is_captured(self):
        db = self.tmp / "cursor-recurrence.db"
        data = {
            "contextTokenLimit": 8192,
            "promptTokenBreakdown": {"categories": []},
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        for value, timestamp in ((100, 1798018469000),
                                 (200, 1798018470000),
                                 (100, 1798018471000)):
            data["contextTokensUsed"] = value
            data["lastUpdatedAt"] = timestamp
            data["conversationCheckpointLastUpdatedAt"] = timestamp + 1
            data["latestChatGenerationUUID"] = f"generation-{timestamp}"
            self.make_cursor_db(db, {"composer-1": data})
            self.flush("cursor", cursor_db=db)
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200, 100])
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 3)
        stats = reporting._render_stats(self.entries())
        self.assertEqual(stats["estimated"]["latest_input"], 100)
        self.assertEqual(stats["estimated"]["peak_input"], 200)

    def test_cursor_out_of_order_observation_is_idempotent(self):
        db = self.tmp / "cursor-out-of-order.db"
        data = {
            "contextTokenLimit": 8192,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        for value, timestamp in ((100, 1798018469000),
                                 (200, 1798018470000),
                                 (100, 1798018469500)):
            data["contextTokensUsed"] = value
            data["lastUpdatedAt"] = timestamp
            self.make_cursor_db(db, {"composer-1": data})
            self.flush("cursor", cursor_db=db)
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200, 100])
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 3)

    def test_cursor_oversized_integer_is_not_serialized(self):
        db = self.tmp / "cursor-oversized-integer.db"
        data = {
            "contextTokensUsed": 10 ** 309,
            "workspaceIdentifier": {
                "id": "workspace-oversized",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(db, {"composer-1": data})

        self.assertEqual(list(cursor_reader.read_cursor(
            db, self.worktree)), [])

    def test_cursor_same_composer_across_stores_is_idempotent(self):
        import os
        from unittest import mock

        first = self.tmp / "cursor-first.db"
        second = self.tmp / "cursor-second.db"
        first_data = {
            "contextTokensUsed": 100,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        second_data = dict(first_data)
        second_data["contextTokensUsed"] = 200
        second_data["lastUpdatedAt"] = 1798018470000
        self.make_cursor_db(first, {"composer-1": first_data})
        self.make_cursor_db(second, {"composer-1": second_data})
        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                  return_value=[first, second]):
            for _ in range(3):
                self.flush("cursor")
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200])

    def test_cursor_same_id_conflicting_uris_are_skipped(self):
        db = self.tmp / "cursor-uri-conflict.db"
        other_worktree, other_task = self.make_other_task()
        metadata = [{
            "workspaceId": "workspace-task",
            "folderUri": {"fsPath": str(self.worktree)},
            "worktreeInfo": {"isWorktree": True},
        }]
        self.make_cursor_db(db, {
            "conflict": {
                "contextTokensUsed": 10,
                "workspaceIdentifier": {
                    "id": "workspace-task",
                    "uri": {"fsPath": str(other_worktree)},
                },
                "_header": {"workspaceId": "workspace-task"},
            },
        }, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(self.entries(), [])
        rc = mds_metrics.main([
            "flush", "--source", "cursor", "--task", str(other_task),
            "--worktree", str(other_worktree),
            "--state-file", str(self.state_dir / "state.json"),
            "--cursor-db", str(db),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(self.read_task(other_task), [])

    def test_cursor_shared_task_backfill_is_worktree_scoped(self):
        db = self.tmp / "cursor-shared-task.db"
        other_worktree = (
            self.ws / ".worktrees" / "proj" / "task-y" / "repo")
        other_worktree.mkdir(parents=True)
        data = {
            "contextTokensUsed": 100,
            "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": "workspace-shared-task",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(db, {"composer-1": data})
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)

        # Reuse the same task directory, DB, composer, and semantic occupancy
        # for worktree B. A's row must not become B's native history.
        data["workspaceIdentifier"]["uri"]["fsPath"] = str(other_worktree)
        self.make_cursor_db(db, {"composer-1": data})
        argv = [
            "flush", "--source", "cursor", "--task", str(self.task_dir),
            "--worktree", str(other_worktree),
            "--state-file", str(self.state_dir / "state.json"),
            "--cursor-db", str(db),
        ]
        self.assertEqual(mds_metrics.main(argv), 0)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(
            {entry["snapshot_worktree"] for entry in entries},
            {str(self.worktree), str(other_worktree)})
        self.assertEqual(
            len({entry["message"] for entry in entries}), len(entries))
        # Both worktrees remain idempotent when their shared task file is
        # read again, despite using the same composer and semantic snapshot.
        self.assertEqual(mds_metrics.main(argv), 0)
        self.assertEqual(self.flush("cursor", cursor_db=db), 0)
        self.assertEqual(len(self.entries()), 2)

    def test_cursor_skips_unattributable_and_nonworktree_workspaces(self):
        db = self.tmp / "cursor.db"
        self.make_cursor_db(db, {
            "empty": {"contextTokensUsed": 10,
                      "workspaceIdentifier": {"id": "empty-window"}},
            "unknown": {"contextTokensUsed": 20,
                        "workspaceIdentifier": {"id": "12345"}},
            "other": {"contextTokensUsed": 30,
                      "workspaceIdentifier": {
                          "id": "other", "uri": {"fsPath": "/elsewhere"}}},
        })
        self.flush("cursor", cursor_db=db)
        self.assertEqual(self.entries(), [])

    def test_cursor_stale_state_after_failed_save_does_not_suppress_recurrence(
            self):
        from unittest import mock

        db = self.tmp / "cursor-stale-state.db"

        def data(value, timestamp):
            return {
                "contextTokensUsed": value,
                "contextTokenLimit": 8192,
                "lastUpdatedAt": timestamp,
                "conversationCheckpointLastUpdatedAt": timestamp + 1,
                "latestChatGenerationUUID": f"generation-{timestamp}",
                "workspaceIdentifier": {
                    "id": "workspace-stale",
                    "uri": {"fsPath": str(self.worktree)},
                },
            }

        self.make_cursor_db(db, {"composer-1": data(100, 1798018469000)})
        self.flush("cursor", cursor_db=db)

        self.make_cursor_db(db, {"composer-1": data(200, 1798018470000)})
        with mock.patch.object(
                commands, "save_state",
                side_effect=RuntimeError("simulated save failure")):
            with self.assertRaisesRegex(RuntimeError,
                                        "simulated save failure"):
                self.flush("cursor", cursor_db=db)

        self.make_cursor_db(db, {"composer-1": data(100, 1798018471000)})
        self.flush("cursor", cursor_db=db)
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200, 100])

    def test_cursor_store_order_independent_native_ledger(self):
        import os
        from unittest import mock

        first = self.tmp / "cursor-order-first.db"
        second = self.tmp / "cursor-order-second.db"

        def data(value, timestamp):
            return {
                "contextTokensUsed": value,
                "contextTokenLimit": 8192,
                "lastUpdatedAt": timestamp,
                "workspaceIdentifier": {
                    "id": "workspace-order",
                    "uri": {"fsPath": str(self.worktree)},
                },
            }

        def flush_for(task, state_file, databases):
            with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}), \
                    mock.patch.object(cursor_reader, "_cursor_db_candidates",
                                      return_value=databases):
                return mds_metrics.main([
                    "flush", "--source", "cursor", "--task", str(task),
                    "--worktree", str(self.worktree),
                    "--state-file", str(state_file),
                ])

        def run(databases, run_index):
            task = self.tmp / f"cursor-order-task-{run_index}"
            task.mkdir()
            state_file = self.tmp / f"cursor-order-state-{run_index}.json"
            self.make_cursor_db(first, {"composer-1": data(100, 1798018469000)})
            self.make_cursor_db(second, {"composer-1": data(200, 1798018470000)})
            counts = []
            for value, timestamp in ((None, None), (200, 1798018471000),
                                     (100, 1798018472000)):
                if value is not None:
                    self.make_cursor_db(
                        first, {"composer-1": data(value, timestamp)})
                self.assertEqual(flush_for(task, state_file, databases), 0)
                counts.append(len(self.read_task(task)))
            self.assertEqual(flush_for(task, state_file, databases), 0)
            self.assertEqual(len(self.read_task(task)), 4)
            normalized = sorted(
                (entry["snapshot_store"], entry["snapshot_observation"],
                 entry["message"], entry["tokens"]["input"])
                for entry in self.read_task(task))
            return counts, normalized

        forward = run([first, second], 0)
        reverse = run([second, first], 1)
        self.assertEqual(forward[0], [2, 3, 4])
        self.assertEqual(reverse[0], [2, 3, 4])
        self.assertEqual(forward[1], reverse[1])

    def test_cursor_unscoped_row_is_not_native_history(self):
        db = self.tmp / "cursor-unscoped.db"
        data = {
            "contextTokensUsed": 100,
            "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "workspaceIdentifier": {
                "id": "workspace-unscoped",
                "uri": {"fsPath": str(self.worktree)},
            },
        }
        self.make_cursor_db(db, {"composer-1": data})
        legacy = next(cursor_reader.read_cursor(db, self.worktree))
        legacy.pop("snapshot_worktree")
        legacy["task"] = "task-x"
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps(legacy) + "\n")

        # An unscoped row is ambiguous, so it reserves its ID but cannot
        # suppress the native observation or import its last_S. The new row
        # receives a repeat suffix rather than silently losing the recurrence.
        self.flush("cursor", cursor_db=db)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertNotIn("snapshot_worktree", entries[0])
        self.assertEqual(entries[1]["snapshot_worktree"], str(self.worktree))
        self.assertIn(":repeat-", entries[1]["message"])
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 2)

    def test_cursor_valid_nested_workspace_metadata_shapes(self):
        db = self.tmp / "cursor-metadata-valid-nested.db"
        workspace_id = "workspace-nested-valid"
        data = {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {"id": workspace_id},
        }
        metadata = {"entries": [{
            "workspaceId": workspace_id,
            "folderUri": {"fsPath": {"path": str(self.worktree)}},
            "paths": [{
                "uri": {"external": {"path": str(self.worktree)}},
                "unknownMetadata": [1, True],
            }],
            "worktreeInfo": {
                "isWorktree": True, "unknownMetadata": {},
            },
            # Unknown metadata remains opaque even when it resembles a known
            # field with a damaged value.
            "unknownMetadata": {"folderUri": {"fsPath": []}},
        }, {
            "workspaceId": workspace_id,
            "folderUri": str(self.worktree),
            "worktreeInfo": {"isWorktree": None},
        }]}
        self.make_cursor_db(db, {"composer-1": data}, metadata=metadata)

        # Recursive dictionaries, strings, null/missing optional markers, and
        # unknown fields keep their existing attribution behavior.
        self.assertEqual(len(list(cursor_reader.read_cursor_databases(
            [db], self.worktree))), 1)

    def test_cursor_volatile_fields_do_not_create_snapshots(self):
        db = self.tmp / "cursor-volatile.db"
        workspace_id = "workspace-task"
        data = {
            "contextTokensUsed": 1234, "contextTokenLimit": 8192,
            "lastUpdatedAt": 1798018469000,
            "conversationCheckpointLastUpdatedAt": 1798018470000,
            "latestChatGenerationUUID": "generation-1",
            "workspaceIdentifier": {"id": workspace_id},
            "_header": {"workspaceId": workspace_id,
                        "lastUpdatedAt": 1798018469000,
                        "checkpointAt": 1798018470000},
        }
        metadata = [{
            "workspaceId": workspace_id,
            "folderUri": {"fsPath": str(self.worktree)},
            "worktreeInfo": {"isWorktree": True},
        }]
        self.make_cursor_db(db, {"composer-1": data}, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)
        message = self.entries()[0]["message"]

        data["lastUpdatedAt"] = 1798018480000
        data["conversationCheckpointLastUpdatedAt"] = 1798018481000
        data["latestChatGenerationUUID"] = "generation-2"
        data["_header"]["lastUpdatedAt"] = 1798018482000
        data["_header"]["checkpointAt"] = 1798018483000
        self.make_cursor_db(db, {"composer-1": data}, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.entries()[0]["message"], message)
        # The suppressed volatile O remains ledgered and stays idempotent.
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)

        data["contextTokensUsed"] = 1500
        self.make_cursor_db(db, {"composer-1": data}, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 2)

    def test_cursor_windows_uri_and_itemtable_attribution(self):
        db = self.tmp / "cursor.db"
        windows_worktree = "C:\\work\\project\\task-x\\repo"
        local_worktree = "/mnt/c/work/project/task-x/repo"
        self.assertEqual(
            paths._cursor_uri_path({"fsPath": windows_worktree}),
            local_worktree)
        self.assertTrue(paths._cursor_path_matches(
            windows_worktree, local_worktree))
        self.assertTrue(paths._cursor_path_matches(
            local_worktree, windows_worktree))
        self.assertTrue(paths._cursor_path_matches(
            "C:\\Work\\Project\\Task-X\\Repo",
            "/mnt/c/work/project/task-x/repo"))
        self.assertTrue(paths._cursor_path_matches(
            "/mnt/c/work/project/task-x/repo",
            "C:\\Work\\Project\\Task-X\\Repo"))
        self.assertFalse(paths._cursor_path_matches(
            "file://server/share/repo", "/server/share/repo"))
        self.assertFalse(paths._cursor_path_matches(
            "\\\\server\\share\\repo", "/server/share/repo"))
        self.assertTrue(paths._cursor_path_matches(
            "file://server/share/repo", "\\\\server\\share\\repo"))
        metadata = [{
            "workspaceId": "workspace-task",
            "folderUri": {"fsPath": str(self.worktree)},
            "worktreeInfo": {"isWorktree": True},
        }]
        self.make_cursor_db(db, {
            "composer-1": {
                "contextTokensUsed": 50,
                "_header": {"workspaceId": "workspace-task"},
            },
        }, metadata=metadata)
        self.flush("cursor", cursor_db=db)
        self.assertEqual(len(self.entries()), 1)

    def test_malformed_composer_data_vetoes_valid_store(self):
        valid = self.tmp / "cursor-valid.db"
        malformed = self.tmp / "cursor-malformed.db"

        def data():
            return {
                "contextTokensUsed": 100,
                "workspaceIdentifier": {
                    "id": "workspace-malformed",
                    "uri": {"fsPath": str(self.worktree)},
                },
            }

        self.make_cursor_db(valid, {"composer-shared": data()})
        self.make_cursor_db(malformed, {"composer-shared": data()})
        con = sqlite3.connect(malformed)
        con.execute("""
            UPDATE cursorDiskKV SET value = ?
            WHERE key = 'composerData:composer-shared'
        """, ("{not-json",))
        con.commit()
        con.close()

        self.assertEqual(len(list(cursor_reader.read_cursor(
            valid, self.worktree))), 1)
        self.assertEqual(list(cursor_reader.read_cursor_databases(
            [valid, malformed], self.worktree)), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
