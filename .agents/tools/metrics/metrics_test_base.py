#!/usr/bin/env python3
"""Shared fixtures and helpers for the split metrics test suite."""

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import mds_metrics


class MetricsTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mds-metrics-test-"))
        self.ws = self.tmp / "ws"
        self.worktree = self.ws / ".worktrees" / "proj" / "task-x" / "repo"
        self.task_dir = self.worktree / "sdlc" / "proj" / "tasks" / "task-x"
        (self.ws / ".mds-harness").mkdir(parents=True)
        self.worktree.mkdir(parents=True)
        self.task_dir.mkdir(parents=True)
        self.state_dir = self.tmp / "state"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def flush(self, source, **extra):
        argv = ["flush", "--source", source, "--task", str(self.task_dir),
                "--worktree", str(self.worktree),
                "--state-file", str(self.state_dir / "state.json")]
        for key, value in extra.items():
            argv += [f"--{key.replace('_', '-')}", str(value)]
        return mds_metrics.main(argv)

    def entries(self):
        metrics = self.task_dir / "metrics.jsonl"
        if not metrics.is_file():
            return []
        return [json.loads(line) for line in metrics.read_text().splitlines()
                if line.strip()]

    def make_opencode_db(self, path, session_id="ses_1", directory=None,
                         message_id="msg_1"):
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, path TEXT);
            CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, data TEXT,
                                  time_created INTEGER);
        """)
        directory = directory or str(self.worktree)
        con.execute("INSERT INTO session VALUES (?, ?, NULL)",
                    (session_id, directory))
        con.execute("INSERT INTO session_v2 VALUES (?, ?, NULL)",
                    (session_id, directory))
        data = {
            "role": "assistant",
            "tokens": {"total": 70, "input": 60, "output": 10,
                       "reasoning": 5, "cache": {"read": 7, "write": 3}},
            "modelID": "test-model", "providerID": "test-provider",
            "agent": "build", "finish": "completed", "time": 1797000000000,
        }
        con.execute("INSERT INTO message VALUES (?, ?, ?, 1)",
                    (message_id, session_id, json.dumps(data)))
        con.commit()
        con.close()

    def read_task(self, task_dir):
        metrics = task_dir / "metrics.jsonl"
        if not metrics.is_file():
            return []
        return [json.loads(line) for line in metrics.read_text().splitlines()
                if line.strip()]

    def make_other_task(self):
        other_worktree = (
            self.ws / ".worktrees" / "proj" / "task-y" / "repo")
        other_task = (
            other_worktree / "sdlc" / "proj" / "tasks" / "task-y")
        other_task.mkdir(parents=True)
        return other_worktree, other_task

    def make_omp_session(self, path, session_id="abc123",
                         cwd=None, complete=True):
        cwd = cwd or str(self.worktree)
        lines = [
            json.dumps({"type": "title", "v": 1, "title": "t", "pad": " "}),
            json.dumps({"type": "session", "version": 3, "id": session_id,
                        "timestamp": "2026-12-17T10:00:00.000Z", "cwd": cwd}),
            json.dumps({"type": "message", "id": "e1", "parentId": None,
                        "timestamp": "2026-12-17T10:00:05.000Z",
                        "message": {
                            "role": "assistant", "model": "omp-model",
                            "provider": "omp-provider",
                            "usage": {"input": 100, "output": 20,
                                      "cacheRead": 40, "cacheWrite": 10,
                                      "totalTokens": 170},
                            "stopReason": "stop"}}),
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
        if not complete:
            with path.open("a") as fh:
                fh.write('{"type":"mess')  # partial line, no newline

    def make_claude_transcript(self, projects_dir, session_id="sess-claude",
                               worktree=None):
        worktree = worktree or self.worktree
        slug = str(worktree).replace("/", "-")
        project = projects_dir / slug
        project.mkdir(parents=True)
        transcript = project / f"{session_id}.jsonl"
        lines = [
            json.dumps({"type": "user", "timestamp": "2026-12-17T09:00:00Z",
                        "message": {"role": "user", "content": "hi"}}),
            json.dumps({"type": "assistant", "uuid": "u1",
                        "timestamp": "2026-12-17T09:00:05Z",
                        "message": {
                            "id": "msg_claude_1", "model": "claude-test",
                            "usage": {
                                "input_tokens": 3, "output_tokens": 7,
                                "cache_read_input_tokens": 100,
                                "cache_creation_input_tokens": 50,
                                "output_tokens_details": {"thinking_tokens": 12}}}}),
        ]
        transcript.write_text("\n".join(lines) + "\n")

    def make_copilot_db(self, path, events):
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE sessions (id TEXT PRIMARY KEY, cwd TEXT);
            CREATE TABLE assistant_usage_events (
                id INTEGER PRIMARY KEY, session_id TEXT, turn_index INTEGER,
                agent_id TEXT, model TEXT, input_tokens INTEGER,
                output_tokens INTEGER, cache_read_tokens INTEGER,
                cache_write_tokens INTEGER, reasoning_tokens INTEGER,
                duration_ms INTEGER, time_to_first_token_ms REAL,
                finish_reason TEXT, created_at TEXT, event_id TEXT);
        """)
        for event in events:
            session_id = event.get("session_id", "ses_copilot")
            cwd = event.get("cwd", str(self.worktree))
            con.execute("INSERT OR IGNORE INTO sessions (id, cwd) VALUES (?, ?)",
                        (session_id, cwd))
            con.execute("""
                INSERT INTO assistant_usage_events (
                    session_id, turn_index, agent_id, model, input_tokens,
                    output_tokens, cache_read_tokens, cache_write_tokens,
                    reasoning_tokens, duration_ms, time_to_first_token_ms,
                    finish_reason, created_at, event_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                session_id, event.get("turn_index", 0),
                event.get("agent_id", "agent-1"),
                event.get("model", "copilot-model"),
                event.get("input_tokens", 10), event.get("output_tokens", 2),
                event.get("cache_read_tokens", 3),
                event.get("cache_write_tokens", 4),
                event.get("reasoning_tokens", 5),
                event.get("duration_ms", 1234),
                event.get("time_to_first_token_ms", 56.7),
                event.get("finish_reason", "stop"),
                event.get("created_at", "2026-12-29T10:00:00Z"),
                event.get("event_id", "event-1"),
            ))
        con.commit()
        con.close()

    def grok_record(self, prompt_id="prompt-1", model="grok-model"):
        values = {
            "inputTokens": 100, "outputTokens": 20,
            "cachedReadTokens": 30, "cacheCreationTokens": 4,
            "reasoningTokens": 5, "totalTokens": 120, "modelCalls": 1,
            "apiDurationMs": 1234,
        }
        usage = dict(values)
        usage.update({
            "modelUsage": {model: dict(values)}, "numTurns": 1,
        })
        return {
            "timestamp": 1798018469,
            "timestamp_us": 1798018469216420,
            "method": "_x.ai/session/update",
            "params": {"update": {
                "prompt_id": prompt_id,
                "sessionUpdate": "turn_completed",
                "stop_reason": "stop", "usage": usage,
            }},
        }

    def make_grok_session(self, root, cwd, session_id="grok-session",
                          records=None):
        session_dir = root / quote(cwd, safe="") / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        path = session_dir / "updates.jsonl"
        records = [] if records is None else records
        path.write_text("\n".join(json.dumps(record) for record in records) +
                        ("\n" if records else ""))
        return path

    def vscode_model_call(self, event_id="event-1", service_id="service-1",
                          sdk="sdk-1", input_tokens=100, output_tokens=20,
                          cache_read=30, model="vscode-model"):
        return {
            "schemaVersion": 1, "sdkSessionId": sdk, "eventId": event_id,
            "providerCallId": f"provider-{event_id}",
            "serviceRequestId": service_id, "agentId": "agent-native",
            "model": model, "durationMs": 1234,
            "timeToFirstTokenMs": 56.7, "outputTtftMs": 57.7,
            "inputTokens": input_tokens, "outputTokens": output_tokens,
            "cacheReadTokens": cache_read,
        }

    def make_vscode_db(self, path, rows, cwd=None, sdk="sdk-1",
                       metadata_turn_id=False, extra_metadata=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path)
        # ID columns deliberately have no SQLite affinity: synthetic integer,
        # real, and string IDs must reach the reader with distinct JSON types.
        con.execute("CREATE TABLE turn_usage (turn_id, usage TEXT)")
        if metadata_turn_id:
            con.execute("CREATE TABLE session_metadata (key TEXT, value TEXT, turn_id)")
        else:
            con.execute("CREATE TABLE session_metadata (key TEXT, value TEXT)")
        con.execute("CREATE TABLE turns (id, event_id, checkpoint_ref TEXT)")
        if cwd is not None:
            uri = "file://" + quote(str(cwd), safe="/")
            if metadata_turn_id:
                con.execute("INSERT INTO session_metadata VALUES (?, ?, NULL)",
                            ("copilot.workingDirectory", uri))
            else:
                con.execute("INSERT INTO session_metadata VALUES (?, ?)",
                            ("copilot.workingDirectory", uri))
        if sdk is not None:
            value = json.dumps({"sdkSessionId": sdk})
            if metadata_turn_id:
                con.execute("INSERT INTO session_metadata VALUES (?, ?, NULL)",
                            ("defaultChatProviderData", value))
            else:
                con.execute("INSERT INTO session_metadata VALUES (?, ?)",
                            ("defaultChatProviderData", value))
        for row in rows:
            model_call = row["modelCall"]
            turn_id = row.get("turn_id", "turn-1")
            usage = dict(row.get("usage") or {
                "inputTokens": model_call["inputTokens"],
                "outputTokens": model_call["outputTokens"],
                "cacheReadTokens": model_call["cacheReadTokens"],
                "model": model_call["model"],
            })
            metadata = dict(usage.get("_meta") or {})
            metadata["vscode.modelCall"] = model_call
            usage["_meta"] = metadata
            con.execute("INSERT INTO turn_usage VALUES (?, ?)",
                        (turn_id, json.dumps(usage)))
            con.execute("INSERT INTO turns VALUES (?, ?, NULL)",
                        (turn_id, row.get("anchor_event", f"anchor-{turn_id}")))
        for item in extra_metadata or []:
            if metadata_turn_id:
                con.execute("INSERT INTO session_metadata VALUES (?, ?, ?)",
                            (item["key"], item["value"], item.get("turn_id")))
            else:
                con.execute("INSERT INTO session_metadata VALUES (?, ?)",
                            (item["key"], item["value"]))
        con.commit()
        con.close()
        return path

    def vscode_accounting_record(self, model_call, timestamp,
                                 source=None, sequence=1, usage_id=None,
                                 cache_write=40, reasoning=5, cost=1,
                                 duration=1200, include_ttft=False,
                                 include_agent=False, values=None):
        usage_id = usage_id or f"usage-{model_call['eventId']}"
        source = source or model_call["sdkSessionId"]
        usage = {
            "accounting": {
                "sourceSessionId": source, "sequence": sequence,
                "usageId": usage_id,
            },
            "inputTokens": model_call["inputTokens"],
            "outputTokens": model_call["outputTokens"],
            "cacheReadTokens": model_call["cacheReadTokens"],
            "cacheWriteTokens": cache_write,
            "reasoningTokens": reasoning,
            "model": model_call["model"],
            "provider": {"id": "copilot"},
            "serviceRequestId": model_call["serviceRequestId"],
            "duration": duration,
            "finishReason": "stop",
            "cost": cost,
        }
        if include_ttft:
            usage["timeToFirstTokenMs"] = 56.7
        if values:
            usage.update(values)
        record = {
            "type": "session.usage_record", "timestamp": timestamp,
            "id": f"record-{usage_id}", "parentId": "parent",
            "data": {"usage": usage},
        }
        if include_agent:
            record["agentId"] = "agent-event"
        return record

    def make_vscode_events(self, root, log_name, records):
        directory = root / log_name
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "events.jsonl"
        path.write_text("\n".join(json.dumps(record) for record in records) +
                        ("\n" if records else ""))
        return path

    def make_vscode_exact_fixture(self, sessions, events, suffix=""):
        model_call = self.vscode_model_call(
            event_id="event-1" + suffix, service_id="service-1" + suffix,
            sdk="sdk-1" + suffix)
        self.make_vscode_db(
            sessions / "one" / "session.db",
            [{"turn_id": "turn-1", "modelCall": model_call}],
            cwd=self.worktree, sdk=model_call["sdkSessionId"])
        self.make_vscode_events(events, "log", [
            self.vscode_accounting_record(
                model_call, "2026-12-29T10:00:00Z"),
        ])
        return model_call

    def vscode_checkpoint(self, model_call):
        return {
            "type": "session.usage_checkpoint",
            "timestamp": "2026-12-29T10:01:03.000Z",
            "id": f"checkpoint-{model_call['eventId']}", "parentId": "parent",
            "data": {"promptCacheBreakState": [{"models": {
                model_call["model"]: {
                    "model": model_call["model"],
                    "github_request_id": model_call["serviceRequestId"],
                    "request_id": model_call["providerCallId"],
                    "prompt_tokens": model_call["inputTokens"],
                    "cache_read": model_call["cacheReadTokens"],
                    "cache_write": 70,
                    "completed_at": "2026-12-29T10:01:02.999Z",
                },
            }}]},
        }

    def make_cursor_db(self, path, conversations, metadata=None):
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE IF NOT EXISTS cursorDiskKV (key TEXT UNIQUE, value BLOB);
            CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE, value BLOB);
            CREATE TABLE IF NOT EXISTS composerHeaders (
                composerId TEXT PRIMARY KEY, workspaceId TEXT,
                createdAt INTEGER, lastUpdatedAt INTEGER, isArchived INTEGER,
                isSubagent INTEGER, recency INTEGER, checkpointAt INTEGER,
                subagentTypeName TEXT, value TEXT);
        """)
        for composer_id, data in conversations.items():
            con.execute("INSERT OR REPLACE INTO cursorDiskKV VALUES (?, ?)",
                        (f"composerData:{composer_id}", json.dumps(data)))
            header = data.get("_header", {})
            con.execute("""
                INSERT OR REPLACE INTO composerHeaders
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                composer_id, header.get("workspaceId"),
                header.get("createdAt"), header.get("lastUpdatedAt"),
                header.get("isArchived"), header.get("isSubagent"),
                header.get("recency"), header.get("checkpointAt"),
                header.get("subagentTypeName"),
                header.get("value", {})
                if isinstance(header.get("value", {}), str)
                else json.dumps(header.get("value", {})),
            ))
        if metadata is not None:
            payload = metadata if isinstance(metadata, dict) else {
                "entries": metadata}
            con.execute("INSERT OR REPLACE INTO ItemTable VALUES (?, ?)",
                        ("workspaceMetadata.entries", json.dumps(payload)))
        con.commit()
        con.close()

    def assert_legacy_empty_id_dedup(self, source, remove_native_id,
                                     **extra):
        self.flush(source, **extra)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        legacy = dict(entries[0])
        legacy["message"] = ""
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps(legacy) + "\n")
        remove_native_id()
        # Force the reader to revisit the native row without its task watermark.
        self.state_dir.joinpath("state.json").unlink()
        self.flush(source, **extra)
        self.assertEqual(len(self.entries()), 1)
