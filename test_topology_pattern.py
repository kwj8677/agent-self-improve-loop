import unittest
from examples.topology_pattern import collector_view, freshness


class TopologyTests(unittest.TestCase):
    now = "2026-01-01T00:03:00Z"
    old = "2026-01-01T00:00:00Z"

    def test_explicit_flag_first(self):
        result = freshness(dict(checked_at=self.now, stale=True, note="offline"), self.now)
        self.assertTrue(result["stale"])
        self.assertIn("offline", result["warn"])

    def test_expiry(self):
        result = freshness(dict(observed_at=self.old, checked_at=self.now, stale=False), self.now)
        self.assertTrue(result["stale"])
        self.assertEqual(result["age_s"], 180.0)
        self.assertEqual(result["basis"], "observed_at")

    def test_future_observation(self):
        now = "2026-01-01T00:05:00Z"
        result = freshness(dict(observed_at="2026-01-01T00:10:00Z"), now)
        self.assertTrue(result["stale"])
        self.assertEqual(result["warn"], "Observation time is in the future")
        for stamp in ("00:05:30", "00:06:00"):
            self.assertFalse(freshness(dict(observed_at="2026-01-01T" + stamp + "Z"), now)["stale"])

    def test_boundary(self):
        self.assertFalse(freshness(dict(checked_at=self.old, stale_after_s=180), self.now)["stale"])

    def test_fallback(self):
        result = freshness(dict(observed_at="?", checked_at=self.now), self.now)
        self.assertEqual(result, dict(age_s=0.0, stale=False, basis="checked_at", warn=None))

    def test_missing_and_invalid(self):
        for row in ({}, dict(checked_at="broken", observed_at=123)):
            result = freshness(row, self.now)
            self.assertTrue(result["stale"])
            self.assertIsNone(result["age_s"])
            self.assertIsNone(result["basis"])

    def test_repeated_failure(self):
        previous = dict(checked_at=self.old, devices=["host-a"])
        failed = collector_view(previous, False, self.now)
        again = collector_view(failed, False, "2026-01-01T00:05:00Z")
        self.assertEqual(again["observed_at"], self.old)
        self.assertEqual(again["devices"], previous["devices"])
        self.assertTrue(again["stale"])
        self.assertEqual(previous["checked_at"], self.old)

    def test_repeated_failure_without_prior_observation(self):
        prev = collector_view({}, False, "2026-01-01T00:00:00Z")
        self.assertIsNone(prev.get("observed_at"))
        now = "2026-01-01T00:01:00Z"
        again = collector_view(prev, False, now)
        self.assertIsNone(again.get("observed_at"))
        self.assertTrue(freshness(again, now)["stale"])

    def test_recovery(self):
        row = collector_view(dict(stale=True, note="offline"), True, self.now)
        self.assertEqual(row["observed_at"], row["checked_at"])
        self.assertNotIn("note", row)
        self.assertFalse(row["stale"])
