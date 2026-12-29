#!/usr/bin/env python3
"""Fixture tests for metrics trigger materialization (stdlib only)."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mds_customize


class CustomizeTriggerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mds-customize-test-"))
        self.harness = self.tmp / "harness"
        self.workspace = self.tmp / "workspace"
        self.workspace.mkdir()
        opencode = self.harness / "triggers" / "opencode"
        omp = self.harness / "triggers" / "omp"
        opencode.mkdir(parents=True)
        omp.mkdir(parents=True)
        (opencode / "index.ts").write_text("export default {}\n")
        (omp / "mds-metrics.ts").write_text("export default () => {}\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_materialize_and_verify_opencode_and_omp(self):
        tools = ["opencode", "omp"]
        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), tools, False)
        self.assertIn("opencode", report)
        self.assertIn("omp", report)
        self.assertTrue((self.workspace / ".opencode" / "plugins" /
                         "mds-metrics" / "index.ts").is_file())
        self.assertTrue((self.workspace / ".omp" / "extensions" /
                         "mds-metrics.ts").is_file())
        self.assertEqual(
            mds_customize.verify_triggers(str(self.workspace), tools), [])

    def test_dry_run_does_not_materialize_triggers(self):
        mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["opencode", "omp"], True)
        self.assertFalse((self.workspace / ".opencode").exists())
        self.assertFalse((self.workspace / ".omp").exists())

    def test_claude_stop_hook_is_idempotent_and_preserves_settings(self):
        home = self.tmp / "home"
        claude = home / ".claude"
        claude.mkdir(parents=True)
        settings_path = claude / "settings.json"
        settings_path.write_text(json.dumps({
            "theme": "auto",
            "hooks": {"Stop": [{"hooks": [{
                "type": "command", "command": "bash other-hook.sh",
            }]}]},
        }))
        with patch.dict(os.environ, {"HOME": str(home)}):
            first = mds_customize._ensure_claude_stop_hook(
                str(self.workspace), False)
            second = mds_customize._ensure_claude_stop_hook(
                str(self.workspace), False)
        self.assertIn("added", first)
        self.assertEqual(second, "already wired")
        settings = json.loads(settings_path.read_text())
        self.assertEqual(settings["theme"], "auto")
        commands = [
            hook.get("command", "")
            for entry in settings["hooks"]["Stop"]
            for hook in entry.get("hooks", [])
        ]
        self.assertIn("bash other-hook.sh", commands)
        self.assertEqual(
            sum("mds_metrics.py" in command for command in commands), 1)

    def test_claude_stop_hook_dry_run_does_not_write(self):
        home = self.tmp / "home"
        (home / ".claude").mkdir(parents=True)
        settings_path = home / ".claude" / "settings.json"
        with patch.dict(os.environ, {"HOME": str(home)}):
            result = mds_customize._ensure_claude_stop_hook(
                str(self.workspace), True)
        self.assertIn("would add", result)
        self.assertFalse(settings_path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
