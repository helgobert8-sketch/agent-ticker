import unittest

from ticker.site import telemetry_html


class TelemetryTests(unittest.TestCase):
    def test_code_push_collection_is_reported_as_a_collection(self):
        collected = {"date": "2026-11-27", "started": "2026-11-27T08:35:00Z",
                     "trigger": "schedule", "sources": {"a": {"ok": True}, "b": {"ok": False}}, "new": 7}
        push_collection = {"date": "2026-11-28", "trigger": "push", "sources": {"a": {"ok": True}}, "new": 99}
        result = telemetry_html([collected, push_collection])
        self.assertIn("2026-11-28", result)
        self.assertIn("99<span> changes", result)
        self.assertIn("code push", result)

    def test_empty_log_does_not_imply_success(self):
        self.assertIn("No collection run recorded", telemetry_html([]))

    def test_successful_read_with_warning_still_points_to_log(self):
        result = telemetry_html([{"date": "2026-11-28", "trigger": "workflow_dispatch", "new": 0,
                                  "sources": {"a": {"ok": True, "warning": "0 items"}}}])
        self.assertIn("check run log", result)
        self.assertIn("manual start", result)

    def test_trigger_text_is_escaped(self):
        result = telemetry_html([{"date": "2026-11-28", "trigger": "<script>", "sources": {"a": {"ok": True}}}])
        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)
