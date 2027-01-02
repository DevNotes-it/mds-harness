#!/usr/bin/env python3
import unittest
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
        commits = [commit("not a conventional commit", "BREAKING CHANGE: removed API")]
        self.assertIsNone(release.bump_for(commits))
        grouped = release.group_for_release(commits)
        self.assertEqual(list(grouped), [release.changelog.OTHER])


if __name__ == "__main__":
    unittest.main()
