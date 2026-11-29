import unittest

from ticker.site import telemetry_html


class TelemetryTests(unittest.TestCase):
    def test_code_rebuild_does_not_claim_it_collected_sources(self):
        collected = {"date": "2026-11-27", "started": "2026-11-27T08:35:00Z",
                     "trigger": "schedule", "sources": {"a": {"ok": True}, "b": {"ok": False}}, "new": 7}
        rebuild = {"date": "2026-11-28", "trigger": "push", "sources": {"a": {"ok": True}}, "new": 99}
        result = telemetry_html([collected, rebuild])
        self.assertIn("2026-11-27 08:35", result)
        self.assertIn("1<span> / 2", result)
        self.assertIn("07<span> changes", result)
        self.assertIn("scheduled", result)
        self.assertIn("check run log", result)
        self.assertNotIn("2026-11-28", result)
        self.assertNotIn("99", result)

    def test_empty_and_rebuild_only_logs_do_not_imply_success(self):
        for runs in ([], [{"date": "2026-11-28", "trigger": "push", "sources": {"a": {"ok": True}}}]):
            self.assertIn("No collection run recorded", telemetry_html(runs))

    def test_successful_read_with_warning_still_points_to_log(self):
        result = telemetry_html([{"date": "2026-11-28", "trigger": "workflow_dispatch", "new": 0,
                                  "sources": {"a": {"ok": True, "warning": "0 items"}}}])
        self.assertIn("check run log", result)
        self.assertIn("manual start", result)

    def test_trigger_text_is_escaped(self):
        result = telemetry_html([{"date": "2026-11-28", "trigger": "<script>", "sources": {"a": {"ok": True}}}])
        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)
