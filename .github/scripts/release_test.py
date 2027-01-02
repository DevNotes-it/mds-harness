#!/usr/bin/env python3
import unittest
from pathlib import Path
from unittest.mock import patch

import release


def commit(subject, body=""):
    return release.changelog.parse_commit(subject, body)


class ReleasePlannerTests(unittest.TestCase):
    def test_breaking_change_requires_major(self):
        commits = [commit("feat: add API"), commit("fix!: change behavior")]
        self.assertEqual(release.bump_for(commits), "major")

    def test_breaking_footer_requires_major(self):
        commits = [commit("feat: add API", "BREAKING CHANGE: old API removed")]
        self.assertEqual(release.bump_for(commits), "major")

    def test_breaking_footer_is_included_in_notes(self):
        item = commit(
            "feat: add API",
            "BREAKING CHANGE: remove the old API\nmigrate to /v2\nSigned-off-by: Test User",
        )
        item["hash"] = "abc1234"
        notes = release.changelog.render_markdown(release.group_for_release([item]))
        self.assertIn("## Breaking Changes", notes)
        self.assertIn("remove the old API\n  migrate to /v2", notes)
        self.assertNotIn("Signed-off-by", notes)

    def test_footer_separators_preserve_urls_and_hash_metadata(self):
        item = commit(
            "feat: add API",
            "BREAKING CHANGE: remove the old API; see https://example.com/migration\n"
            "migrate to /v2\nRefs #123",
        )
        item["hash"] = "abc1234"
        notes = release.changelog.render_markdown(release.group_for_release([item]))
        self.assertIn("https://example.com/migration", notes)
        self.assertIn("migrate to /v2", notes)
        self.assertNotIn("Refs #123", notes)

    def test_feature_requires_minor(self):
        commits = [commit("fix: correct bug"), commit("feat(api): add endpoint")]
        self.assertEqual(release.bump_for(commits), "minor")

    def test_fix_requires_patch(self):
        self.assertEqual(release.bump_for([commit("fix: correct bug")]), "patch")

    def test_docs_and_chores_do_not_trigger_release(self):
        commits = [commit("docs: update guide"), commit("chore: clean up")]
        self.assertIsNone(release.bump_for(commits))

    def test_version_bumps(self):
        self.assertEqual(release.next_version("v1.2.3", "major"), "v2.0.0")
        self.assertEqual(release.next_version("v1.2.3", "minor"), "v1.3.0")
        self.assertEqual(release.next_version("v1.2.3", "patch"), "v1.2.4")
        self.assertEqual(release.next_version(None, "minor"), "v0.1.0")

    def test_unreachable_higher_tag_blocks_lower_plan(self):
        def fake_git(repo, *args):
            if args[:3] == ("tag", "--list", "--merged"):
                return "v1.0.0\n"
            if args[0] == "log":
                return "full\x1fshort\x1ffix: correct bug\x1f\x1e"
            if args == ("tag", "--list"):
                return "v1.0.0\nv2.0.0\n"
            raise AssertionError(args)

        with patch("release.git", side_effect=fake_git):
            with self.assertRaises(release.PlanError):
                release.plan_release("repo")

    def test_non_conventional_commits_do_not_affect_bump(self):
        output = (
            "full\x1fshort\x1fnot a conventional commit\x1fbody\x1e"
            "full2\x1fshort2\x1ffeat: add feature\x1f\x1e"
        )
        with patch("release.git", return_value=output):
            commits = release.commits_since("repo", "v1.0.0")
        self.assertEqual(len(commits), 2)
        self.assertEqual(release.bump_for(commits), "minor")

    def test_non_conventional_breaking_footer_stays_in_other(self):
        commits = [
            commit("not a conventional commit", "BREAKING CHANGE: removed API\nmigrate to /v2")
        ]
        commits[0]["hash"] = "abc1234"
        self.assertIsNone(release.bump_for(commits))
        grouped = release.group_for_release(commits)
        self.assertEqual(list(grouped), [release.changelog.OTHER])
        notes = release.changelog.render_markdown(grouped)
        self.assertIn("removed API\n  migrate to /v2", notes)
        self.assertNotIn("## Breaking Changes", notes)

    def test_multiple_breaking_footers_are_preserved(self):
        item = commit(
            "feat: add API",
            "BREAKING CHANGE: first change\nSigned-off-by: Test User\n"
            "BREAKING CHANGE: second change\nmigrate to /v2",
        )
        item["hash"] = "abc1234"
        notes = release.changelog.render_markdown(release.group_for_release([item]))
        self.assertIn("first change", notes)
        self.assertIn("second change\n  migrate to /v2", notes)
        self.assertNotIn("Signed-off-by", notes)

    def test_fenced_breaking_example_does_not_trigger_major(self):
        item = commit(
            "fix: correct bug",
            "```text\nBREAKING CHANGE: illustration only\n```",
        )
        self.assertFalse(item["breaking"])
        self.assertEqual(release.bump_for([item]), "patch")

    def test_long_fences_ignore_shorter_nested_fences(self):
        for marker in ("`", "~"):
            with self.subTest(marker=marker):
                item = commit(
                    "fix: correct bug",
                    f"{marker * 4}text\n{marker * 3}\n"
                    "BREAKING CHANGE: illustration only\n"
                    f"{marker * 4}",
                )
                self.assertFalse(item["breaking"])
                self.assertEqual(release.bump_for([item]), "patch")

    def test_release_rechecks_main_before_publishing(self):
        workflow = (Path(__file__).parents[1] / "workflows/release.yml").read_text()
        release_step = workflow.split(
            "      - name: Create tag and GitHub release", 1
        )[1]
        self.assertLess(
            release_step.index("git fetch origin main"),
            release_step.index("gh release create"),
        )
        self.assertIn(
            'if [ "$GITHUB_SHA" != "$(git rev-parse origin/main)" ]', release_step
        )


if __name__ == "__main__":
    unittest.main()
