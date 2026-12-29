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
        con.execute("INSERT INTO session_message VALUES (?, ?, 'message', 1, ?)",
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

    # --- claude-code ------------------------------------------------------------

    def make_claude_transcript(self, projects_dir, session_id="sess-claude"):
        slug = str(self.worktree).replace("/", "-")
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

    # --- dedup + render ------------------------------------------------------------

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


if __name__ == "__main__":
    unittest.main(verbosity=2)