import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ticker import ai, pricing, run, site, sources, subscription_page, subscriptions, util

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-11-26"


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.data.mkdir()
        self.out = Path(tmp.name) / "site"
        shutil.copy(ROOT / "data" / subscriptions.BASELINE, self.data)

    def test_editorial_review_acknowledges_only_the_exact_source_and_update(self):
        cell = {"checked": "2026-11-29", "status": "verified", "value": "Scheduled work is included.",
                "source_url": "https://example.org/official", "reviewed_source_hash": "reviewed-hash", "reviewed_update_id": "reviewed-item"}
        source = {"changed": "2026-11-29", "hash": "reviewed-hash"}
        update = {"date": "2026-11-29", "id": "reviewed-item", "published": "2026-11-29", "title": "Scheduled work"}
        render = lambda: subscription_page.cell_html("claude", cell, source, update, {}, {})
        self.assertIn('data-verified="true"', render())
        self.assertNotIn("Source changed, check", render())
        self.assertNotIn("New update, check", render())
        source["hash"] = "new-source-content"
        self.assertIn("Source changed, check", render())
        self.assertIn('data-verified="false"', render())
        source["hash"] = "reviewed-hash"
        update["id"] = "new-update"
        self.assertIn("New update, check", render())

    def test_watch_dedupes_primary_urls_and_preserves_the_baseline(self):
        baseline_path = self.data / subscriptions.BASELINE
        baseline_bytes = baseline_path.read_bytes()
        baseline, _ = subscriptions.load(self.data)
        self.assertEqual(len(baseline["rows"]), 6)
        self.assertTrue(all(len(row) == 5 for row in baseline["rows"].values()))
        url = baseline["rows"]["price_plans"]["claude"]["source_url"]
        self.assertEqual(url, baseline["rows"]["usage_limits"]["claude"]["source_url"])

        with patch.object(subscriptions, "fetch", return_value="<p>Official plan</p>") as fetch:
            initial = subscriptions.refresh(self.data, [], DAY)
        self.assertLess(initial["source_pages"], 30)
        self.assertEqual(fetch.call_count, initial["source_pages"])
        self.assertEqual([call.args[0] for call in fetch.call_args_list].count(url), 1)
        _, first = subscriptions.load(self.data)
        self.assertNotIn("changed", first["sources"][url])
        self.assertEqual(len(first["sources"][url]["hash"]), 64)

        def fetch_page(target, **kwargs):
            if target == url:
                return "<p>Updated official plan</p>"
            if "10291617" in target:
                raise util.RobotsDisallowed("fixture")
            return "<p>Official plan</p><script>Noise</script>"

        with patch.object(subscriptions, "fetch", side_effect=fetch_page):
            for day in ("2026-11-27", "2026-11-28"):
                self.assertEqual(subscriptions.refresh(self.data, [], day)["failed"], 1)
        _, later = subscriptions.load(self.data)
        self.assertEqual(later["sources"][url]["changed"], "2026-11-27")
        self.assertEqual(later["sources"][url]["checked"], "2026-11-28")
        unavailable = baseline["rows"]["always_on_agent"]["chatgpt"]["source_url"]
        self.assertIn("RobotsDisallowed", later["sources"][unavailable]["error"])
        self.assertEqual(first["sources"][unavailable]["hash"], later["sources"][unavailable]["hash"])
        self.assertEqual(baseline_path.read_bytes(), baseline_bytes)
        site.build(self.data, self.out)
        page = (self.out / "subscriptions.html").read_text()
        self.assertEqual(page.count("Source changed, check"), 2)
        self.assertEqual(page.count("Source scan unavailable"), 1)
        self.assertIn("data-scan-error=", page)


    def test_source_fetch_is_retried_once_before_being_reported_unavailable(self):
        with patch.object(subscriptions, "fetch", side_effect=TimeoutError("slow")) as fetch:
            result = subscriptions.refresh(self.data, [], DAY)
        self.assertEqual(result["failed"], result["source_pages"])
        self.assertEqual(fetch.call_count, result["source_pages"] * 2)
        _, state = subscriptions.load(self.data)
        first = next(iter(state["sources"].values()))
        self.assertIn("after 2 attempts", first["error"])
        self.assertIn("TimeoutError", first["error"])

    def test_source_line_hashes_are_short(self):
        self.assertEqual(subscriptions.line_hashes("one\ntwo"), [subscriptions.hashlib.sha256(b"one").hexdigest()[:16], subscriptions.hashlib.sha256(b"two").hexdigest()[:16]])


    def test_source_normalization_prefers_article_content_and_drops_page_chrome(self):
        raw = """<html><body><nav>Notification: very high wait times</nav><article><h1>Plan facts</h1><p>Included in Pro</p></article><footer>Cookie preferences</footer></body></html>"""
        text = subscriptions.normalize_source(raw)
        self.assertIn("Plan facts", text)
        self.assertIn("Included in Pro", text)
        self.assertNotIn("high wait times", text)
        self.assertNotIn("Cookie preferences", text)
        self.assertIn("high wait times", pricing.normalize(raw))


    def test_relative_update_lines_do_not_flag_source_changes(self):
        with patch.object(subscriptions, "fetch", return_value="Plan facts\nUpdated: 5 days ago"):
            subscriptions.refresh(self.data, [], DAY)
        with patch.object(subscriptions, "fetch", return_value="Plan facts\nUpdated: 6 days ago"):
            subscriptions.refresh(self.data, [], "2026-11-27")
        _, state = subscriptions.load(self.data)
        self.assertTrue(all("changed" not in source for source in state["sources"].values()))

        with patch.object(subscriptions, "fetch", return_value="Plan facts\nNow includes hourly scheduled tasks"):
            subscriptions.refresh(self.data, [], "2026-11-28")
        _, state = subscriptions.load(self.data)
        self.assertTrue(all(source.get("changed") == "2026-11-28" for source in state["sources"].values()))
        self.assertIn("Now includes hourly scheduled tasks", next(iter(state["sources"].values()))["changed_lines"])

    def test_source_changed_flag_links_source_and_holds_clean_new_lines(self):
        self.assertEqual(subscriptions.display_line("- Incident.io"), "Incident.io")
        self.assertEqual(subscriptions.display_line("-"), "")
        self.assertEqual(subscriptions.display_line(subscriptions.display_line("- -15 % off")), "-15 % off")
        self.assertTrue(subscriptions.display_line("word " * 40).endswith("…"))
        baseline, _ = subscriptions.load(self.data)
        url = baseline["rows"]["always_on_agent"]["devin"]["source_url"]
        monitor = {"sources": {url: {
            "hash": "h", "checked": "2026-11-29", "changed": "2026-11-29",
            "changed_lines": ["-", "- A new trigger", "x" * 155 + " cut here"],
        }}}
        (self.data / subscriptions.MONITOR).write_text(json.dumps(monitor))
        site.build(self.data, self.out)
        page = (self.out / "subscriptions.html").read_text()
        flag = page[page.index('<div class="map-flag map-flag-source">'):]
        flag = flag[:flag.index("</div>")]
        self.assertIn(f'<a href="{url}"', flag)
        self.assertIn("<summary>New source lines</summary>", flag)
        self.assertIn("<li>A new trigger</li>", flag)
        self.assertIn("…</li>", flag)
        self.assertNotIn("<li>-", flag)

    def test_source_watch_version_rebase_keeps_open_change_flags(self):
        baseline, _ = subscriptions.load(self.data)
        url = baseline["rows"]["price_plans"]["claude"]["source_url"]
        monitor = {"sources": {url: {
            "hash": "old-hash", "checked": "2026-11-27", "version": 0,
            "changed": "2026-11-27", "changed_lines": ["open line"],
        }}}
        (self.data / subscriptions.MONITOR).write_text(json.dumps(monitor))

        with patch.object(subscriptions, "fetch", return_value="Plan facts"):
            subscriptions.refresh(self.data, [], "2026-11-28")

        _, state = subscriptions.load(self.data)
        source = state["sources"][url]
        self.assertEqual(source["changed"], "2026-11-27")
        self.assertEqual(source["changed_lines"], ["open line"])
        self.assertEqual(source["version"], subscriptions.SOURCE_WATCH_VERSION)

    def test_source_watch_ignores_page_navigation(self):
        page = "<nav>{}</nav><main><nav>On this page</nav><p>Plan facts</p></main><nav>Footer</nav>"
        self.assertEqual(subscriptions.normalize_source(page.format("Databricks")), "Plan facts")
        self.assertEqual(subscriptions.normalize_source(page.format("Databricks<li>Incident.io</li>")), "Plan facts")
        self.assertEqual(subscriptions.normalize_source("<div><nav>Menu</nav><p>Plan facts</p></div>"), "Plan facts")


    def test_chatgpt_always_on_cell_omits_unsupported_active_task_counts(self):
        baseline, _ = subscriptions.load(self.data)
        cell = baseline["rows"]["always_on_agent"]["chatgpt"]
        self.assertNotIn("Go 3", cell["value"])
        self.assertNotIn("Plus 5", cell["value"])
        self.assertNotIn("Pro 15", cell["value"])
        self.assertIn("one-time and recurring tasks", cell["value"])
        self.assertIn("up to once hourly", cell["value"])
        self.assertIn("Go cannot", cell["value"])
        self.assertIn("outside the EEA, UK and Switzerland", cell["value"])
        self.assertIn("30 times per hour and 720 times per day", cell["note"])
        self.assertEqual(cell["checked"], "2026-11-28")

    def test_daily_pipeline_links_a_new_item_to_its_cell_only(self):
        linked = sources.entry("claude-code", "Scheduled tasks", "Set up your work.", "https://example.org/claude", DAY, "fixture")
        ignored = sources.entry("cursor", "Scheduled tasks", "Not a map vendor.", "https://example.org/cursor", DAY, "fixture")
        unrelated = sources.entry("claude-code", "Shell bug", "Fixed a crash.", "https://example.org/other", DAY, "fixture")
        with patch.object(sources, "collect", side_effect=[[linked, unrelated], [ignored], [], []]), \
             patch.object(pricing, "fetch", return_value="Pro $20"), \
             patch.object(subscriptions, "fetch", return_value="Official plan"), \
             patch.object(run, "today", return_value=DAY):
            for expected in (1, 0):
                log = run.run(self.data, self.out, agents=["claude-code", "cursor"], editor=ai.Editor(token=""))
                self.assertEqual(log["subscription_map"]["ticker_matches"], expected)
                self.assertEqual(log["ai_calls"], 0)

        page = (self.out / "subscriptions.html").read_text()
        ticker_day = (self.out / f"day-{DAY}.html").read_text()
        self.assertEqual(page.count('class="map-cell"'), 30)
        self.assertEqual(page.count("New update, check"), 1)
        self.assertIn(f'href="day-{DAY}.html#item-{linked["id"]}"', page)
        self.assertIn(f'id="item-{linked["id"]}"', ticker_day)
        self.assertIn('href="subscriptions.html"', ticker_day)
        self.assertIn('data-vendor="claude" data-status="verified" data-verified="false"', page)
        self.assertIn(f'data-review-date="{DAY}"', page)
        self.assertIn('data-baseline-checked="2026-11-25"', page)
        self.assertIn('data-value="Pro, Max and Ultra: Claude Code cloud scheduled tasks run without an open session."', page)
        for url in ("https://help.openai.com/en/articles/9793128-about-chatgpt-pro-tiers",
                    "https://openai.com/index/introducing-chatgpt-go/"):
            self.assertIn(f'data-map-source href="{url}"', page)

    def test_baseline_grok_evidence_is_scoped_to_the_checked_tiers(self):
        baseline, _ = subscriptions.load(self.data)
        tiers = baseline["meta"]["tiers"]["grok"]
        for row in ("top_model_access", "coding_agent"):
            status = baseline["rows"][row]["grok"]["status"]
            evidence = subscription_page.tier_evidence(row, "grok", status, tiers)
            self.assertTrue(all(evidence[tier] == "not checked" for tier in tiers["legacy"]))
            self.assertEqual(evidence["The X Subscription Premium"], "conditional")
        status = baseline["rows"]["always_on_agent"]["grok"]["status"]
        evidence = subscription_page.tier_evidence("always_on_agent", "grok", status, tiers)
        self.assertEqual(evidence["SuperGrok Lite"], "not included")
        self.assertEqual(evidence["SuperGrok Heavy"], "conditional")

    def test_baseline_top_model_access_is_tier_scoped_from_official_entitlements(self):
        baseline, _ = subscriptions.load(self.data)
        row = baseline["rows"]["top_model_access"]
        claude = subscription_page.tier_evidence("top_model_access", "claude", row["claude"]["status"], baseline["meta"]["tiers"]["claude"], row["claude"])
        gemini = subscription_page.tier_evidence("top_model_access", "gemini", row["gemini"]["status"], baseline["meta"]["tiers"]["gemini"], row["gemini"])
        chatgpt = subscription_page.tier_evidence("top_model_access", "chatgpt", row["chatgpt"]["status"], baseline["meta"]["tiers"]["chatgpt"], row["chatgpt"])
        values = subscription_page.tier_values("claude", row["claude"], baseline["meta"]["tiers"]["claude"])
        self.assertEqual(claude["Claude Pro"], "not included")
        self.assertIn("paid usage credits", values["Claude Pro"])
        self.assertEqual(claude["Claude Max (formerly Max 5×)"], "verified")
        self.assertEqual(gemini["Google AI Plus"], "not included")
        self.assertEqual(gemini["Google AI Pro"], "conditional")
        self.assertEqual(chatgpt["ChatGPT Go"], "not included")
        self.assertEqual(chatgpt["ChatGPT Plus"], "conditional")

    def test_local_codex_is_included_without_promoting_its_cloud_caveats(self):
        baseline, _ = subscriptions.load(self.data)
        tiers = baseline["meta"]["tiers"]["chatgpt"]
        cell = baseline["rows"]["coding_agent"]["chatgpt"]
        evidence = subscription_page.tier_evidence("coding_agent", "chatgpt", cell["status"], tiers, cell)
        values = subscription_page.tier_values("chatgpt", cell, tiers)
        self.assertEqual(evidence["ChatGPT Go"], "verified")
        self.assertEqual(evidence["ChatGPT Plus"], "verified")
        self.assertEqual(evidence["ChatGPT Pro 500"], "verified")
        self.assertIn("Codex Cloud is not included with Go", values["ChatGPT Go"])
        self.assertIn("eligible Plus accounts", values["ChatGPT Plus"])
        self.assertIn("Codex Cloud are included", values["ChatGPT Pro 500"])
        for tier in ("ChatGPT Pro 100", "ChatGPT Pro 200", "ChatGPT Pro 500"):
            self.assertIn("subject to rollout and workspace settings", values[tier])
        self.assertEqual(cell["checked"], "2026-11-28")

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the browser comparison rules")
    def test_stack_comparison(self):
        subprocess.run(["node", "--test", "tests/subscriptions.test.cjs"], cwd=ROOT, check=True, capture_output=False)
