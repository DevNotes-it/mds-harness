#!/usr/bin/env python3
"""Tests for mds_metrics — run: python3 mds_metrics_test.py

Fixture-based: no real ADE data is touched. Stdlib only.
"""

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import mds_metrics


class MetricsTestCase(unittest.TestCase):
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

    # --- opencode -----------------------------------------------------------

    def make_opencode_db(self, path, session_id="ses_1", directory=None):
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
                    ("msg_1", session_id, json.dumps(data)))
        con.commit()
        con.close()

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

    def test_flush_auto_resolution(self):
        import os
        old_cwd = os.getcwd()
        try:
            # build a convention workspace: <ws>/.worktrees/proj/task-y/repo
            ws2 = self.tmp / "ws2"
            repo = ws2 / ".worktrees" / "proj" / "task-y" / "repo"
            task = repo / "sdlc" / "proj" / "tasks" / "task-y"
            (ws2 / ".mds-harness").mkdir(parents=True)
            task.mkdir(parents=True)
            db = self.tmp / "auto.db"
            self.make_opencode_db(db, directory=str(repo))
            os.chdir(repo)
            rc = mds_metrics.main(["flush", "--source", "opencode", "--auto",
                                   "--opencode-db", str(db),
                                   "--state-file", str(self.state_dir / "state.json")])
            self.assertEqual(rc, 0)
            self.assertEqual(len(self.read_task(task)), 1)
            # cwd outside a task worktree: silent no-op
            os.chdir(self.tmp)
            rc = mds_metrics.main(["flush", "--source", "opencode", "--auto",
                                   "--opencode-db", str(db),
                                   "--state-file", str(self.state_dir / "state.json")])
            self.assertEqual(rc, 0)
        finally:
            os.chdir(old_cwd)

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

    # --- omp ------------------------------------------------------------------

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

    # --- claude-code ------------------------------------------------------------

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

    # --- copilot-cli --------------------------------------------------------------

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
                         mds_metrics.epoch_to_iso(1798018469000))

    # --- grok ---------------------------------------------------------------------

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

    def test_grok_numeric_timestamp_string_is_normalized(self):
        sessions = self.tmp / "grok-sessions"
        record = self.grok_record()
        record["timestamp"] = "1798018469"
        record.pop("timestamp_us")
        self.make_grok_session(sessions, str(self.worktree), records=[record])
        self.flush("grok", grok_sessions=sessions)
        self.assertEqual(self.entries()[0]["ts"],
                         mds_metrics.epoch_to_iso(1798018469))

    def test_grok_ignores_other_cwd(self):
        sessions = self.tmp / "grok-sessions"
        self.make_grok_session(sessions, "/elsewhere")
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

    # --- cursor -------------------------------------------------------------------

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
        stats = mds_metrics._render_stats(self.entries())
        self.assertEqual(stats["estimated"]["latest_input"], 100)
        self.assertEqual(stats["estimated"]["peak_input"], 200)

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
                mock.patch.object(mds_metrics, "_cursor_db_candidates",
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
        digest = mds_metrics._cursor_snapshot_digest(data)
        legacy = mds_metrics.make_entry(
            source="cursor", task="task-x", session="composer-1",
            message=f"composer-1:{digest}", agent="unknown",
            model="unknown", provider="unknown",
            tokens={"input": 100, "output": 0,
                    "cache_read": 0, "cache_write": 0},
            ts=mds_metrics.epoch_to_iso(1798018469000), status="estimated")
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

    def test_cursor_direct_legacy_equal_timestamp_recurrence_is_retained(self):
        def legacy(value):
            data = {"contextTokensUsed": value, "contextTokenLimit": 8192}
            digest = mds_metrics._cursor_snapshot_digest(data)
            entry = mds_metrics.make_entry(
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
        seen = mds_metrics.load_existing_message_ids(self.task_dir)

        # Equal normalized timestamps must not turn L3 into a duplicate of L1.
        self.assertFalse(mds_metrics._cursor_entry_is_duplicate(third, seen))
        self.assertEqual(third["tokens"]["input"], 100)
        self.assertIn(":repeat-", third["message"])
        self.assertEqual(len(seen["entries"]), 3)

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
                mock.patch.object(mds_metrics, "_cursor_db_candidates",
                                  return_value=[first, second]):
            for _ in range(3):
                self.flush("cursor")
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200])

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
                    mock.patch.object(mds_metrics, "_cursor_db_candidates",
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
                        mock.patch.object(mds_metrics, "_cursor_db_candidates",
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
            return mds_metrics._cursor_snapshot_entry(
                data, {}, "composer-1", store_id=store,
                worktree=str(self.worktree))

        snapshot = mds_metrics._cursor_entry_fingerprint(entry("store-a"))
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
                emitted = mds_metrics._cursor_capture_cursor_entries(
                    candidates, seen, cursor_state)
                self.assertEqual(len(emitted), 1)
                self.assertEqual(
                    cursor_state["last"]["store-b"]["composer-1"], snapshot)
                self.assertIsNotNone(
                    cursor_state["ledger"]["composer-1"][
                        emitted[0]["snapshot_observation"]]["message"])

                # Exact (composer,O) idempotency remains global on later reads.
                repeated = mds_metrics._cursor_capture_cursor_entries(
                    [entry("store-a"), entry("store-b")],
                    {"ids": set(), "legacy": {}, "entries": emitted},
                    cursor_state)
                self.assertEqual(repeated, [])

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
        legacy = next(mds_metrics.read_cursor(db, self.worktree))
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
                mock.patch.object(mds_metrics, "_cursor_db_candidates",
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
        stats = mds_metrics._render_stats(entries)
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
        cross_stats = mds_metrics._render_stats(entries + [cross_task])
        self.assertEqual(cross_stats["estimated"]["conversations"], 2)
        self.assertEqual(cross_stats["estimated"]["snapshots"], 5)
        self.assertEqual(cross_stats["estimated"]["latest_input"], 450)
        self.assertEqual(cross_stats["estimated"]["peak_input"], 450)

    def test_cursor_default_db_finds_wsl_windows_store(self):
        import os
        from unittest import mock

        home = self.tmp / "home"
        db = (self.tmp / "mnt" / "c" / "Users" / "dariu" / "AppData" /
              "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb")
        db.parent.mkdir(parents=True)
        db.write_bytes(b"")
        with mock.patch.dict(os.environ, {"CURSOR_STATE_DB": ""}):
            selected = mds_metrics.default_cursor_db(
                home=home, wsl_root=self.tmp / "mnt")
        self.assertEqual(selected, db)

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
                mock.patch.object(mds_metrics, "_cursor_db_candidates",
                                  return_value=[first, second]):
            self.flush("cursor")
            self.flush("cursor")
        self.assertEqual(
            {entry["session"] for entry in self.entries()},
            {"composer-linux", "composer-windows"})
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

    def test_cursor_windows_uri_and_itemtable_attribution(self):
        db = self.tmp / "cursor.db"
        windows_worktree = "C:\\work\\project\\task-x\\repo"
        local_worktree = "/mnt/c/work/project/task-x/repo"
        self.assertEqual(
            mds_metrics._cursor_uri_path({"fsPath": windows_worktree}),
            local_worktree)
        self.assertTrue(mds_metrics._cursor_path_matches(
            windows_worktree, local_worktree))
        self.assertTrue(mds_metrics._cursor_path_matches(
            local_worktree, windows_worktree))
        self.assertTrue(mds_metrics._cursor_path_matches(
            "C:\\Work\\Project\\Task-X\\Repo",
            "/mnt/c/work/project/task-x/repo"))
        self.assertTrue(mds_metrics._cursor_path_matches(
            "/mnt/c/work/project/task-x/repo",
            "C:\\Work\\Project\\Task-X\\Repo"))
        self.assertFalse(mds_metrics._cursor_path_matches(
            "file://server/share/repo", "/server/share/repo"))
        self.assertFalse(mds_metrics._cursor_path_matches(
            "\\\\server\\share\\repo", "/server/share/repo"))
        self.assertTrue(mds_metrics._cursor_path_matches(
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

    # --- dedup + render ------------------------------------------------------------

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

    def test_dedup_by_message_id(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({"v": 1, "source": "opencode", "session": "ses_1",
                        "message": "msg_1"}) + "\n")
        self.flush("opencode", opencode_db=db)
        self.assertEqual(len(self.entries()), 1)  # pre-existing entry kept

    def test_render(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        mds_metrics.main(["render", "--task", str(self.task_dir)])
        rendered = self.task_dir / "metrics.md"
        self.assertTrue(rendered.is_file())
        text = rendered.read_text()
        self.assertIn("# Metrics — task-x", text)
        self.assertIn("60", text)  # input tokens total
        self.assertIn("test-model", text)

    def test_render_separates_estimated_snapshots(self):
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({
                "v": 1, "source": "opencode", "session": "ses", "message": "m1",
                "task": "task-x", "model": "actual", "provider": "p",
                "agent": "main", "tokens": {"input": 100, "output": 10},
            }) + "\n" + json.dumps({
                "v": 1, "source": "cursor", "session": "composer", "message": "c1",
                "task": "task-x", "model": "unknown", "provider": "unknown",
                "agent": "unknown", "status": "estimated",
                "granularity": "snapshot",
                "tokens": {"input": 5000, "output": 0},
            }) + "\n")
        mds_metrics.main(["render", "--task", str(self.task_dir)])
        text = (self.task_dir / "metrics.md").read_text()
        self.assertIn("Estimated snapshots (not included in totals)", text)
        self.assertIn("5,000", text)
        stats = mds_metrics._render_stats([
            json.loads(line) for line in
            (self.task_dir / "metrics.jsonl").read_text().splitlines()
        ])
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["input"], 100)
        self.assertEqual(stats["estimated"]["calls"], 1)
        self.assertEqual(stats["estimated"]["input"], 5000)

    def test_summary_includes_models_and_estimates(self):
        import io
        from contextlib import redirect_stdout
        self.task_dir.joinpath("metrics.jsonl").write_text(
            json.dumps({
                "v": 1, "source": "opencode", "session": "ses", "message": "m1",
                "task": "task-x", "model": "actual", "provider": "p",
                "agent": "main", "tokens": {"input": 100, "output": 10},
            }) + "\n" + json.dumps({
                "v": 1, "source": "cursor", "session": "composer", "message": "c1",
                "task": "task-x", "model": "unknown", "provider": "unknown",
                "agent": "unknown", "status": "estimated",
                "granularity": "snapshot",
                "tokens": {"input": 5000, "output": 0},
            }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main(["summary", "--task", str(self.task_dir)])
        self.assertEqual(rc, 0)
        summary = output.getvalue()
        self.assertIn("1 actual calls", summary)
        self.assertIn("actual (p): 100 in / 10 out", summary)
        self.assertIn("1 estimated snapshot(s) excluded", summary)

    def test_summary_without_metrics_is_nonblocking(self):
        import io
        from contextlib import redirect_stdout
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main(["summary", "--task", str(self.task_dir)])
        self.assertEqual(rc, 0)
        self.assertIn("no metrics captured", output.getvalue())

    def test_flush_json_flag_after_subcommand(self):
        import io
        from contextlib import redirect_stdout
        db = self.tmp / "json.db"
        self.make_opencode_db(db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = mds_metrics.main(["flush", "--source", "opencode",
                                   "--task", str(self.task_dir),
                                   "--worktree", str(self.worktree),
                                   "--state-file", str(self.state_dir / "state.json"),
                                   "--opencode-db", str(db), "--json"])
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["appended"], 1)

    def test_rollup(self):
        db = self.tmp / "opencode.db"
        self.make_opencode_db(db)
        self.flush("opencode", opencode_db=db)
        # rollup expects a repo with sdlc/ — point it at a fake repo
        repo = self.tmp / "repo"
        task = repo / "sdlc" / "proj" / "tasks" / "task-x"
        task.mkdir(parents=True)
        shutil.copy(self.task_dir / "metrics.jsonl", task / "metrics.jsonl")
        mds_metrics.main(["rollup", "--repo", str(repo)])

    def test_doctor_discovers_legacy_flat_metrics(self):
        import io
        from contextlib import redirect_stdout

        workspace = self.tmp / "doctor-ws"
        (workspace / ".mds-harness").mkdir(parents=True)
        task = (workspace / ".worktrees" / "proj" / "task-x" / "sdlc" /
                "proj" / "tasks" / "task-x")
        task.mkdir(parents=True)
        metrics = task / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "source": "opencode", "ts": "2026-12-29T10:00:00Z",
        }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "doctor", "--workspace", str(workspace), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["captured_total"], 1)
        self.assertIn(str(metrics), report["captured"])

    def test_doctor_discovers_one_level_flat_metrics(self):
        import io
        from contextlib import redirect_stdout

        workspace = self.tmp / "doctor-one-level-ws"
        (workspace / ".mds-harness").mkdir(parents=True)
        task = (workspace / ".worktrees" / "task-x" / "sdlc" / "proj" /
                "tasks" / "task-x")
        task.mkdir(parents=True)
        metrics = task / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "source": "opencode", "ts": "2026-12-29T10:00:00Z",
        }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "doctor", "--workspace", str(workspace), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["captured_total"], 1)
        self.assertIn(str(metrics), report["captured"])

    def test_rollup_keys_include_project_to_avoid_task_collisions(self):
        import io
        from contextlib import redirect_stdout

        repo = self.tmp / "rollup-collisions"
        for project in ("proj-a", "proj-b"):
            task = repo / "sdlc" / project / "tasks" / "shared"
            task.mkdir(parents=True)
            (task / "metrics.jsonl").write_text(json.dumps({
                "v": 1, "source": "opencode", "task": "shared",
                "session": project, "message": "message-1", "agent": "main",
                "model": "model", "provider": "provider",
                "tokens": {"input": 10, "output": 2},
            }) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            rc = mds_metrics.main([
                "rollup", "--repo", str(repo), "--json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(set(report["by_task"]),
                         {"proj-a/shared", "proj-b/shared"})
        self.assertEqual(report["by_task"]["proj-a/shared"], 1)
        self.assertEqual(report["by_task"]["proj-b/shared"], 1)
        self.assertEqual(report["calls"], 2)
        self.assertEqual(report["input"], 20)


if __name__ == "__main__":
    unittest.main(verbosity=2)