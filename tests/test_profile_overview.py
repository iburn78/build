import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from build.models.profile import Overview, OVERVIEW_REFRESH_THRES


class OverviewTests(unittest.TestCase):
    @patch("build.models.profile.requests.get")
    def test_empty_overview_records_check_date_and_waits(self, get):
        get.return_value.text = "<html></html>"
        overview = Overview.fetch("096530")
        self.assertEqual(overview.as_of, datetime.now().strftime("%Y-%m-%d"))
        self.assertFalse(overview.needs_refresh())
        overview.updated = (datetime.now() - timedelta(days=OVERVIEW_REFRESH_THRES + 1)).isoformat()
        self.assertTrue(overview.needs_refresh())

    @patch("build.models.profile.requests.get")
    def test_source_date_is_preserved(self, get):
        get.return_value.text = (
            '<div id="bizSummaryDate">[2025/01/02]</div>'
            '<ul id="bizSummaryContent"><li>Business description</li></ul>'
        )
        overview = Overview.fetch("096530")
        self.assertEqual(overview.as_of, "2025-01-02")
        self.assertEqual(overview.desc, "Business description")

    @patch("build.models.profile.requests.get")
    def test_request_failure_propagates(self, get):
        get.return_value.raise_for_status.side_effect = RuntimeError("unavailable")
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            Overview.fetch("096530")


if __name__ == "__main__":
    unittest.main()
