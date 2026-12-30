#!/usr/bin/env python3
"""Fixture tests for MetricsVSCodeTest."""

import json
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mds_metrics
import metrics_core as core
import metrics_paths as paths
import metrics_state as state_mod
from ade import vscode as vscode_reader
import metrics_commands as commands

from metrics_test_base import MetricsTestBase

class MetricsVSCodeTest(MetricsTestBase):
    def test_vscode_accounting_ids_require_full_sha256(self):
        valid = "accounting:" + "a" * 64
        invalid = (
            "accounting:test",
            "accounting:" + "a" * 63,
            "accounting:" + "a" * 65,
            "accounting:" + "g" * 64,
            "accounting:" + "a" * 64 + ":extra",
        )

        def entry(message):
            return core.make_entry(
                source="vscode", task="task-x", session="sdk",
                message=message, agent="agent", model="model",
                provider="provider",
                tokens={field: 1 for field in core.TOKEN_FIELDS},
                ts="2026-12-29T10:00:00Z")

        ledger = {}
        rows = {}
        for index, message in enumerate([*invalid, valid]):
            item = entry(message)
            ledger[str(index)] = vscode_reader._vscode_ledger_record(
                item, message, self.task_dir, self.worktree, "pending")
            rows[message] = [(self.task_dir / "metrics.jsonl", item)]

        # Ledger indexes, existing-row recovery, and pending recovery all use
        # the same full-digest rule; a prefix alone is not an identity.
        self.assertEqual(vscode_reader._vscode_accounting_index(ledger), {valid})
        recovered = {}
        index = vscode_reader._vscode_recover_existing_rows(recovered, rows)
        self.assertEqual(index, {valid})
        self.assertEqual(len(recovered), 1)
        self.assertEqual(next(iter(recovered.values()))["accounting"], valid)
        for index, message in enumerate(invalid):
            with self.subTest(message=message):
                self.assertIsNone(vscode_reader._vscode_pending_entry(
                    ledger[str(index)]))
        self.assertIsNotNone(vscode_reader._vscode_pending_entry(
            ledger[str(len(invalid))]))

    def test_vscode_accounting_recovery_propagates_read_failures(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest import mock

        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text("{}\n")
        with mock.patch.object(Path, "read_bytes",
                               side_effect=OSError("synthetic recovery read")):
            with self.assertRaises(core.StateFileError):
                vscode_reader._vscode_existing_accounting_rows([metrics])
            errors = StringIO()
            with redirect_stderr(errors):
                rc = mds_metrics.main([
                    "flush", "--source", "vscode",
                    "--task", str(self.task_dir),
                    "--worktree", str(self.worktree),
                    "--state-file", str(self.state_dir / "state.json"),
                    "--vscode-sessions", str(self.tmp / "empty-sessions"),
                    "--copilot-session-state", str(self.tmp / "empty-events"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("cannot read JSONL", errors.getvalue())

    def test_vscode_checkpoint_only_then_exact_event(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(event_id="late-event",
                                            sdk="sdk-late")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-late", "modelCall": model_call},
        ], cwd=self.worktree, sdk="sdk-late")
        checkpoint = self.vscode_checkpoint(model_call)
        self.make_vscode_events(events, "log-late", [checkpoint])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])
        exact = self.vscode_accounting_record(
            model_call, "2026-12-29T10:02:00Z")
        self.make_vscode_events(events, "log-late", [checkpoint, exact])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.entries()[0]["vscode_enrichment"], "usage_record")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_companion_index_skips_damaged_records(self):
        model_call = self.vscode_model_call()
        valid = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        valid_bytes = json.dumps(valid).encode("utf-8")
        # A replacement decoder would turn the invalid byte into a valid JSON
        # string and could incorrectly index this as a second copy.
        invalid_copy = valid_bytes[:-1] + b',"damaged":"\xff"}'
        path = self.tmp / "events" / "log" / "events.jsonl"
        path.parent.mkdir(parents=True)
        path.write_bytes(valid_bytes + b"\n" + invalid_copy + b"\n" +
                         b"[]\nnull\n\"text\"\n42\n\xff\n")
        index = vscode_reader._vscode_companion_index(self.tmp / "events")
        entries = index["by_service"].get(model_call["serviceRequestId"], [])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["record"], valid)

    def test_vscode_companion_nested_shapes_do_not_break_exact_match(self):
        sessions = self.tmp / "vscode-nested-companion-sessions"
        events = self.tmp / "vscode-nested-companion-state"
        model_call = self.vscode_model_call()
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-nested", "modelCall": model_call}],
            cwd=self.worktree, sdk="sdk-1")
        valid = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        malformed = [
            {"type": "session.usage_record", "data": []},
            {"type": "session.usage_record", "data": {"usage": []}},
            {"type": "session.usage_record", "data": {"usage": {
                "accounting": [], "serviceRequestId": "service-1",
            }}},
            {"type": "session.usage_record", "data": {"usage": {
                "accounting": {"sourceSessionId": [], "sequence": 1,
                               "usageId": "usage-event-1"},
                "serviceRequestId": "service-1",
            }}},
        ]
        self.make_vscode_events(events, "log-nested", [valid, *malformed])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_concurrent_flushes_share_one_ledger_claim(self):
        import os
        import subprocess
        import sys
        import time

        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        self.make_vscode_exact_fixture(sessions, events)
        other_task = self.task_dir.parent / "task-y"
        other_task.mkdir()
        state_file = self.state_dir / "state.json"
        marker = self.tmp / "first-load-ready"
        script = self.tmp / "concurrent_flush.py"
        script.write_text(
            "import os, sys, time\n"
            f"sys.path.insert(0, {str(Path(mds_metrics.__file__).parent)!r})\n"
            "import mds_metrics\n"
            "from ade import vscode as vscode_reader\n"
            "import metrics_commands as commands\n"
            "real_read_vscode = vscode_reader.read_vscode\n"
            "def slow_read_vscode(*args):\n"
            "    rows = list(real_read_vscode(*args))\n"
            "    marker = os.environ.get('MDS_TEST_MARKER')\n"
            "    if marker:\n"
            "        open(marker, 'w').close()\n"
            "    time.sleep(float(os.environ.get('MDS_TEST_SLEEP', '0')))\n"
            "    yield from rows\n"
            "commands.read_vscode = slow_read_vscode\n"
            "raise SystemExit(mds_metrics.main(sys.argv[1:]))\n")
        common = [
            "flush", "--source", "vscode", "--worktree", str(self.worktree),
            "--state-file", str(state_file),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ]

        def launch(task, sleep, with_marker=False):
            env = dict(os.environ, MDS_TEST_SLEEP=str(sleep))
            if with_marker:
                env["MDS_TEST_MARKER"] = str(marker)
            return subprocess.Popen(
                [sys.executable, str(script), *common, "--task", str(task)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True)

        processes = []
        try:
            first = launch(self.task_dir, 1, with_marker=True)
            processes.append(first)
            deadline = time.time() + 10
            while not marker.exists() and time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(marker.exists(), "first flush did not load state")
            processes.append(launch(other_task, 0))
            for process in processes:
                stdout, stderr = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 0, stdout + stderr)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.communicate()

        rows = self.read_task(self.task_dir) + self.read_task(other_task)
        self.assertEqual(len(rows), 1)

    def test_vscode_conflicting_replicated_workspace_is_skipped(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-replica", "modelCall": model_call},
        ], cwd=None, sdk="source-session")
        first = self.make_vscode_events(events, "log-a", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z", cost=1),
        ])
        second = self.make_vscode_events(events, "log-b", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z", cost=2),
        ])
        (first.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        (second.parent / "workspace.yaml").write_text("cwd: /elsewhere\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_context_change_prevents_retroactive_attribution(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-context", "modelCall": model_call},
        ], cwd=None, sdk="source-session")
        path = self.make_vscode_events(events, "actual-log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
            {"type": "session.resume", "timestamp": "2026-12-29T11:00:00Z",
             "data": {"cwd": "/elsewhere"}},
        ])
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_crash_after_append_recovers_without_cross_task_duplicate(self):
        from unittest import mock
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        self.make_vscode_exact_fixture(sessions, events)
        state_file = self.state_dir / "state.json"
        real_save = state_mod.save_state
        calls = {"count": 0}

        def fail_final_save(path, state):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("simulated crash after metrics append")
            return real_save(path, state)

        with mock.patch.object(commands, "save_state",
                               side_effect=fail_final_save):
            with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)
        state = json.loads(state_file.read_text())
        self.assertEqual(
            {record["status"] for record in
             state["vscode"]["ledger"].values()}, {"pending"})

        other_task = self.task_dir.parent / "task-y"
        other_task.mkdir()
        rc = mds_metrics.main([
            "flush", "--source", "vscode", "--task", str(other_task),
            "--worktree", str(self.worktree), "--state-file", str(state_file),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(self.read_task(other_task), [])
        self.assertEqual(len(self.entries()), 1)
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_crash_before_append_recovers_stored_entry(self):
        from unittest import mock
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        self.make_vscode_exact_fixture(sessions, events)
        with mock.patch.object(commands, "_append_jsonl",
                               side_effect=RuntimeError("simulated crash")):
            with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
        self.assertEqual(self.entries(), [])
        state_file = self.state_dir / "state.json"
        state = json.loads(state_file.read_text())
        self.assertEqual(
            {record["status"] for record in
             state["vscode"]["ledger"].values()}, {"pending"})

        other_task = self.task_dir.parent / "task-y"
        other_task.mkdir()
        rc = mds_metrics.main([
            "flush", "--source", "vscode", "--task", str(other_task),
            "--worktree", str(self.worktree), "--state-file", str(state_file),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(self.read_task(other_task), [])
        self.assertEqual(self.entries(), [])

        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)
        state = json.loads(state_file.read_text())
        self.assertEqual(
            {record["status"] for record in
             state["vscode"]["ledger"].values()}, {"committed"})

    def test_vscode_cross_source_group_remains_pending(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="native-source")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-cross", "modelCall": model_call},
        ], cwd=self.worktree, sdk="native-source")
        self.make_vscode_events(events, "log-cross", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z", source="other-source"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_disjoint_agent_workspace_is_skipped(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-agent", "modelCall": model_call}],
            cwd=None, sdk="source-session", metadata_turn_id=True,
            extra_metadata=[
                {"key": "copilot.worktree.path",
                 "value": "file://" + str(self.worktree)},
                {"key": "agentHost.chatWorkingDirectories",
                 "value": "file:///elsewhere"},
            ])
        self.make_vscode_events(events, "log-agent", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_disjoint_working_agent_workspace_is_skipped(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-working-agent", "modelCall": model_call}],
            cwd=None, sdk="source-session", metadata_turn_id=True,
            extra_metadata=[
                {"key": "copilot.workingDirectory",
                 "value": "file://" + str(self.worktree)},
                {"key": "agentHost.chatWorkingDirectories",
                 "value": "file:///elsewhere"},
            ])
        self.make_vscode_events(events, "log-working-agent", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_entry_schema_rejects_bool_coercion(self):
        import copy

        db = self.tmp / "vscode-schema.db"
        model_call = self.vscode_model_call()
        self.make_vscode_db(
            db, [{"turn_id": "turn-schema", "modelCall": model_call}],
            cwd=self.worktree)
        native = vscode_reader._vscode_read_database(db)[0]
        accounting = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        triple = ("sdk-1", 1, "usage-event-1")

        def emit(native_record, event_record):
            return vscode_reader._vscode_entry(
                {"record": native_record}, triple, [{"record": event_record}])

        valid = emit(copy.deepcopy(native), copy.deepcopy(accounting))
        self.assertIsNotNone(valid)
        self.assertTrue(vscode_reader._vscode_entry_schema_valid(valid[0]))

        cases = (
            ("reasoning", lambda n, a: a["data"]["usage"].update(
                {"reasoningTokens": True})),
            ("duration", lambda n, a: a["data"]["usage"].update(
                {"duration": True})),
            ("ttft", lambda n, a: a["data"]["usage"].update(
                {"timeToFirstTokenMs": True})),
            ("status", lambda n, a: a["data"]["usage"].update(
                {"finishReason": True})),
            ("provider", lambda n, a: a["data"]["usage"].update(
                {"provider": {"id": False}})),
            ("agent", lambda n, a: a.update({"agentId": False})),
            ("turn", lambda n, a: n.update({"turn_id": True})),
            ("turn-int", lambda n, a: n.update({"turn_id": 1})),
            ("turn-float", lambda n, a: n.update({"turn_id": 1.0})),
        )
        for name, mutate in cases:
            with self.subTest(field=name):
                native_record = copy.deepcopy(native)
                event_record = copy.deepcopy(accounting)
                mutate(native_record, event_record)
                self.assertIsNone(emit(native_record, event_record))

    def test_vscode_exact_accounting_dedup_and_field_mapping(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call()
        aggregate = {
            "inputTokens": 900, "outputTokens": 800,
            "cacheReadTokens": 700, "model": "vscode-model",
        }
        row = {"turn_id": "turn-1", "modelCall": model_call,
               "usage": aggregate}
        self.make_vscode_db(sessions / "one" / "session.db", [row],
                            cwd=self.worktree)
        self.make_vscode_db(sessions / "two" / "session.db", [row],
                            cwd=self.worktree)
        first = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00.123Z", cost=1)
        second = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00.123Z", cost=2)
        self.make_vscode_events(events, "log-a", [first])
        self.make_vscode_events(events, "log-b", [second])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["source"], "vscode")
        self.assertEqual(entry["session"], "sdk-1")
        self.assertEqual(entry["message"], "accounting:" + vscode_reader._vscode_hash([
            "sdk-1", 1, "usage-event-1"]))
        self.assertEqual(entry["tokens"], {
            "input": 100, "output": 20, "cache_read": 30, "cache_write": 40,
        })
        self.assertEqual(entry["reasoning_tokens"], 5)
        self.assertEqual(entry["duration_ms"], 1200)
        self.assertEqual(entry["ttft_ms"], 56.7)
        self.assertEqual(entry["agent"], "agent-native")
        self.assertEqual(entry["status"], "stop")
        self.assertEqual(entry["ts"], "2026-12-29T10:00:00Z")
        self.assertEqual(entry["vscode_enrichment"], "usage_record")
        self.assertEqual(entry["native_turn_id"], "turn-1")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_exact_matching_is_type_preserving(self):
        cases = []
        for field in ("inputTokens", "outputTokens", "cacheReadTokens"):
            cases.extend((
                (field, 1, True),
                (field, True, 1),
                (field, True, True),
            ))
        cases.extend((
            ("model", 1, True),
            ("model", True, 1),
            ("model", "vscode-model", True),
        ))
        for index, (field, native_value, companion_value) in enumerate(cases):
            with self.subTest(field=field, native=native_value,
                              companion=companion_value):
                sessions = self.tmp / f"vscode-typed-{index}-sessions"
                events = self.tmp / f"vscode-typed-{index}-events"
                model_call = self.vscode_model_call(
                    event_id=f"event-{index}", service_id=f"service-{index}",
                    sdk=f"sdk-{index}")
                model_call[field] = native_value
                self.make_vscode_db(
                    sessions / "one" / "session.db",
                    [{"turn_id": f"turn-{index}", "modelCall": model_call}],
                    cwd=self.worktree, sdk=model_call["sdkSessionId"])
                accounting = self.vscode_accounting_record(
                    model_call, "2026-12-29T10:00:00Z",
                    values={field: companion_value})
                self.make_vscode_events(events, "log", [accounting])
                # True == 1 in Python must not make native and companion JSON
                # values exact matches. Boolean-only matches also fail the
                # emitted numeric schema instead of being coerced to integers.
                self.assertEqual(list(vscode_reader.read_vscode(
                    sessions, events, self.worktree)), [])

    def test_vscode_exact_turn_provider_infers_missing_sdk(self):
        sessions = self.tmp / "vscode-exact-provider-sessions"
        events = self.tmp / "vscode-exact-provider-state"
        model_call = self.vscode_model_call(sdk="sdk-exact")
        accounting = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        model_call.pop("sdkSessionId")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-exact", "modelCall": model_call}],
            cwd=None, sdk=None, metadata_turn_id=True, extra_metadata=[
                {"key": "defaultChatProviderData",
                 "value": json.dumps({"sdkSessionId": "sdk-exact"}),
                 "turn_id": "turn-exact"},
                {"key": "copilot.worktree.path",
                 "value": "file://" + quote(str(self.worktree), safe="/"),
                 "turn_id": "turn-exact"},
            ])
        self.make_vscode_events(events, "log-exact", [accounting])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.entries()[0]["session"], "sdk-exact")

    def test_vscode_failed_recovery_does_not_register_task(self):
        from unittest import mock

        with mock.patch.object(
                commands, "_vscode_metrics_files",
                side_effect=core.StateFileError("incomplete discovery")), \
                mock.patch.object(commands, "_vscode_register_task") as register:
            rc = self.flush(
                "vscode", vscode_sessions=self.tmp / "empty-sessions",
                copilot_session_state=self.tmp / "empty-events")
        self.assertEqual(rc, 1)
        register.assert_not_called()
        self.assertFalse(vscode_reader._vscode_task_registry_path(
            self.state_dir / "state.json").exists())

    def test_vscode_hardlinked_state_alias_is_rejected(self):
        import os

        state_file = self.state_dir / "shared.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("{}")
        alias = self.state_dir / "hardlink.json"
        os.link(state_file, alias)
        rc = mds_metrics.main([
            "flush", "--source", "vscode", "--task", str(self.task_dir),
            "--worktree", str(self.worktree), "--state-file", str(alias),
            "--vscode-sessions", str(self.tmp / "empty-sessions"),
            "--copilot-session-state", str(self.tmp / "empty-events"),
        ])
        self.assertEqual(rc, 1)
        self.assertEqual(self.entries(), [])

    def test_vscode_invalid_utf8_usage_is_skipped(self):
        db = self.tmp / "vscode-invalid-utf8.db"
        model_call = self.vscode_model_call()
        self.make_vscode_db(
            db, [{"turn_id": "turn-utf8", "modelCall": model_call}],
            cwd=self.worktree)
        con = sqlite3.connect(db)
        raw = con.execute(
            "SELECT usage FROM turn_usage").fetchone()[0].encode("utf-8")
        # The JSON would be valid with replacement decoding, but strict UTF-8
        # decoding must reject the whole native row rather than emit a guess.
        raw = raw[:-1] + b',"damaged":"\xff"}'
        con.execute("UPDATE turn_usage SET usage = ?",
                    (sqlite3.Binary(raw),))
        con.commit()
        con.close()
        self.assertEqual(vscode_reader._vscode_read_database(db), [])

    def test_vscode_invalid_workspace_metadata_blocks_fallback(self):
        invalid_values = (
            "not-a-valid-path",
            json.dumps(["file:///valid/path", "not-a-valid-path"]),
            json.dumps([]),
        )
        for index, value in enumerate(invalid_values):
            with self.subTest(value=value):
                sessions = self.tmp / f"invalid-workspace-{index}-sessions"
                events = self.tmp / f"invalid-workspace-{index}-state"
                model_call = self.vscode_model_call(sdk="source-session")
                self.make_vscode_db(
                    sessions / "one" / "session.db",
                    [{"turn_id": "turn-invalid", "modelCall": model_call}],
                    cwd=None, sdk=None, metadata_turn_id=True,
                    extra_metadata=[{
                        "key": "copilot.worktree.path", "value": value,
                        "turn_id": "turn-invalid",
                    }])
                path = self.make_vscode_events(events, "log", [
                    self.vscode_accounting_record(
                        model_call, "2026-12-29T10:00:00Z"),
                ])
                (path.parent / "workspace.yaml").write_text(
                    f"cwd: {self.worktree}\n")
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
                self.assertEqual(self.entries(), [])

    def test_vscode_legacy_unscoped_workspace_remains_supported(self):
        sessions = self.tmp / "vscode-legacy-workspace-sessions"
        events = self.tmp / "vscode-legacy-workspace-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-legacy", "modelCall": model_call}],
            cwd=self.worktree, sdk="source-session", metadata_turn_id=False)
        self.make_vscode_events(events, "log-legacy", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_malformed_legacy_provider_is_ambiguous(self):
        sessions = self.tmp / "vscode-legacy-provider-sessions"
        events = self.tmp / "vscode-legacy-provider-state"
        model_call = self.vscode_model_call(sdk="source-session")
        db = self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-legacy-provider", "modelCall": model_call}],
            cwd=None, sdk=None, metadata_turn_id=False, extra_metadata=[
                {"key": "defaultChatProviderData",
                 "value": sqlite3.Binary(b"\xff")},
                {"key": "copilot.workingDirectory",
                 "value": "file://" + quote(str(self.worktree), safe="/")},
            ])
        records = vscode_reader._vscode_read_database(db)
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]["workspace_ambiguous"])
        self.assertFalse(any(records[0]["workspace_paths"].values()))
        self.make_vscode_events(events, "log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        # A companion workspace.yaml must not turn this malformed legacy
        # provider row into an attributed, unambiguous result.
        path = events / "log" / "events.jsonl"
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(self.entries(), [])

    def test_vscode_missing_or_empty_state_recovers_existing_rows(self):
        for mode in ("missing", "empty"):
            with self.subTest(mode=mode):
                sessions = self.tmp / f"vscode-{mode}-sessions"
                events = self.tmp / f"copilot-{mode}-state"
                self.make_vscode_exact_fixture(sessions, events, suffix=mode)
                task_root = self.tmp / mode / "tasks"
                task_dir = task_root / "task-x"
                other_task = task_root / "task-y"
                task_dir.mkdir(parents=True)
                other_task.mkdir()
                state_file = self.state_dir / f"{mode}.json"
                argv = [
                    "flush", "--source", "vscode", "--task", str(task_dir),
                    "--worktree", str(self.worktree),
                    "--state-file", str(state_file),
                    "--vscode-sessions", str(sessions),
                    "--copilot-session-state", str(events),
                ]
                self.assertEqual(mds_metrics.main(argv), 0)
                self.assertEqual(len(self.read_task(task_dir)), 1)
                if mode == "missing":
                    state_file.unlink()
                else:
                    state_file.write_text("{}")
                argv[argv.index(str(task_dir))] = str(other_task)
                self.assertEqual(mds_metrics.main(argv), 0)
                self.assertEqual(self.read_task(other_task), [])
                self.assertEqual(len(self.read_task(task_dir)), 1)

    def test_vscode_missing_registry_recovers_with_nonempty_ledger(self):
        sessions = self.tmp / "vscode-nonempty-registry-sessions"
        events = self.tmp / "vscode-nonempty-registry-state"
        self.make_vscode_exact_fixture(sessions, events)
        task_a = self.tmp / "registry-a" / "tasks" / "task-a"
        task_b = self.tmp / "registry-b" / "tasks" / "task-b"
        task_a.mkdir(parents=True)
        task_b.mkdir(parents=True)
        state_file = self.state_dir / "nonempty.json"
        common = [
            "flush", "--source", "vscode", "--worktree", str(self.worktree),
            "--state-file", str(state_file),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ]
        self.assertEqual(mds_metrics.main(
            [*common, "--task", str(task_a)]), 0)
        self.assertEqual(len(self.read_task(task_a)), 1)
        # Keep an unrelated ledger entry: recovery must not be gated on the
        # ledger being empty, and the registry alone is insufficient here.
        state = json.loads(state_file.read_text())
        state["vscode"]["ledger"] = {
            "unrelated": {"accounting": "accounting:" + "0" * 64,
                          "status": "committed"},
        }
        state_file.write_text(json.dumps(state))
        vscode_reader._vscode_task_registry_path(state_file).unlink()
        self.assertEqual(mds_metrics.main(
            [*common, "--task", str(task_b)]), 0)
        self.assertEqual(self.read_task(task_b), [])
        self.assertEqual(len(self.read_task(task_a)), 1)

    def test_vscode_missing_sdk_does_not_use_other_turn_provider(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="sdk-a")
        accounting = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        model_call.pop("sdkSessionId")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-native", "modelCall": model_call}],
            cwd=self.worktree, sdk=None, metadata_turn_id=True,
            extra_metadata=[
                {"key": "defaultChatProviderData",
                 "value": json.dumps({"sdkSessionId": "sdk-a"}),
                 "turn_id": "turn-other"},
            ])
        path = self.make_vscode_events(events, "log", [accounting])
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_missing_sdk_ignores_unscoped_provider_metadata(self):
        for metadata_turn_id in (False, True):
            with self.subTest(metadata_turn_id=metadata_turn_id):
                sessions = self.tmp / f"unscoped-{metadata_turn_id}-sessions"
                events = self.tmp / f"unscoped-{metadata_turn_id}-state"
                model_call = self.vscode_model_call(sdk="sdk-wrong")
                accounting = self.vscode_accounting_record(
                    model_call, "2026-12-29T10:00:00Z")
                model_call.pop("sdkSessionId")
                self.make_vscode_db(
                    sessions / "one" / "session.db",
                    [{"turn_id": "turn-native", "modelCall": model_call}],
                    cwd=self.worktree, sdk=None,
                    metadata_turn_id=metadata_turn_id,
                    extra_metadata=[{
                        "key": "defaultChatProviderData",
                        "value": json.dumps({"sdkSessionId": "sdk-wrong"}),
                        "turn_id": None,
                    }])
                path = self.make_vscode_events(events, "log", [accounting])
                (path.parent / "workspace.yaml").write_text(
                    f"cwd: {self.worktree}\n")
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
                self.assertEqual(self.entries(), [])

    def test_vscode_missing_state_recovers_across_task_parents(self):
        for mode in ("missing", "empty", "missing-no-registry"):
            with self.subTest(mode=mode):
                sessions = self.tmp / f"vscode-{mode}-sessions"
                events = self.tmp / f"copilot-{mode}-state"
                self.make_vscode_exact_fixture(sessions, events, suffix=mode)
                task_a = self.tmp / mode / "a" / "tasks" / "task-a"
                task_b = self.tmp / mode / "b" / "tasks" / "task-b"
                task_a.mkdir(parents=True)
                task_b.mkdir(parents=True)
                state_file = self.state_dir / f"shared-{mode}.json"
                argv = [
                    "flush", "--source", "vscode", "--worktree",
                    str(self.worktree), "--state-file", str(state_file),
                    "--vscode-sessions", str(sessions),
                    "--copilot-session-state", str(events),
                ]
                self.assertEqual(mds_metrics.main(
                    [*argv, "--task", str(task_a)]), 0)
                self.assertEqual(len(self.read_task(task_a)), 1)
                if mode == "missing":
                    state_file.unlink()
                elif mode == "empty":
                    state_file.write_text("{}")
                else:
                    state_file.unlink()
                    vscode_reader._vscode_task_registry_path(
                        state_file).unlink()
                self.assertEqual(mds_metrics.main(
                    [*argv, "--task", str(task_b)]), 0)
                self.assertEqual(self.read_task(task_b), [])
                self.assertEqual(len(self.read_task(task_a)), 1)

    def test_vscode_mixed_anchor_event_ids_do_not_collapse_end_to_end(self):
        sessions = self.tmp / "vscode-mixed-anchor-sessions"
        events = self.tmp / "vscode-mixed-anchor-state"
        model_call = self.vscode_model_call(
            event_id="event-mixed-anchor", service_id="service-mixed-anchor",
            sdk="sdk-mixed-anchor")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-anchor", "modelCall": model_call,
              "anchor_event": 1}],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_db(
            sessions / "two" / "session.db",
            [{"turn_id": "turn-anchor", "modelCall": model_call,
              "anchor_event": "1"}],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_events(events, "log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(self.entries(), [])

    def test_vscode_mixed_missing_and_present_anchors_are_allowed(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call()
        row = {"turn_id": "turn-mixed", "modelCall": model_call,
               "anchor_event": None}
        self.make_vscode_db(sessions / "one" / "session.db", [row],
                            cwd=self.worktree)
        row["anchor_event"] = "anchor-present"
        self.make_vscode_db(sessions / "two" / "session.db", [row],
                            cwd=self.worktree)
        self.make_vscode_events(events, "log-mixed", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)

    def test_vscode_mixed_native_turn_ids_do_not_collapse_end_to_end(self):
        sessions = self.tmp / "vscode-mixed-native-sessions"
        events = self.tmp / "vscode-mixed-native-state"
        model_call = self.vscode_model_call(
            event_id="event-mixed-native", service_id="service-mixed-native",
            sdk="sdk-mixed-native")
        string_row = {
            "turn_id": "1", "modelCall": model_call,
            "anchor_event": "anchor-shared",
        }
        integer_row = {
            "turn_id": 1, "modelCall": model_call,
            "anchor_event": "anchor-shared",
        }
        # Keep the string-ID database first so the old display collapsing
        # would choose a schema-valid representative and emit a row.
        self.make_vscode_db(
            sessions / "one" / "session.db", [string_row],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_db(
            sessions / "two" / "session.db", [integer_row],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_events(events, "log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(self.entries(), [])

    def test_vscode_multi_sdk_metadata_conflict_cannot_use_fallback(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        first = self.vscode_model_call(
            event_id="event-a", service_id="service-a", sdk="sdk-a")
        second = self.vscode_model_call(
            event_id="event-b", service_id="service-b", sdk="sdk-b")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-a", "modelCall": first},
             {"turn_id": "turn-b", "modelCall": second}],
            cwd=None, sdk=None, metadata_turn_id=True,
            extra_metadata=[
                {"key": "copilot.worktree.path",
                 "value": "file://" + quote(str(self.worktree), safe="/")},
                {"key": "agentHost.chatWorkingDirectories",
                 "value": "file:///elsewhere"},
            ])
        for name, model_call in (("log-a", first), ("log-b", second)):
            path = self.make_vscode_events(events, name, [
                self.vscode_accounting_record(
                    model_call, "2026-12-29T10:00:00Z"),
            ])
            (path.parent / "workspace.yaml").write_text(
                f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_non_cost_accounting_conflict_is_skipped(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call()
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-1", "modelCall": model_call},
        ], cwd=self.worktree)
        first = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        second = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z",
            values={"outputTokens": 21})
        self.make_vscode_events(events, "log-a", [first])
        self.make_vscode_events(events, "log-b", [second])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_oversized_integer_is_not_emitted(self):
        sessions = self.tmp / "vscode-oversized-sessions"
        events = self.tmp / "vscode-oversized-events"
        model_call = self.vscode_model_call(
            event_id="event-oversized", service_id="service-oversized",
            sdk="sdk-oversized", input_tokens=10 ** 309)
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-oversized", "modelCall": model_call}],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_events(events, "log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])

        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(self.entries(), [])

    def test_vscode_partial_append_is_separated_and_recovered(self):
        from unittest import mock

        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        self.make_vscode_exact_fixture(sessions, events)
        partial = {}

        def partial_append(path, entries):
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(entries[0], separators=(",", ":"))
            partial["text"] = payload[:len(payload) // 2]
            with path.open("a") as fh:
                fh.write(partial["text"])
            raise RuntimeError("simulated partial append")

        with mock.patch.object(commands, "_append_jsonl",
                               side_effect=partial_append):
            with self.assertRaisesRegex(RuntimeError, "simulated partial"):
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
        metrics = self.task_dir / "metrics.jsonl"
        self.assertIn(partial["text"], metrics.read_text())

        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        rows = []
        for line in metrics.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "vscode")
        self.assertIn(partial["text"], metrics.read_text())

    def test_vscode_pending_entry_rejects_raw_schema_type_damage(self):
        import copy

        valid = core.make_entry(
            source="vscode", task="task-x", session="sdk",
            message="accounting:" + "a" * 64, agent="agent",
            model="model", provider="provider",
            tokens={field: 1 for field in core.TOKEN_FIELDS},
            ts="2026-12-29T10:00:00Z")
        valid["native_turn_id"] = "turn-1"
        record = vscode_reader._vscode_ledger_record(
            valid, valid["message"], self.task_dir, self.worktree, "pending")
        self.assertIsNotNone(vscode_reader._vscode_pending_entry(record))

        cases = (
            ("native-turn-bool", "native_turn_id", True),
            ("native-turn-int", "native_turn_id", 1),
            ("native-turn-float", "native_turn_id", 1.0),
            ("agent-bool", "agent", False),
            ("model-int", "model", 1),
            ("provider-list", "provider", []),
        )
        for name, field, value in cases:
            with self.subTest(field=name):
                entry = copy.deepcopy(valid)
                entry[field] = value
                record = vscode_reader._vscode_ledger_record(
                    entry, entry["message"], self.task_dir, self.worktree,
                    "pending")
                self.assertIsNone(vscode_reader._vscode_pending_entry(record))

    def test_vscode_pending_recovery_rejects_normalized_type_damage(self):
        entry = core.make_entry(
            source="vscode", task="task-x", session="sdk",
            message="accounting:" + "b" * 64, agent="agent",
            model="model", provider="provider",
            tokens={field: 1 for field in core.TOKEN_FIELDS},
            ts="2026-12-29T10:00:00Z")
        # Normalization used to turn this boolean into the string "False",
        # making an invalid pending row look schema-valid during recovery.
        entry["agent"] = False
        record = vscode_reader._vscode_ledger_record(
            entry, entry["message"], self.task_dir, self.worktree, "pending")
        state_file = self.state_dir / "state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({
            "vscode": {"ledger": {"native:invalid-agent": record}},
        }))
        sessions = self.tmp / "empty-pending-sessions"
        events = self.tmp / "empty-pending-events"
        sessions.mkdir()
        events.mkdir()

        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(self.entries(), [])

    def test_vscode_persistent_ledger_prevents_cross_task_duplicate(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call()
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-ledger", "modelCall": model_call},
        ], cwd=self.worktree)
        self.make_vscode_events(events, "log-ledger", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        other_task = self.task_dir.parent / "task-y"
        other_task.mkdir()
        rc = mds_metrics.main([
            "flush", "--source", "vscode", "--task", str(other_task),
            "--worktree", str(self.worktree),
            "--state-file", str(self.state_dir / "state.json"),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(self.read_task(other_task), [])
        self.assertEqual(len(self.entries()), 1)
        state = json.loads((self.state_dir / "state.json").read_text())
        self.assertEqual(len(state["vscode"]["ledger"]), 1)

    def test_vscode_recovery_reserves_accounting_with_existing_native_key(self):
        entry = {
            "source": "vscode", "session": "sdk", "task": "task-x",
            "message": "accounting:" + "a" * 64, "tokens": {},
        }
        native_key = "recovered:" + vscode_reader._vscode_hash([
            entry["session"], entry["message"]])
        ledger = {native_key: {"status": "committed"}}
        rows = {entry["message"]: [(self.task_dir / "metrics.jsonl", entry)]}
        index = vscode_reader._vscode_recover_existing_rows(ledger, rows)
        self.assertIn(entry["message"], index)
        self.assertEqual(len(ledger), 1)

    def test_vscode_root_recovery_fails_without_scanning_root(self):
        from unittest import mock

        with mock.patch.object(vscode_reader, "_vscode_registered_metrics_files",
                               return_value=[]), \
                mock.patch.object(Path, "glob", return_value=[]), \
                mock.patch.object(os, "walk") as walk:
            with self.assertRaises(core.StateFileError):
                vscode_reader._vscode_metrics_files(
                    Path("/task"), Path("/worktree"), Path("/workspace"),
                    Path("/state/state.json"), recover_all=True)
            walk.assert_not_called()

    def test_vscode_sequence_collision_uses_usage_id(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        first = self.vscode_model_call(event_id="event-a", service_id="service-a")
        second = self.vscode_model_call(event_id="event-b", service_id="service-b")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-a", "modelCall": first},
            {"turn_id": "turn-b", "modelCall": second},
        ], cwd=self.worktree)
        self.make_vscode_events(events, "log-a", [
            self.vscode_accounting_record(
                first, "2026-12-29T10:00:00Z", sequence=6,
                usage_id="usage-a"),
            self.vscode_accounting_record(
                second, "2026-12-29T10:01:00Z", sequence=6,
                usage_id="usage-b"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        entries = self.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(len({entry["message"] for entry in entries}), 2)
        self.assertEqual({entry["native_turn_id"] for entry in entries},
                         {"turn-a", "turn-b"})

    def test_vscode_sqlite_turn_metadata_types_do_not_authorize_exact_paths(self):
        db = self.tmp / "vscode-typed-metadata.db"
        model_call = self.vscode_model_call(sdk="sdk-typed-metadata")
        self.make_vscode_db(
            db, [{"turn_id": 1, "modelCall": model_call}], cwd=None,
            sdk="sdk-typed-metadata", metadata_turn_id=True,
            extra_metadata=[{
                "key": "copilot.worktree.path",
                "value": "file://" + str(self.worktree),
                "turn_id": 1.0,
            }])
        records = vscode_reader._vscode_read_database(db)
        self.assertEqual(len(records), 1)
        self.assertFalse(any(records[0]["workspace_paths"].values()))

        # The same type collision must not infer a missing SDK from metadata.
        provider_db = self.tmp / "vscode-typed-provider.db"
        provider_call = self.vscode_model_call(sdk="sdk-provider")
        provider_call.pop("sdkSessionId")
        self.make_vscode_db(
            provider_db, [{"turn_id": 1, "modelCall": provider_call}],
            cwd=None, sdk=None, metadata_turn_id=True, extra_metadata=[{
                "key": "defaultChatProviderData",
                "value": json.dumps({"sdkSessionId": "sdk-provider"}),
                "turn_id": 1.0,
            }])
        self.assertEqual(vscode_reader._vscode_read_database(provider_db), [])

    def test_vscode_symlink_state_alias_shares_one_ledger(self):
        import os

        sessions = self.tmp / "vscode-symlink-sessions"
        events = self.tmp / "vscode-symlink-state"
        self.make_vscode_exact_fixture(sessions, events)
        state_file = self.state_dir / "shared.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        alias = self.state_dir / "alias.json"
        alias.symlink_to(state_file)
        other_worktree, other_task = self.make_other_task()
        common = [
            "flush", "--source", "vscode", "--worktree", str(self.worktree),
            "--vscode-sessions", str(sessions),
            "--copilot-session-state", str(events),
        ]
        self.assertEqual(mds_metrics.main(
            [*common, "--task", str(self.task_dir),
             "--state-file", str(alias)]), 0)
        self.assertEqual(mds_metrics.main(
            [*common, "--task", str(other_task),
             "--worktree", str(other_worktree),
             "--state-file", str(state_file)]), 0)
        self.assertEqual(len(self.read_task(self.task_dir)), 1)
        self.assertEqual(self.read_task(other_task), [])

    def test_vscode_turn_and_anchor_identity_keys_preserve_types(self):
        provider = {
            "key": "defaultChatProviderData",
            "value": json.dumps({"sdkSessionId": "sdk-typed"}),
            "turn_id": True,
        }
        for native_turn, metadata_turn in ((1, True), (True, 1), (1, "1")):
            with self.subTest(native=native_turn, metadata=metadata_turn):
                item = dict(provider, turn_id=metadata_turn)
                self.assertEqual(vscode_reader._vscode_turn_provider_sdks(
                    [item], native_turn), set())

        record = {"turn_id": 1, "sdk": "sdk-typed"}
        for metadata_turn in (True, "1"):
            with self.subTest(workspace_turn=metadata_turn):
                metadata = [{
                    "key": "copilot.worktree.path",
                    "value": "file://" + str(self.worktree),
                    "turn_id": metadata_turn,
                }]
                paths, _ = vscode_reader._vscode_workspace_metadata_for_record(
                    record, metadata, {"sdk-typed"}, has_turn_id=True)
                self.assertFalse(any(paths.values()))

        model_call = self.vscode_model_call()

        def native_record(turn_id, event_id, rid):
            return {
                "sdk": "sdk-group", "service": "service-group",
                "turn_id": turn_id, "anchor": {"event_id": event_id},
                "modelCall": model_call, "db": "db", "rid": rid,
                "workspace_paths": {
                    "worktree": set(), "working": set(), "agent": set(),
                },
                "workspace_ambiguous": False,
            }

        self.assertEqual(vscode_reader._vscode_native_groups([
            native_record(1, "anchor", 1),
            native_record("1", "anchor", 2),
        ]), {})
        self.assertEqual(vscode_reader._vscode_native_groups([
            native_record("turn", 1, 1),
            native_record("turn", "1", 2),
        ]), {})

    def test_vscode_turn_aware_provider_only_blocks_fallback(self):
        sessions = self.tmp / "vscode-provider-only-sessions"
        events = self.tmp / "vscode-provider-only-state"
        model_call = self.vscode_model_call(sdk="source-session")
        # The fixture's default provider row is unscoped (turn_id=NULL).
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-provider", "modelCall": model_call}],
            cwd=None, sdk="source-session", metadata_turn_id=True)
        path = self.make_vscode_events(events, "log-provider", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_turn_aware_unscoped_workspace_is_ambiguous(self):
        sessions = self.tmp / "vscode-null-workspace-sessions"
        events = self.tmp / "vscode-null-workspace-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-null", "modelCall": model_call}],
            cwd=None, sdk="source-session", metadata_turn_id=True,
            extra_metadata=[{
                "key": "copilot.worktree.path",
                "value": "file://" + quote(str(self.worktree), safe="/"),
                "turn_id": None,
            }])
        path = self.make_vscode_events(events, "log-null", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(self.entries(), [])

    def test_vscode_turn_metadata_and_missing_turn_anchor(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        first = self.vscode_model_call(
            event_id="event-one", service_id="service-one", sdk="sdk-turn")
        second = self.vscode_model_call(
            event_id="event-two", service_id="service-two", sdk="sdk-turn")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-one", "modelCall": first, "anchor_event": None},
            {"turn_id": "turn-two", "modelCall": second},
        ], cwd=None, sdk="sdk-turn", metadata_turn_id=True, extra_metadata=[
            {"key": "copilot.worktree.path",
             "value": "file://" + str(self.worktree), "turn_id": "turn-one"},
            {"key": "copilot.worktree.path", "value": "file:///elsewhere",
             "turn_id": "turn-two"},
        ])
        self.make_vscode_events(events, "log-turn", [
            self.vscode_accounting_record(first, "2026-12-29T10:00:00Z"),
            self.vscode_accounting_record(second, "2026-12-29T10:01:00Z"),
        ])
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual([entry["native_turn_id"] for entry in self.entries()],
                         ["turn-one"])

    def test_vscode_turn_workspace_survives_other_sdk_provider(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        first = self.vscode_model_call(
            event_id="event-a", service_id="service-a", sdk="sdk-a")
        second = self.vscode_model_call(
            event_id="event-b", service_id="service-b", sdk="sdk-b")
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-a", "modelCall": first},
             {"turn_id": "turn-b", "modelCall": second}],
            cwd=None, sdk="sdk-a", metadata_turn_id=True,
            extra_metadata=[
                {"key": "copilot.worktree.path",
                 "value": "file://" + quote(str(self.worktree), safe="/"),
                 "turn_id": "turn-b"},
            ])
        path = self.make_vscode_events(events, "log-b", [
            self.vscode_accounting_record(
                second, "2026-12-29T10:00:00Z"),
        ])
        (path.parent / "workspace.yaml").write_text("cwd: /elsewhere\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.entries()[0]["session"], "sdk-b")

    def test_vscode_uppercase_existing_row_prevents_state_loss_duplicate(self):
        sessions = self.tmp / "vscode-uppercase-existing-sessions"
        events = self.tmp / "vscode-uppercase-existing-state"
        self.make_vscode_exact_fixture(sessions, events)
        state_file = self.state_dir / "state.json"
        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        metrics = self.task_dir / "metrics.jsonl"
        rows = [json.loads(line) for line in
                metrics.read_text().splitlines() if line.strip()]
        self.assertEqual(len(rows), 1)
        lowercase = rows[0]["message"]
        uppercase = "accounting:" + lowercase[len("accounting:"):].upper()
        rows[0]["message"] = uppercase
        metrics.write_text(json.dumps(rows[0]) + "\n")

        # Recreate the missing-state reproduction. Recovery must compare the
        # uppercase existing row with the lowercase native emission as one ID.
        state_file.unlink()
        registry = vscode_reader._vscode_task_registry_path(state_file)
        if registry.exists():
            registry.unlink()
        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.entries()[0]["message"], uppercase)

    def test_vscode_uppercase_pending_record_resumes_lowercase(self):
        from unittest import mock

        sessions = self.tmp / "vscode-uppercase-pending-sessions"
        events = self.tmp / "vscode-uppercase-pending-state"
        self.make_vscode_exact_fixture(sessions, events)
        with mock.patch.object(commands, "_append_jsonl",
                               side_effect=RuntimeError("simulated crash")):
            with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                self.flush("vscode", vscode_sessions=sessions,
                           copilot_session_state=events)
        state_file = self.state_dir / "state.json"
        state = json.loads(state_file.read_text())
        pending = [record for record in
                   state["vscode"]["ledger"].values()
                   if record.get("status") == "pending"]
        self.assertEqual(len(pending), 1)
        record = pending[0]
        lowercase = record["accounting"]
        uppercase = "accounting:" + lowercase[len("accounting:"):].upper()
        record["accounting"] = uppercase
        record["message"] = uppercase
        record["entry"]["message"] = uppercase
        state_file.write_text(json.dumps(state))

        self.assertEqual(self.flush(
            "vscode", vscode_sessions=sessions,
            copilot_session_state=events), 0)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["message"], lowercase)
        self.assertEqual(entries[0]["message"], lowercase.lower())

    def test_vscode_workspace_fallback_uses_actual_log_directory(self):
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        model_call = self.vscode_model_call(sdk="source-session")
        self.make_vscode_db(sessions / "one" / "session.db", [
            {"turn_id": "turn-fallback", "modelCall": model_call},
        ], cwd=None, sdk="source-session")
        path = self.make_vscode_events(events, "actual-log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        (path.parent / "workspace.yaml").write_text(
            f"cwd: {self.worktree}\n")
        self.flush("vscode", vscode_sessions=sessions,
                   copilot_session_state=events)
        self.assertEqual(len(self.entries()), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
