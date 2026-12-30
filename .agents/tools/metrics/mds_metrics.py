#!/usr/bin/env python3
"""mds_metrics — capture and render LLM usage metrics per task.

Thin CLI entry point. Shared implementations live in the ``metrics_*`` modules
beside this file; ADE readers live in ``ade/``. Stdlib only (ADR 0001).
"""

import argparse
import sys

from metrics_commands import (
    cmd_doctor,
    cmd_flush,
    cmd_render,
    cmd_rollup,
    cmd_summary,
)

def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="mds_metrics",
        description="Capture and render LLM usage metrics per task.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_flush = sub.add_parser(
        "flush", help="capture new usage into a task's metrics.jsonl")
    p_flush.add_argument("--json", action="store_true",
                         help="JSON output")
    p_flush.add_argument(
        "--source", required=True,
        choices=("opencode", "omp", "claude-code", "copilot-cli", "grok",
                 "vscode", "cursor"))
    p_flush.add_argument("--task", help="task directory path")
    p_flush.add_argument("--worktree", help="task worktree path")
    p_flush.add_argument("--auto", action="store_true",
                         help="resolve task + worktree from the current "
                              "directory (worktree convention)")
    p_flush.add_argument("--workspace", help="workspace root (auto-detected)")
    p_flush.add_argument("--state-file",
                         help="watermark state file (auto-detected)")
    p_flush.add_argument("--opencode-db", help="override opencode.db path")
    p_flush.add_argument("--omp-sessions", help="override omp sessions dir")
    p_flush.add_argument("--claude-projects",
                         help="override claude projects dir")
    p_flush.add_argument("--copilot-db",
                         help="override copilot-cli session-store.db path")
    p_flush.add_argument("--grok-sessions",
                         help="override grok sessions dir")
    p_flush.add_argument("--vscode-sessions",
                         help="override VS Code agentSessionData dir")
    p_flush.add_argument("--copilot-session-state",
                         help="override Copilot session-state dir")
    p_flush.add_argument("--cursor-db", help="override Cursor state.vscdb path")
    p_flush.add_argument("--dry-run", action="store_true")
    p_flush.set_defaults(func=cmd_flush)

    p_render = sub.add_parser(
        "render", help="render metrics.md from metrics.jsonl")
    p_render.add_argument("--task", required=True)
    p_render.add_argument("--json", action="store_true",
                          help="JSON output")
    p_render.set_defaults(func=cmd_render)

    p_summary = sub.add_parser(
        "summary", help="print a compact per-task token summary")
    p_summary.add_argument("--task", required=True)
    p_summary.add_argument("--json", action="store_true", help="JSON output")
    p_summary.set_defaults(func=cmd_summary)

    p_doctor = sub.add_parser("doctor", help="capture health check")
    p_doctor.add_argument("--workspace",
                          help="workspace root (auto-detected)")
    p_doctor.add_argument("--json", action="store_true",
                          help="JSON output")
    p_doctor.set_defaults(func=cmd_doctor)

    p_rollup = sub.add_parser(
        "rollup", help="aggregate all task metrics (CI entry point)")
    p_rollup.add_argument("--repo",
                          help="harness repo path (default: this checkout)")
    p_rollup.add_argument("--out",
                          help="write the rendered report to this file")
    p_rollup.add_argument("--json", action="store_true",
                          help="JSON output")
    p_rollup.set_defaults(func=cmd_rollup)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
