#!/usr/bin/env python3
"""Unit tests for osm_digest's pure functions. No network: run with `python3 osm_digest_test.py`."""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import osm_digest as osm  # noqa: E402

NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc)


def repo(name, days_ago, fork=False, archived=False):
    pushed = (NOW - dt.timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {"nameWithOwner": name, "pushedAt": pushed, "isFork": fork, "isArchived": archived}


class ActiveRepos(unittest.TestCase):
    def test_recent_own_repos_only(self):
        repos = [repo("o/new", 1), repo("o/old", 90), repo("o/fork", 1, fork=True), repo("o/arch", 1, archived=True)]
        self.assertEqual([r["nameWithOwner"] for r in osm.active_repos(repos, NOW, 30)], ["o/new"])

    def test_include_and_exclude_win(self):
        repos = [repo("o/old", 90), repo("o/new", 1)]
        got = osm.active_repos(repos, NOW, 30, include=["o/old"], exclude=["o/new"])
        self.assertEqual([r["nameWithOwner"] for r in got], ["o/old"])

    def test_missing_push_time_is_not_active(self):
        self.assertEqual(osm.active_repos([{"nameWithOwner": "o/x", "pushedAt": None}], NOW, 30), [])


class ChecksState(unittest.TestCase):
    def test_any_failure_is_failing(self):
        rollup = [{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}, {"status": "IN_PROGRESS"}]
        self.assertEqual(osm.checks_state(rollup), "failing")

    def test_pending_beats_passing(self):
        self.assertEqual(osm.checks_state([{"conclusion": "SUCCESS"}, {"status": "QUEUED"}]), "pending")

    def test_status_contexts(self):
        self.assertEqual(osm.checks_state([{"state": "SUCCESS"}]), "passing")
        self.assertEqual(osm.checks_state([{"state": "ERROR"}]), "failing")

    def test_no_checks(self):
        self.assertEqual(osm.checks_state([]), "none")
        self.assertEqual(osm.checks_state(None), "none")


class FailingWorkflows(unittest.TestCase):
    def test_only_the_latest_run_per_workflow_counts(self):
        runs = [
            {"workflowName": "CI", "conclusion": "failure", "createdAt": "2026-12-09T00:00:00Z"},
            {"workflowName": "CI", "conclusion": "success", "createdAt": "2026-12-10T00:00:00Z"},
            {"workflowName": "Release", "conclusion": "failure", "createdAt": "2026-12-08T00:00:00Z"},
        ]
        self.assertEqual([r["workflowName"] for r in osm.failing_workflows(runs)], ["Release"])


class NewVersions(unittest.TestCase):
    def test_changed_and_first_seen(self):
        got = osm.new_versions({"a": "2.0", "b": "1.0", "c": "3.1"}, {"a": "1.9", "b": "1.0"})
        self.assertEqual(got, {"a": ("1.9", "2.0"), "c": (None, "3.1")})


class Bots(unittest.TestCase):
    def test_bot_logins(self):
        self.assertTrue(osm.is_bot("dependabot[bot]"))
        self.assertTrue(osm.is_bot("app/renovate"))
        self.assertFalse(osm.is_bot("someone"))
        self.assertFalse(osm.is_bot(None))


class Config(unittest.TestCase):
    def test_defaults_without_a_file(self):
        self.assertEqual(osm.load_config(Path("/nonexistent/config.json")), osm.DEFAULTS)

    def test_unknown_keys_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            p.write_text(json.dumps({"since_days": 3, "bogus": 1}))
            cfg = osm.load_config(p)
            self.assertEqual(cfg["since_days"], 3)
            self.assertNotIn("bogus", cfg)


class Render(unittest.TestCase):
    def test_empty_digest_says_so(self):
        d = {"generated": "2026-12-10T12:00+00:00", "owners": ["o"], "active_repos": [],
             "needs_action": {"my_prs": [], "review_requested": []}, "community": {"issues": [], "prs": []},
             "failing_ci": [], "waiting_on_others": [], "upstream": {}, "upstream_current": {}, "notes": []}
        text = osm.render(d, 7)
        self.assertIn("## Needs action\n- nothing", text)
        self.assertIn("not configured", text)
        self.assertNotIn("## Notes", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
