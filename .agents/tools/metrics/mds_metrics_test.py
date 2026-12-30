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

    # --- VS Code Copilot Chat ---------------------------------------------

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
        self.assertEqual(entry["message"], "accounting:" + mds_metrics._vscode_hash([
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
        self.assertEqual(mds_metrics._vscode_read_database(db), [])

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
                self.assertEqual(list(mds_metrics.read_vscode(
                    sessions, events, self.worktree)), [])

    def test_vscode_entry_schema_rejects_bool_coercion(self):
        import copy

        db = self.tmp / "vscode-schema.db"
        model_call = self.vscode_model_call()
        self.make_vscode_db(
            db, [{"turn_id": "turn-schema", "modelCall": model_call}],
            cwd=self.worktree)
        native = mds_metrics._vscode_read_database(db)[0]
        accounting = self.vscode_accounting_record(
            model_call, "2026-12-29T10:00:00Z")
        triple = ("sdk-1", 1, "usage-event-1")

        def emit(native_record, event_record):
            return mds_metrics._vscode_entry(
                {"record": native_record}, triple, [{"record": event_record}])

        valid = emit(copy.deepcopy(native), copy.deepcopy(accounting))
        self.assertIsNotNone(valid)
        self.assertTrue(mds_metrics._vscode_entry_schema_valid(valid[0]))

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
            "real_read_vscode = mds_metrics.read_vscode\n"
            "def slow_read_vscode(*args):\n"
            "    rows = list(real_read_vscode(*args))\n"
            "    marker = os.environ.get('MDS_TEST_MARKER')\n"
            "    if marker:\n"
            "        open(marker, 'w').close()\n"
            "    time.sleep(float(os.environ.get('MDS_TEST_SLEEP', '0')))\n"
            "    yield from rows\n"
            "mds_metrics.read_vscode = slow_read_vscode\n"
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
        records = mds_metrics._vscode_read_database(db)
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

    def test_vscode_turn_and_anchor_identity_keys_preserve_types(self):
        provider = {
            "key": "defaultChatProviderData",
            "value": json.dumps({"sdkSessionId": "sdk-typed"}),
            "turn_id": True,
        }
        for native_turn, metadata_turn in ((1, True), (True, 1), (1, "1")):
            with self.subTest(native=native_turn, metadata=metadata_turn):
                item = dict(provider, turn_id=metadata_turn)
                self.assertEqual(mds_metrics._vscode_turn_provider_sdks(
                    [item], native_turn), set())

        record = {"turn_id": 1, "sdk": "sdk-typed"}
        for metadata_turn in (True, "1"):
            with self.subTest(workspace_turn=metadata_turn):
                metadata = [{
                    "key": "copilot.worktree.path",
                    "value": "file://" + str(self.worktree),
                    "turn_id": metadata_turn,
                }]
                paths, _ = mds_metrics._vscode_workspace_metadata_for_record(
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

        self.assertEqual(mds_metrics._vscode_native_groups([
            native_record(1, "anchor", 1),
            native_record("1", "anchor", 2),
        ]), {})
        self.assertEqual(mds_metrics._vscode_native_groups([
            native_record("turn", 1, 1),
            native_record("turn", "1", 2),
        ]), {})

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
        records = mds_metrics._vscode_read_database(db)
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
        self.assertEqual(mds_metrics._vscode_read_database(provider_db), [])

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

    def test_vscode_crash_after_append_recovers_without_cross_task_duplicate(self):
        from unittest import mock
        sessions = self.tmp / "vscode-sessions"
        events = self.tmp / "copilot-state"
        self.make_vscode_exact_fixture(sessions, events)
        state_file = self.state_dir / "state.json"
        real_save = mds_metrics.save_state
        calls = {"count": 0}

        def fail_final_save(path, state):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("simulated crash after metrics append")
            return real_save(path, state)

        with mock.patch.object(mds_metrics, "save_state",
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
        with mock.patch.object(mds_metrics, "_append_jsonl",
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

        with mock.patch.object(mds_metrics, "_append_jsonl",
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
                    mds_metrics._vscode_task_registry_path(
                        state_file).unlink()
                self.assertEqual(mds_metrics.main(
                    [*argv, "--task", str(task_b)]), 0)
                self.assertEqual(self.read_task(task_b), [])
                self.assertEqual(len(self.read_task(task_a)), 1)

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
        mds_metrics._vscode_task_registry_path(state_file).unlink()
        self.assertEqual(mds_metrics.main(
            [*common, "--task", str(task_b)]), 0)
        self.assertEqual(self.read_task(task_b), [])
        self.assertEqual(len(self.read_task(task_a)), 1)

    def test_under_or_equal_handles_filesystem_root(self):
        self.assertTrue(mds_metrics.under_or_equal("/tmp/example", "/"))
        self.assertTrue(mds_metrics.under_or_equal("/tmp/example", "/tmp/example"))
        self.assertFalse(mds_metrics.under_or_equal("/tmp2/example", "/tmp"))

    def test_vscode_root_recovery_fails_without_scanning_root(self):
        from unittest import mock

        with mock.patch.object(mds_metrics, "_vscode_registered_metrics_files",
                               return_value=[]), \
                mock.patch.object(mds_metrics.Path, "glob", return_value=[]), \
                mock.patch.object(mds_metrics.os, "walk") as walk:
            with self.assertRaises(mds_metrics.StateFileError):
                mds_metrics._vscode_metrics_files(
                    Path("/task"), Path("/worktree"), Path("/workspace"),
                    Path("/state/state.json"), recover_all=True)
            walk.assert_not_called()

    def test_vscode_failed_recovery_does_not_register_task(self):
        from unittest import mock

        with mock.patch.object(
                mds_metrics, "_vscode_metrics_files",
                side_effect=mds_metrics.StateFileError("incomplete discovery")), \
                mock.patch.object(mds_metrics, "_vscode_register_task") as register:
            rc = self.flush(
                "vscode", vscode_sessions=self.tmp / "empty-sessions",
                copilot_session_state=self.tmp / "empty-events")
        self.assertEqual(rc, 1)
        register.assert_not_called()
        self.assertFalse(mds_metrics._vscode_task_registry_path(
            self.state_dir / "state.json").exists())

    def test_vscode_accounting_recovery_propagates_read_failures(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest import mock

        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text("{}\n")
        with mock.patch.object(Path, "read_bytes",
                               side_effect=OSError("synthetic recovery read")):
            with self.assertRaises(mds_metrics.StateFileError):
                mds_metrics._vscode_existing_accounting_rows([metrics])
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

    def test_vscode_recovery_reserves_accounting_with_existing_native_key(self):
        entry = {
            "source": "vscode", "session": "sdk", "task": "task-x",
            "message": "accounting:" + "a" * 64, "tokens": {},
        }
        native_key = "recovered:" + mds_metrics._vscode_hash([
            entry["session"], entry["message"]])
        ledger = {native_key: {"status": "committed"}}
        rows = {entry["message"]: [(self.task_dir / "metrics.jsonl", entry)]}
        index = mds_metrics._vscode_recover_existing_rows(ledger, rows)
        self.assertIn(entry["message"], index)
        self.assertEqual(len(ledger), 1)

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
            return mds_metrics.make_entry(
                source="vscode", task="task-x", session="sdk",
                message=message, agent="agent", model="model",
                provider="provider",
                tokens={field: 1 for field in mds_metrics.TOKEN_FIELDS},
                ts="2026-12-29T10:00:00Z")

        ledger = {}
        rows = {}
        for index, message in enumerate([*invalid, valid]):
            item = entry(message)
            ledger[str(index)] = mds_metrics._vscode_ledger_record(
                item, message, self.task_dir, self.worktree, "pending")
            rows[message] = [(self.task_dir / "metrics.jsonl", item)]

        # Ledger indexes, existing-row recovery, and pending recovery all use
        # the same full-digest rule; a prefix alone is not an identity.
        self.assertEqual(mds_metrics._vscode_accounting_index(ledger), {valid})
        recovered = {}
        index = mds_metrics._vscode_recover_existing_rows(recovered, rows)
        self.assertEqual(index, {valid})
        self.assertEqual(len(recovered), 1)
        self.assertEqual(next(iter(recovered.values()))["accounting"], valid)
        for index, message in enumerate(invalid):
            with self.subTest(message=message):
                self.assertIsNone(mds_metrics._vscode_pending_entry(
                    ledger[str(index)]))
        self.assertIsNotNone(mds_metrics._vscode_pending_entry(
            ledger[str(len(invalid))]))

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
        registry = mds_metrics._vscode_task_registry_path(state_file)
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
        with mock.patch.object(mds_metrics, "_append_jsonl",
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

    def test_vscode_pending_entry_rejects_raw_schema_type_damage(self):
        import copy

        valid = mds_metrics.make_entry(
            source="vscode", task="task-x", session="sdk",
            message="accounting:" + "a" * 64, agent="agent",
            model="model", provider="provider",
            tokens={field: 1 for field in mds_metrics.TOKEN_FIELDS},
            ts="2026-12-29T10:00:00Z")
        valid["native_turn_id"] = "turn-1"
        record = mds_metrics._vscode_ledger_record(
            valid, valid["message"], self.task_dir, self.worktree, "pending")
        self.assertIsNotNone(mds_metrics._vscode_pending_entry(record))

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
                record = mds_metrics._vscode_ledger_record(
                    entry, entry["message"], self.task_dir, self.worktree,
                    "pending")
                self.assertIsNone(mds_metrics._vscode_pending_entry(record))

    def test_vscode_pending_recovery_rejects_normalized_type_damage(self):
        entry = mds_metrics.make_entry(
            source="vscode", task="task-x", session="sdk",
            message="accounting:" + "b" * 64, agent="agent",
            model="model", provider="provider",
            tokens={field: 1 for field in mds_metrics.TOKEN_FIELDS},
            ts="2026-12-29T10:00:00Z")
        # Normalization used to turn this boolean into the string "False",
        # making an invalid pending row look schema-valid during recovery.
        entry["agent"] = False
        record = mds_metrics._vscode_ledger_record(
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

    def test_state_atomic_writes_do_not_share_suffix_temp_files(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        paths = [self.state_dir / name
                 for name in ("state.json", "state.yaml", "state")]
        barrier = Barrier(len(paths))

        def write(item):
            index, path = item
            barrier.wait()
            mds_metrics.save_state(path, {"index": index})

        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            list(pool.map(write, enumerate(paths)))
        for index, path in enumerate(paths):
            self.assertTrue(path.is_file())
            self.assertEqual(json.loads(path.read_text()), {"index": index})

    def test_oversized_json_integer_loaders_fail_closed(self):
        huge = "1" * 5000
        payload = '{"value":' + huge + '}'
        self.assertIs(mds_metrics._cursor_json(payload),
                      mds_metrics._CURSOR_INVALID_JSON)
        self.assertIsNone(mds_metrics._vscode_json_value(payload))
        self.assertEqual(list(mds_metrics._iter_jsonl_bytes(
            (payload + "\n").encode("utf-8"))), [])

        state_file = self.state_dir / "oversized-state.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(payload)
        self.assertEqual(mds_metrics.load_state(state_file), {})

        # The registry has two independent loaders. Both must tolerate the
        # plain ValueError raised by Python's oversized-integer safeguard.
        registry_state = self.state_dir / "oversized-registry.json"
        registry = mds_metrics._vscode_task_registry_path(registry_state)
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text('{"tasks":[' + huge + ']}')
        self.assertEqual(
            mds_metrics._vscode_registered_metrics_files(registry_state), [])
        mds_metrics._vscode_register_task(registry_state, self.task_dir)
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
        self.assertEqual(list(mds_metrics.read_opencode(
            db, self.worktree)), [])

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
        entries = mds_metrics._read_metrics(self.task_dir)
        self.assertEqual(entries, [valid])
        self.assertEqual(mds_metrics._render_stats(entries)["calls"], 1)
        self.assertEqual(len(mds_metrics.load_existing_message_ids(
            self.task_dir)["entries"]), 1)
        self.assertEqual(mds_metrics._vscode_existing_accounting_rows(
            [metrics]), {})
        # Readers never truncate or rewrite a crash-damaged final line.
        self.assertTrue(metrics.read_bytes().endswith(
            b'{"source":"opencode","message":"partial'))
        self.assertEqual(mds_metrics.main([
            "summary", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "render", "--task", str(self.task_dir), "--json"]), 0)

    def test_non_string_metric_ids_are_deduplicated_safely(self):
        row = {
            "source": "vscode", "session": {"id": "session"},
            "message": ["accounting:x"], "tokens": {},
        }
        seen = {"ids": set(), "legacy": {}, "entries": []}
        self.assertFalse(mds_metrics.entry_is_duplicate(row, seen))
        self.assertTrue(mds_metrics.entry_is_duplicate(row, seen))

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
                self.assertFalse(mds_metrics.entry_is_duplicate(
                    candidate, seen))
                self.assertTrue(mds_metrics.entry_is_duplicate(
                    candidate, seen))

    def test_sqlite_watermarks_reject_malformed_values(self):
        opencode_db = self.tmp / "opencode-malformed-watermark.db"
        self.make_opencode_db(opencode_db)
        copilot_db = self.tmp / "copilot-malformed-watermark.db"
        self.make_copilot_db(copilot_db, [{}])
        for value in ("1", True, -1, [], {}, 10 ** 1000):
            with self.subTest(source="opencode", value=value):
                rows = list(mds_metrics.read_opencode(
                    opencode_db, self.worktree, value, value))
                self.assertEqual(len(rows), 1)
            with self.subTest(source="copilot-cli", value=value):
                rows = list(mds_metrics.read_copilot(
                    copilot_db, self.worktree, value))
                self.assertEqual(len(rows), 1)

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

    def test_oversized_file_offsets_are_reset(self):
        sessions = self.tmp / "omp-oversized-offset"
        path = sessions / "proj" / "offset.jsonl"
        self.make_omp_session(path)
        stat = path.stat()
        states = {str(path): {
            "inode": stat.st_ino, "size": stat.st_size,
            "offset": 10 ** 1000,
        }}
        entries = list(mds_metrics.read_omp(
            sessions, self.worktree, states))
        self.assertEqual(len(entries), 1)
        self.assertEqual(states[str(path)]["offset"], stat.st_size)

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

    def test_malformed_file_uri_is_ignored(self):
        self.assertIsNone(mds_metrics._cursor_uri_path("file://[::1"))
        db = self.tmp / "cursor-malformed-uri.db"
        self.make_cursor_db(db, {"composer-1": {
            "contextTokensUsed": 100,
            "workspaceIdentifier": {
                "id": "workspace-task",
                "uri": "file://[::1",
            },
        }})
        self.assertEqual(self.flush("cursor", cursor_db=db), 0)
        self.assertEqual(self.entries(), [])

    def test_oversized_numeric_timestamps_are_safe(self):
        self.assertIsNone(mds_metrics.epoch_to_iso(10 ** 1000))
        db = self.tmp / "opencode-huge-timestamp.db"
        self.make_opencode_db(db)
        con = sqlite3.connect(db)
        data = {
            "role": "assistant", "tokens": {"input": 1, "output": 2},
            "modelID": "model", "providerID": "provider",
            "time": 10 ** 1000,
        }
        con.execute("UPDATE message SET data = ? WHERE id = 'msg_1'",
                    (json.dumps(data),))
        con.commit()
        con.close()
        self.assertEqual(self.flush("opencode", opencode_db=db), 0)
        self.assertEqual(len(self.entries()), 1)

    def test_nested_malformed_metrics_do_not_crash_reporting(self):
        row = {
            "v": 1, "ts": {"bad": 1}, "source": "vscode",
            "task": ["task-x"], "session": {"id": "session"},
            "message": ["accounting:x"], "agent": {"id": "agent"},
            "model": ["model"], "provider": {"id": "provider"},
            "tokens": {"input": [], "output": {}, "cache_read": None,
                       "cache_write": "bad"},
            "reasoning_tokens": {"bad": 1},
        }
        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text(json.dumps(row) + "\n")
        entries = mds_metrics._read_metrics(self.task_dir)
        self.assertEqual(len(entries), 1)
        stats = mds_metrics._render_stats(entries)
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["input"], 0)
        self.assertEqual(mds_metrics.main([
            "summary", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "render", "--task", str(self.task_dir), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "doctor", "--workspace", str(self.ws), "--json"]), 0)
        self.assertEqual(mds_metrics.main([
            "rollup", "--repo", str(self.worktree), "--json"]), 0)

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
        index = mds_metrics._vscode_companion_index(self.tmp / "events")
        entries = index["by_service"].get(model_call["serviceRequestId"], [])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["record"], valid)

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
        entries = list(mds_metrics.read_omp(sessions, self.worktree, {}))
        self.assertEqual(len(entries), 1)

    def test_native_jsonl_readers_skip_invalid_utf8_and_non_objects(self):
        sessions = self.tmp / "omp-damaged-sessions"
        path = sessions / "proj" / "2026-12-17_abc123.jsonl"
        self.make_omp_session(path)
        with path.open("ab") as fh:
            fh.write(b"\xff\n[]\nnull\n\"text\"\n42\n")
        entries = list(mds_metrics.read_omp(
            sessions, self.worktree, {}))
        self.assertEqual(len(entries), 1)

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
        self.assertEqual(len(list(mds_metrics.read_cursor_databases(
            [first], self.worktree))), 1)
        self.assertEqual(list(mds_metrics.read_cursor_databases(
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
                self.assertEqual(len(list(mds_metrics.read_cursor_databases(
                    [db], self.worktree))), 1)
                con = sqlite3.connect(db)
                con.execute(
                    "INSERT INTO ItemTable VALUES (?, ?)",
                    ("workspaceMetadata.entries", raw))
                con.commit()
                con.close()
                self.assertEqual(list(mds_metrics.read_cursor_databases(
                    [db], self.worktree)), [])
                self.assertIs(mds_metrics._cursor_workspace_metadata({
                    "workspaceMetadata.entries": raw,
                }), mds_metrics._CURSOR_INVALID_JSON)
                self.assertFalse(mds_metrics._cursor_workspace_details(
                    data, {}, mds_metrics._CURSOR_INVALID_JSON)["valid"])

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
        self.assertEqual(len(list(mds_metrics.read_cursor_databases(
            [db], self.worktree))), 1)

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
                self.assertEqual(len(list(mds_metrics.read_cursor_databases(
                    [db], self.worktree))), 1)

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
        self.assertEqual(len(list(mds_metrics.read_cursor_databases(
            [first], self.worktree))), 1)
        con = sqlite3.connect(second)
        con.execute(
            "INSERT INTO ItemTable VALUES (?, ?)",
            ("workspaceMetadata.entries", "{not-json"))
        con.commit()
        con.close()
        # Ignoring the second row would let the first store's valid metadata
        # authorize both observations. The aggregate must veto instead.
        self.assertEqual(list(mds_metrics.read_cursor_databases(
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
        self.assertEqual(len(list(mds_metrics.read_cursor_databases(
            [first], self.worktree))), 1)
        self.assertEqual(list(mds_metrics.read_cursor_databases(
            [second], self.worktree)), [])
        self.assertEqual(list(mds_metrics.read_cursor_databases(
            [first, second], self.worktree)), [])
        self.assertEqual(list(mds_metrics.read_cursor_databases(
            [second, first], self.worktree)), [])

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

    # --- review regressions --------------------------------------------------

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

        self.assertEqual(list(mds_metrics.read_cursor(
            db, self.worktree)), [])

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

        self.assertEqual(list(mds_metrics.read_cursor(
            db, self.worktree)), [])

    def test_opencode_v1_timestamp_shapes_are_preserved(self):
        cases = (
            (1797000000000,
             mds_metrics.epoch_to_iso(1797000000000)),
            ("1797000000000",
             mds_metrics.epoch_to_iso(1797000000000)),
            ("2026-12-17T10:00:00Z",
             "2026-12-17T10:00:00Z"),
            ({"completed": "1797000000000"},
             mds_metrics.epoch_to_iso(1797000000000)),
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

    def test_sqlite_reader_escapes_query_and_fragment_paths(self):
        for character in ("?", "#"):
            with self.subTest(character=character):
                db = self.tmp / f"odd{character}reader.db"
                self.make_opencode_db(db, session_id=f"ses_{character}")
                rows = list(mds_metrics.read_opencode(
                    db, self.worktree))
                self.assertEqual([entry["message"] for _, _, entry in rows],
                                 ["msg_1"])
                self.assertFalse((self.tmp / "odd.db").exists())

    def test_corrupt_sqlite_stores_fail_closed(self):
        corrupt = self.tmp / "corrupt-store.db"
        corrupt.write_bytes(b"this is not a SQLite database\n")

        with self.assertRaises(mds_metrics.MetricsSourceError):
            list(mds_metrics.read_opencode(
                corrupt, self.worktree))
        with self.assertRaises(mds_metrics.MetricsSourceError):
            list(mds_metrics.read_copilot(
                corrupt, self.worktree))

        sessions = self.tmp / "vscode-sessions"
        group = sessions / "group"
        group.mkdir(parents=True)
        (group / "session.db").write_bytes(corrupt.read_bytes())
        with self.assertRaises(mds_metrics.MetricsSourceError):
            list(mds_metrics.read_vscode(
                sessions, self.tmp / "vscode-state", self.worktree))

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

    def test_claude_duplicate_message_id_uses_last_occurrence(self):
        projects = self.tmp / "claude-last-wins"
        slug = str(self.worktree).replace("/", "-")
        project = projects / slug
        project.mkdir(parents=True)
        transcript = project / "session.jsonl"
        first = {
            "type": "assistant", "uuid": "u1",
            "timestamp": "2026-12-17T09:00:05Z",
            "message": {
                "id": "msg_duplicate", "model": "claude-test",
                "usage": {"input_tokens": 1, "output_tokens": 2},
            },
        }
        replacement = {
            "type": "assistant", "uuid": "u2",
            "timestamp": "2026-12-17T09:00:06Z",
            "message": {
                "id": "msg_duplicate", "model": "claude-test",
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        }
        transcript.write_text(
            json.dumps(first) + "\n" + json.dumps(replacement) + "\n")

        self.flush("claude-code", claude_projects=projects)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"]["input"], 10)
        self.assertEqual(entries[0]["tokens"]["output"], 20)

        with transcript.open("a") as handle:
            handle.write(json.dumps({
                "type": "assistant", "uuid": "u3",
                "timestamp": "2026-12-17T09:00:07Z",
                "message": {
                    "id": "msg_duplicate", "model": "claude-test",
                    "usage": {"input_tokens": 100, "output_tokens": 200},
                },
            }) + "\n")
        self.flush("claude-code", claude_projects=projects)
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"]["input"], 100)
        self.assertEqual(entries[0]["tokens"]["output"], 200)

    def test_metrics_read_error_is_fatal_for_flush_and_render(self):
        from unittest import mock

        metrics = self.task_dir / "metrics.jsonl"
        metrics.write_text(json.dumps({
            "v": 1, "ts": "2026-12-29T10:00:00Z", "source": "opencode",
            "task": "task-x", "session": "ses", "message": "msg",
            "agent": "main", "model": "model", "provider": "provider",
            "tokens": {"input": 1, "output": 2},
        }) + "\n")
        original_read_bytes = Path.read_bytes

        def deny_metrics_read(path, *args, **kwargs):
            if path == metrics:
                raise PermissionError(13, "simulated read failure", str(path))
            return original_read_bytes(path, *args, **kwargs)

        with mock.patch.object(Path, "read_bytes", deny_metrics_read):
            self.assertEqual(self.flush("opencode"), 1)
            self.assertEqual(mds_metrics.main([
                "render", "--task", str(self.task_dir), "--json"]), 1)
            self.assertEqual(mds_metrics.main([
                "summary", "--task", str(self.task_dir), "--json"]), 1)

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

        self.assertEqual(len(list(mds_metrics.read_cursor(
            valid, self.worktree))), 1)
        self.assertEqual(list(mds_metrics.read_cursor_databases(
            [valid, malformed], self.worktree)), [])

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
                mds_metrics, "save_state",
                side_effect=RuntimeError("simulated save failure")):
            with self.assertRaisesRegex(RuntimeError,
                                        "simulated save failure"):
                self.flush("cursor", cursor_db=db)

        self.make_cursor_db(db, {"composer-1": data(100, 1798018471000)})
        self.flush("cursor", cursor_db=db)
        self.assertEqual([entry["tokens"]["input"] for entry in self.entries()],
                         [100, 200, 100])


if __name__ == "__main__":
    unittest.main(verbosity=2)