#!/usr/bin/env python3
"""Fixture tests for metrics trigger materialization (stdlib only)."""

import json
import os
import shlex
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
        self.home = self.tmp / "home"
        self.workspace.mkdir()
        self.home.mkdir()
        home_patch = patch.dict(os.environ, {"HOME": str(self.home)})
        home_patch.start()
        self.addCleanup(home_patch.stop)
        opencode = self.harness / "triggers" / "opencode"
        omp = self.harness / "triggers" / "omp"
        opencode.mkdir(parents=True)
        omp.mkdir(parents=True)
        (opencode / "index.ts").write_text(
            "export const opencodeTrigger = true\n")
        (omp / "mds-metrics.ts").write_text(
            "export const ompTrigger = true\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def omp_dest(self):
        return self.home / ".omp" / "agent" / "extensions" / "mds-metrics.ts"

    def test_materialize_and_verify_opencode_and_omp(self):
        tools = ["opencode", "omp"]
        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), tools, False)
        self.assertIn("opencode", report)
        self.assertIn("omp", report)
        self.assertTrue((self.workspace / ".opencode" / "plugins" /
                         "mds-metrics" / "index.ts").is_file())
        self.assertTrue(self.omp_dest().is_file())
        self.assertEqual(
            mds_customize.verify_triggers(
                str(self.workspace), tools, str(self.harness)), [])

    def test_dry_run_does_not_materialize_triggers(self):
        mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["opencode", "omp"], True)
        self.assertFalse((self.workspace / ".opencode").exists())
        self.assertFalse(self.home.joinpath(".omp").exists())

    def test_symlinked_opencode_parent_is_not_written_through(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        victim = outside / "keep"
        victim.write_text("keep me\n")
        (self.workspace / ".opencode").symlink_to(
            outside, target_is_directory=True)

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["opencode"], False)

        self.assertTrue(report["opencode"].startswith("conflict:"))
        self.assertEqual(victim.read_text(), "keep me\n")
        self.assertFalse((outside / "plugins").exists())

    def test_symlinked_omp_destination_is_not_overwritten(self):
        victim = self.tmp / "omp-victim"
        victim.write_text("victim\n")
        extensions = self.home / ".omp" / "agent" / "extensions"
        extensions.mkdir(parents=True)
        (extensions / "mds-metrics.ts").symlink_to(victim)

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["omp"], False)

        self.assertTrue(report["omp"].startswith("conflict:"))
        self.assertEqual(victim.read_text(), "victim\n")

    def test_dry_run_detects_symlinked_plugin_file(self):
        plugin = (self.workspace / ".opencode" / "plugins" /
                  "mds-metrics")
        plugin.mkdir(parents=True)
        victim = self.tmp / "plugin-victim"
        victim.write_text("victim\n")
        (plugin / "index.ts").symlink_to(victim)

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["opencode"], True)

        self.assertTrue(report["opencode"].startswith("conflict:"))
        self.assertEqual(victim.read_text(), "victim\n")
        self.assertTrue((plugin / "index.ts").is_symlink())

    def test_deselection_does_not_follow_symlinked_parent(self):
        outside = self.tmp / "outside-opencode"
        plugin = outside / "plugins" / "mds-metrics"
        plugin.mkdir(parents=True)
        victim = plugin / "index.ts"
        victim.write_text("user trigger\n")
        (self.workspace / ".opencode").symlink_to(
            outside, target_is_directory=True)

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), [], False)

        self.assertTrue(report["opencode"].startswith("conflict:"))
        self.assertEqual(victim.read_text(), "user trigger\n")

    def test_claude_command_is_shell_quoted(self):
        workspace = self.tmp / "work'space"
        workspace.mkdir()
        claude = self.home / ".claude"
        claude.mkdir()
        result = mds_customize._ensure_claude_stop_hook(str(workspace), False)
        self.assertIn("added", result)
        settings = json.loads(
            (claude / "settings.json").read_text())
        command = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
        tokens = shlex.split(command)
        expected_tool = str(workspace / ".mds-harness" / ".agents" /
                            "tools" / "metrics" / "mds_metrics.py")
        self.assertEqual(tokens[:2], ["python3", expected_tool])
        self.assertEqual(tokens[2:7],
                         ["flush", "--source", "claude-code", "--auto",
                          "2>/dev/null"])

    def test_multiple_workspaces_each_get_an_exact_hook(self):
        claude = self.home / ".claude"
        claude.mkdir()
        workspace_a = self.tmp / "workspace-a"
        workspace_b = self.tmp / "workspace-b"
        workspace_a.mkdir()
        workspace_b.mkdir()

        first = mds_customize._ensure_claude_stop_hook(str(workspace_a), False)
        second = mds_customize._ensure_claude_stop_hook(str(workspace_b), False)
        self.assertIn("added", first)
        self.assertIn("added", second)

        settings = json.loads((claude / "settings.json").read_text())
        commands = [
            hook["command"]
            for entry in settings["hooks"]["Stop"]
            for hook in entry.get("hooks", [])
            if "mds_metrics.py" in hook.get("command", "")
        ]
        self.assertEqual(len(commands), 2)
        self.assertEqual(
            mds_customize.verify_triggers(
                str(workspace_b), ["claude-code"], str(self.harness)), [])
        self.assertEqual(
            mds_customize.verify_triggers(
                str(workspace_a), ["claude-code"], str(self.harness)), [])

    def test_verification_rejects_garbage_and_substring_hooks(self):
        opencode_dest = (self.workspace / ".opencode" / "plugins" /
                         "mds-metrics" / "index.ts")
        opencode_dest.parent.mkdir(parents=True)
        opencode_dest.write_text("garbage\n")
        self.omp_dest().parent.mkdir(parents=True, exist_ok=True)
        self.omp_dest().write_text("echo mds_metrics.py\n")
        claude = self.home / ".claude"
        claude.mkdir()
        (claude / "settings.json").write_text(json.dumps({
            "hooks": {"Stop": [{"hooks": [{
                "type": "command",
                "command": "echo mds_metrics.py",
            }]}]},
        }))

        issues = mds_customize.verify_triggers(
            str(self.workspace),
            ["opencode", "omp", "claude-code"],
            str(self.harness))

        self.assertEqual(len(issues), 3)
        self.assertTrue(any("opencode trigger" in issue for issue in issues))
        self.assertTrue(any("omp trigger" in issue for issue in issues))
        self.assertTrue(any("Stop hook not wired" in issue
                            for issue in issues))

    def test_claude_exact_hook_removes_legacy_duplicate(self):
        claude = self.home / ".claude"
        claude.mkdir()
        settings_path = claude / "settings.json"
        legacy = mds_customize._legacy_claude_hook_command(str(self.workspace))
        exact = mds_customize._claude_hook_command(str(self.workspace))
        settings_path.write_text(json.dumps({
            "hooks": {"Stop": [{"hooks": [
                {"type": "command", "command": legacy},
                {"type": "command", "command": exact},
            ]}]},
        }))

        result = mds_customize._ensure_claude_stop_hook(
            str(self.workspace), False)

        self.assertIn("removed duplicate legacy", result)
        commands = [
            hook["command"]
            for entry in json.loads(settings_path.read_text())
            ["hooks"]["Stop"]
            for hook in entry["hooks"]
        ]
        self.assertEqual(commands.count(exact), 1)
        self.assertNotIn(legacy, commands)

    def test_claude_settings_null_shapes_are_normalized_without_crash(self):
        claude = self.home / ".claude"
        claude.mkdir()
        settings_path = claude / "settings.json"
        for payload in (
                {"hooks": None},
                {"hooks": {"Stop": None}},
                {"hooks": {"Stop": [{"hooks": None}]}},
        ):
            with self.subTest(payload=payload):
                settings_path.write_text(json.dumps(payload))
                result = mds_customize._ensure_claude_stop_hook(
                    str(self.workspace), False)
                self.assertIn("added", result)
                normalized = json.loads(settings_path.read_text())
                self.assertIsInstance(normalized["hooks"], dict)
                self.assertIsInstance(normalized["hooks"]["Stop"], list)

    def test_claude_top_level_list_is_a_conflict(self):
        claude = self.home / ".claude"
        claude.mkdir()
        settings_path = claude / "settings.json"
        settings_path.write_text("[]")
        result = mds_customize._ensure_claude_stop_hook(
            str(self.workspace), False)
        self.assertTrue(result.startswith("conflict:"))
        self.assertEqual(settings_path.read_text(), "[]")

    def test_deselection_removes_only_unmodified_managed_triggers(self):
        claude = self.home / ".claude"
        claude.mkdir()
        mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace),
            ["opencode", "omp", "claude-code"], False)
        self.assertTrue((self.workspace / ".opencode" / "plugins" /
                         "mds-metrics" / "index.ts").is_file())
        self.assertTrue(self.omp_dest().is_file())

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), [], False)

        self.assertFalse((self.workspace / ".opencode" / "plugins" /
                          "mds-metrics").exists())
        self.assertFalse(self.omp_dest().exists())
        self.assertNotIn("mds_metrics.py",
                         (claude / "settings.json").read_text())
        self.assertEqual(report["opencode"], "removed")
        self.assertTrue(report["omp"].startswith("removed "))
        self.assertIn("removed", report["claude-code"])

    def test_deselection_refuses_to_remove_modified_omp_trigger(self):
        mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), ["omp"], False)
        self.omp_dest().write_text("user modified\n")

        report = mds_customize.materialize_triggers(
            str(self.harness), str(self.workspace), [], False)

        self.assertTrue(report["omp"].startswith("conflict:"))
        self.assertEqual(self.omp_dest().read_text(), "user modified\n")

    def test_claude_stop_hook_is_idempotent_and_preserves_settings(self):
        home = self.home
        claude = home / ".claude"
        claude.mkdir(parents=True)
        settings_path = claude / "settings.json"
        settings_path.write_text(json.dumps({
            "theme": "auto",
            "hooks": {"Stop": [{"hooks": [{
                "type": "command", "command": "bash other-hook.sh",
            }]}]},
        }))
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

    def test_claude_legacy_hook_is_replaced_not_duplicated(self):
        claude = self.home / ".claude"
        claude.mkdir()
        settings_path = claude / "settings.json"
        legacy = mds_customize._legacy_claude_hook_command(str(self.workspace))
        settings_path.write_text(json.dumps({
            "hooks": {"Stop": [{"hooks": [{
                "type": "command", "command": legacy,
            }]}]},
        }))

        result = mds_customize._ensure_claude_stop_hook(
            str(self.workspace), False)

        self.assertIn("updated legacy", result)
        commands = [
            hook["command"]
            for entry in json.loads(settings_path.read_text())
            ["hooks"]["Stop"]
            for hook in entry["hooks"]
        ]
        self.assertEqual(commands.count(
            mds_customize._claude_hook_command(str(self.workspace))), 1)
        self.assertNotIn(legacy, commands)

    def test_claude_stop_hook_dry_run_does_not_write(self):
        home = self.home
        (home / ".claude").mkdir(parents=True)
        settings_path = home / ".claude" / "settings.json"
        result = mds_customize._ensure_claude_stop_hook(
            str(self.workspace), True)
        self.assertIn("would add", result)
        self.assertFalse(settings_path.exists())

    def test_verify_rejects_symlinked_effective_file(self):
        source = self.tmp / "effective-command.md"
        source.write_text("# command\n")
        agents = self.workspace / ".agents" / "commands"
        agents.mkdir(parents=True)
        target = self.tmp / "effective-target.md"
        target.write_text("# command\n")
        (agents / "command.md").symlink_to(target)

        issues = mds_customize.verify(
            {"commands/command.md": str(source)},
            str(self.workspace), [], [])

        self.assertTrue(any("symlink" in issue for issue in issues))

    def test_materialize_reports_trigger_conflicts_in_exit_status(self):
        (self.harness / ".agents").mkdir()
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.workspace / ".opencode").symlink_to(
            outside, target_is_directory=True)
        argv = [
            "mds-customize", "--harness", str(self.harness),
            "--workspace", str(self.workspace), "--tools", "opencode",
        ]
        with patch("sys.argv", argv):
            rc = mds_customize.main()
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
