import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from build.analysis import fn_analysis as fn


class FnAnalysisRefreshTests(unittest.TestCase):
    def profile(self, age=0):
        return SimpleNamespace(
            code="096530",
            financials={"meta": {"unit": 100}},
            data={"fn_analysis": {
                "schema_version": fn.SCHEMA_VERSION,
                "updated": (datetime.now() - timedelta(days=age)).strftime("%Y-%m-%d %H:%M"),
                "financial_statements": {},
                "consensus": {"target_price": [{"date": "2025-01-01", "value": 10}]},
            }},
        )

    @patch.object(fn, "collect_profile_analysis")
    def test_fresh_cache_does_not_download(self, collect):
        changed, error = fn.update_profile_analysis(self.profile())
        self.assertIsNone(error)
        collect.assert_not_called()

    @patch.object(fn, "collect_profile_analysis")
    def test_missing_and_stale_download(self, collect):
        collect.return_value = {
            "schema_version": fn.SCHEMA_VERSION, "updated": "2025-01-02 10:00",
            "consensus": {"target_price": [{"date": "2025-01-01", "value": 20}]},
        }
        for profile in (self.profile(fn.FN_UPDATE_INTERVAL_DAYS),
                        SimpleNamespace(code="096530", financials={"meta": {"unit": 100}}, data={})):
            changed, error = fn.update_profile_analysis(profile)
            self.assertTrue(changed)
            self.assertIsNone(error)
            self.assertEqual(profile.data["fn_analysis"]["updated"], "2025-01-02 10:00")
        self.assertEqual(collect.call_count, 2)

    @patch.object(fn, "collect_profile_analysis", side_effect=RuntimeError("unavailable"))
    def test_failure_preserves_cache(self, collect):
        profile = self.profile(31)
        original = profile.data["fn_analysis"]["updated"]
        _, error = fn.update_profile_analysis(profile)
        self.assertEqual(error, "unavailable")
        self.assertEqual(profile.data["fn_analysis"]["updated"], original)


if __name__ == "__main__":
    unittest.main()
