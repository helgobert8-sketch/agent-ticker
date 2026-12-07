import io
import json
import os
import tempfile
import re
import unittest
from unittest import mock

from ticker import ai, pricing, run, site, sources, util

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


FAKE = {
    "devin": lambda: sources.parse_devin(fixture("devin_release_notes.md")),
    "grok": lambda: sources.parse_xai(fixture("xai_release_notes.md"), year_hint=2026),
    "cursor": lambda: sources.parse_cursor(fixture("cursor_rss.xml")),
    "gemini": lambda: sources.parse_antigravity(fixture("antigravity_changelog.md")),
    "claude-code": lambda: sources.parse_github_atom("claude-code", fixture("claude_code_releases.atom")),
    "codex": lambda: sources.parse_github_atom("codex", fixture("codex_releases.atom")),
}


class ParserTests(unittest.TestCase):
    def test_devin_has_dated_items(self):
        items = FAKE["devin"]()
        self.assertGreater(len(items), 10)
        self.assertTrue(all(len(e["published"]) == 10 for e in items))
        self.assertEqual(items[0]["published"], "2026-11-23")

    def test_categories_follow_the_title(self):
        cat = ai.heuristic_category
        self.assertEqual(cat("Artifacts Rail Beside the Chat", "Plan, citations and pricing tabs move"), "feature")
        self.assertEqual(cat("Shareable environments available", "admins can remove access"), "feature")
        self.assertEqual(cat("grok-imagine-image-quality retired", "same price"), "deprecation")
        self.assertEqual(cat("Grok Voice 3.0 is available", ""), "model")
        self.assertEqual(cat("New ACU pricing for teams", ""), "pricing")
        self.assertEqual(cat("Claude Code 2.1.317", "What's changed:\n• Added a warning\n• Fixed a crash"), "feature")
        self.assertEqual(cat("Claude Code 2.1.318", "• Fixed a crash\n• Fixed a hang"), "fix")
        self.assertEqual(ai.heuristic_takeaway({"title": "Codex CLI 0.1", "body": "Chores:\n• Bump deps\nFull Changelog: x"}), "Bump deps")

    def test_markdown_keeps_identifiers(self):
        self.assertEqual(util.md_to_text("Set `CLAUDE_CODE_X` or oidc.groups\\_jsonpath, **bold** and _em_"),
                         "Set CLAUDE_CODE_X or oidc.groups_jsonpath, bold and em")

    def test_release_markdown_is_plain_text(self):
        body = sources.parse_github_atom("codex", fixture("codex_releases.atom"))[0]["body"]
        self.assertNotIn("## ", body)
        body = sources.parse_github_atom("codex", "<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>rust-v1.0.0</title>"
            "<link href='https://x'/><updated>2026-11-24T00:00:00Z</updated><content>## Fixes\n- keep oidc.groups_jsonpath intact in the notes</content></entry></feed>")[0]["body"]
        self.assertIn("• keep oidc.groups_jsonpath intact", body)
        self.assertIn("- Pro $20", pricing.normalize("- Pro $20 per month"))
        md = '# Plans\n<td style="text-align:center">250 credits</td>\n<PricingCard price="$20" />'
        self.assertEqual(pricing.normalize(md), '# Plans\n250 credits\n<PricingCard price="$20" />')

    def test_devin_bold_titles(self):
        items = FAKE["devin"]()
        titles = {e["title"] for e in items}
        self.assertIn("Paste videos into session chat", titles)
        self.assertIn("German UI Language", titles)
        self.assertNotIn("Sessions & Workspace", titles)
        self.assertNotIn("Introducing Access and Sharing", titles)
        scm = next(e for e in items if e["title"] == "SCM access mismatch checker")
        self.assertIn("off by default", scm["body"])
        self.assertEqual({e["published"] for e in items if e["title"] == "German UI Language"}, {"2026-11-13"})

    def test_xai_newest_month_from_last_year(self):
        items = sources.parse_xai(fixture("xai_release_notes.md"), year_hint=2027, month_hint=1)
        self.assertEqual(items[0]["published"], "2026-11-01")

    def test_xai_months_and_years(self):
        items = FAKE["grok"]()
        self.assertEqual(items[0]["published"], "2026-11-01")
        self.assertTrue(any(e["published"].startswith("2025-") for e in items))
        self.assertTrue(all(e["date_precision"] == "month" for e in items))

    def test_cursor_rss(self):
        items = FAKE["cursor"]()
        self.assertEqual(items[0]["title"], "Voice Chat with Agents")
        self.assertIn("voice", items[0]["body"].lower())

    def test_github_atom_skips_prereleases(self):
        items = FAKE["codex"]()
        self.assertTrue(items)
        self.assertFalse(any("alpha" in e["title"] for e in items))

    def test_github_api(self):
        payload = json.dumps([
            {"tag_name": "rust-v1.0.0", "prerelease": False, "body": "## New\n- Added a long enough feature description here", "html_url": "u", "url": "a", "published_at": "2026-11-20T10:00:00Z"},
            {"tag_name": "rust-v1.1.0-alpha.1", "prerelease": True, "body": "x" * 100, "html_url": "u", "url": "a", "published_at": "2026-11-21T10:00:00Z"},
        ])
        items = sources.parse_github_api("codex", payload)
        self.assertEqual([e["title"] for e in items], ["Codex CLI 1.0.0"])

    def test_antigravity_releases_are_grouped_by_product(self):
        items = FAKE["gemini"]()
        self.assertEqual([e["title"] for e in items], ["Antigravity App 2.36.0", "Antigravity App 2.35.2", "Antigravity CLI 1.5.16", "Antigravity IDE Extensions 1.20.0"])
        self.assertEqual(items[0]["published"], "2026-11-22")
        self.assertEqual(items[0]["url"], "https://antigravity.google/releases?tab=hub&version=2.36.0")
        self.assertIn("floating composer", items[0]["body"])
        cli = next(e for e in items if e["title"] == "Antigravity CLI 1.5.16")
        payload = json.dumps([{"tag_name": "1.5.16", "prerelease": False, "body": "## New\n- Added a long enough feature description here", "html_url": "u", "url": "a", "published_at": "2026-11-20T10:00:00Z"}])
        self.assertEqual(sources.parse_github_api("gemini", payload)[0]["id"], cli["id"])

    def test_antigravity_ide_versions_are_unique_per_platform_link(self):
        md = """## IDE Extensions

### [v1.5.0](/docs/ide/extensions/vscode)

November 10, 2026

### VS Code release

Adds one editor integration fix.

### [v1.5.0](/docs/ide/extensions/jetbrains)

November 10, 2026

### JetBrains release

Adds another editor integration fix.
"""
        items = sources.parse_antigravity(md)
        self.assertEqual(len(items), 2)
        self.assertNotEqual(items[0]["id"], items[1]["id"])

    def test_extra_rss_uses_guid_so_same_day_updates_do_not_collide(self):
        xml = """<?xml version='1.0'?><rss version='2.0'><channel>
        <link>https://cursor.com/docs/release-notes</link>
        <item><title>Origin CLI: October 28, 2026 release</title><link>https://x#one</link><guid>origin-cli:one</guid><pubDate>Wed, 28 Oct 2026 00:00:00 GMT</pubDate><description>First update.</description></item>
        <item><title>Origin CLI: October 28, 2026 release</title><link>https://x#two</link><guid>origin-cli:two</guid><pubDate>Wed, 28 Oct 2026 00:00:00 GMT</pubDate><description>Second update.</description></item>
        </channel></rss>"""
        items = sources.parse_rss("cursor", xml, "source", "https://x", guid_ids=True)
        self.assertNotEqual(items[0]["id"], items[1]["id"])

    def test_foreign_rss_channel_is_rejected(self):
        xml = """<?xml version='1.0'?><rss version='2.0'><channel>
        <title>Grok Build Changelog</title><link>https://grok.com/product/build/changelog</link>
        <item><title>Grok Build 2.0.9</title><link>https://grok.com/product/build/changelog#v2.0.9</link><pubDate>Thu, 03 Dec 2026 00:00:00 GMT</pubDate><description>Update.</description></item>
        </channel></rss>"""
        with self.assertRaisesRegex(ValueError, "foreign host"):
            sources.parse_rss("cursor", xml, "https://cursor.com/docs/release-notes/rss.xml", "https://cursor.com/docs/release-notes", guid_ids=True)

    def test_codex_changelog_drops_duplicate_cli_releases(self):
        xml = """<?xml version='1.0'?><rss version='2.0' xmlns:content='http://purl.org/rss/1.0/modules/content/'><channel>
        <link>https://developers.openai.com/</link>
        <item><title>Codex CLI Release: 0.172.0</title><link>https://x/cli</link><pubDate>Tue, 24 Nov 2026 00:00:00 GMT</pubDate><content:encoded># CLI\n- Duplicate release notes</content:encoded></item>
        <item><title>Codex app</title><link>https://x/app</link><pubDate>Mon, 23 Nov 2026 00:00:00 GMT</pubDate><content:encoded># Codex app\n## New features\n- Open CSV files as tables</content:encoded></item>
        </channel></rss>"""
        items = sources.parse_codex_changelog(xml)
        self.assertEqual([e["title"] for e in items], ["Codex app"])
        self.assertIn("• Open CSV files as tables", items[0]["body"])
        self.assertNotIn("#", items[0]["body"])

    def test_codex_changelog_keeps_cli_releases_missing_from_github_window(self):
        xml = """<?xml version='1.0'?><rss version='2.0'><channel>
        <link>https://developers.openai.com/</link>
        <item><title>Codex CLI Release: 0.166.0</title><link>https://x/cli</link><pubDate>Thu, 06 Nov 2026 00:00:00 GMT</pubDate><description>CLI release notes with enough detail.</description></item>
        </channel></rss>"""
        items = sources.parse_codex_changelog(xml, {"0.172.0"})
        self.assertEqual([e["title"] for e in items], ["Codex CLI 0.166.0"])
        payload = json.dumps([{"tag_name": "0.166.0", "prerelease": False, "body": "CLI release notes with enough detail for a real release.", "html_url": "u", "url": "a", "published_at": "2026-11-06T00:00:00Z"}])
        self.assertEqual(items[0]["id"], sources.parse_github_api("codex", payload)[0]["id"])

    def test_extra_rss_html_is_converted_to_text(self):
        xml = """<?xml version='1.0'?><rss version='2.0' xmlns:content='http://purl.org/rss/1.0/modules/content/'><channel>
        <link>https://cursor.com/docs/release-notes</link>
        <item><title>Cursor IDE: 3.31</title><link>https://x</link><pubDate>Thu, 20 Nov 2026 00:00:00 GMT</pubDate><content:encoded><![CDATA[<h3>Agent and chat</h3><ul><li>Fewer failed tool calls</li></ul>]]></content:encoded></item>
        </channel></rss>"""
        item = sources.parse_rss("cursor", xml, "source", "https://x")[0]
        self.assertEqual(item["body"], "Agent and chat\n- Fewer failed tool calls")

    def test_extra_source_failure_keeps_primary_entries(self):
        def fake_fetch(url, headers=None):
            if url == sources.SOURCES["cursor"]:
                return fixture("cursor_rss.xml")
            raise RuntimeError("feed down")

        with mock.patch.object(sources, "fetch", side_effect=fake_fetch):
            with self.assertRaises(sources.PartialSourceError) as raised:
                sources.collect("cursor")
        self.assertGreater(len(raised.exception.entries), 0)
        self.assertIn("feed down", raised.exception.failures[0])


class PricingTests(unittest.TestCase):
    def test_change_detection(self):
        with tempfile.TemporaryDirectory() as d:
            first = pricing.check("devin", d, raw="# Pricing\nPro\n$20 per month\nTeams\n$80 per month")
            self.assertFalse(first["changed"])
            same = pricing.check("devin", d, raw="# Pricing\nPro\n$20 per month\nTeams\n$80 per month")
            self.assertFalse(same["changed"])
            moved = pricing.check("devin", d, raw="# Pricing\nPro\n$25 per month\nTeams\n$80 per month")
            self.assertTrue(moved["changed"])
            self.assertIn("$25 per month", moved["added"])
            self.assertIn("$20 per month", moved["removed"])


    def test_changed_price_is_a_price_change_and_other_wording_is_a_text_change(self):
        with tempfile.TemporaryDirectory() as d:
            pricing.check("devin", d, raw="# Pricing\nPro\n$20 per month\nTeams\n$80 per month\nTeams $80 per month, billed annually")
            reworded = pricing.check("devin", d, raw="# Pricing\nPro\n$20 per month\nTeams\n$80 per month\nTeams $80 per month, billed yearly")
            self.assertTrue(reworded["changed"])
            self.assertEqual(reworded["kind"], "text")
            self.assertEqual((reworded["figures_added"], reworded["figures_removed"]), ([], []))
            repriced = pricing.check("devin", d, raw="# Pricing\nPro\n$25 per month\nTeams\n$80 per month\nTeams $80 per month, billed yearly")
            self.assertEqual(repriced["kind"], "price")
            self.assertEqual((repriced["figures_added"], repriced["figures_removed"]), (["$25"], ["$20"]))

    def test_plan_limits_count_as_plan_figures(self):
        old = "Pro $20/month\nIncludes 100 credits per month\nUp to 100 users"
        self.assertEqual(pricing.classify(old, old.replace("100 credits", "125 credits"), ["Includes 125 credits per month"], ["Includes 100 credits per month"])["kind"], "price")
        self.assertEqual(pricing.classify(old, old.replace("Up to 100 users", "Up to 1,000 users"), [], [])["kind"], "price")
        # the same limit worded differently, a moved line and new eligibility text are not figure changes
        self.assertEqual(pricing.classify(old, old.replace("Up to 100 users", "Shared by up to 100 members"), [], [])["kind"], "text")
        moved = "Up to 100 users\nPro $20/month\nIncludes 100 credits per month\nStudents get 15 GB of storage"
        self.assertEqual(pricing.classify(old + "\nStudents get 15 GB of storage", moved, [], [])["kind"], "text")
        self.assertEqual(pricing.figures("Pro $1,250/month, 2 concurrent sessions, 20% off, 5x usage"),
                         {"$1250", "2 concurrent session", "20%", "5x"})
        # trailing decimal zeros, model versions and ages are not plan figures
        self.assertEqual(pricing.figures("$0.050 per second, $20.00, GPT-5.5 credits, 18-year-old users"), {"$0.05", "$20"})

    def test_renumbered_footnote_link_is_not_a_pricing_alert_but_price_is(self):
        page = lambda n, price: f"""<html><div>YouTube Premium Lite individual plan<a class="footnoteButton"
          aria-label="Show footnote {n}" href="#footnote:ytp_lite"><sup>{n}</sup></a></div>
        <div>Google AI Pro ${price} per month</div></html>"""
        with tempfile.TemporaryDirectory() as d:
            pricing.check("gemini", d, raw=page(8, 20))
            renumbered = pricing.check("gemini", d, raw=page(9, 20))
            self.assertFalse(renumbered["changed"])
            self.assertEqual((renumbered["added"], renumbered["removed"]), ([], []))
            price_changed = pricing.check("gemini", d, raw=page(9, 25))
            self.assertTrue(price_changed["changed"])
            self.assertTrue(any("$25 per month" in line for line in price_changed["added"]))
            self.assertTrue(any("$20 per month" in line for line in price_changed["removed"]))

    def test_cleanup_change_rebases_without_alert(self):
        with tempfile.TemporaryDirectory() as d:
            pricing.check("devin", d, raw="Pro\n$20 per month")
            with mock.patch.object(pricing, "NORMALIZE_VERSION", pricing.NORMALIZE_VERSION + 1):
                res = pricing.check("devin", d, raw="Pro\n$25 per month")
                self.assertEqual((res["changed"], res["rebased"]), (False, True))
                self.assertTrue(pricing.check("devin", d, raw="Pro\n$30 per month")["changed"])

    def test_explicit_price_detection_requires_a_plan_and_a_changed_amount(self):
        self.assertEqual(ai.explicit_price_change(["Pro$25/month"], ["Pro$20/month"]), ("Pro", "$20/month", "$25/month"))
        self.assertIsNone(ai.explicit_price_change(["Pro $20/month with annual billing"], ["Pro $20/month with monthly billing"]))
        self.assertIsNone(ai.explicit_price_change(["Up to $500/month"], ["Up to $400/month"]))

    def test_gemini_pricing_reads_subscription_prices_and_antigravity_quotas(self):
        pages = {
            pricing.PRICING_PAGES["gemini"]: "Choose a plan\n$19.99/ month",
            pricing.EXTRA_PRICING_PAGES["gemini"][0]: "# Plans\nHigh rate limit refreshed weekly",
        }
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(pricing, "fetch", side_effect=lambda url: pages[url]):
                res = pricing.check("gemini", d)
                pages[pricing.EXTRA_PRICING_PAGES["gemini"][0]] = "# Plans\nHigher rate limit refreshed weekly"
                changed = pricing.check("gemini", d)
        self.assertIn("$19.99/ month", res["text"])
        self.assertIn("High rate limit refreshed weekly", res["text"])
        self.assertTrue(changed["changed"])
        self.assertEqual(changed["url"], pricing.EXTRA_PRICING_PAGES["gemini"][0])
        self.assertIn("Higher rate limit refreshed weekly", changed["added"])

    def test_x_money_only_diff_is_not_a_pricing_alert_but_real_price_is(self):
        with tempfile.TemporaryDirectory() as d:
            old = "Cursor pricing\nPlus $20/month\n𝕏 Money APY 6.00% by seat tier\n𝕏 Money cashback by seat tier"
            x_only = "Cursor pricing\nPlus $20/month"
            pricing.check("cursor", d, raw=old)
            ignored = pricing.check("cursor", d, raw=x_only)
            self.assertFalse(ignored["changed"])
            self.assertTrue(ignored["ignored_text_changed"])

        with tempfile.TemporaryDirectory() as d:
            pricing.check("cursor", d, raw="Cursor pricing\nPlus $20/month")
            changed = pricing.check("cursor", d, raw="Cursor pricing\nPlus $25/month")
            self.assertTrue(changed["changed"])
            brief = ai.Editor(token="").brief("2026-11-28", [], [changed], run.AGENT_NAMES)
            self.assertEqual(brief["count"] if "count" in brief else len(brief["bullets"]), len(brief["bullets"]))
            self.assertIn("Cursor: Plus price changed from $20/month to $25/month.", brief["bullets"])


class RobotsTests(unittest.TestCase):
    GITHUB = "User-agent: baidu\ncrawl-delay: 1\n\nUser-agent: *\nAllow: /*?tab=achievements\nDisallow: /*.atom$\nDisallow: /*/*/commits/\n"

    def test_wildcards_and_end_anchor(self):
        rules = util.parse_robots(self.GITHUB)
        self.assertFalse(util.robots_allows(rules, "https://github.com/openai/codex/releases.atom"))
        self.assertTrue(util.robots_allows(rules, "https://github.com/openai/codex/releases.atom.html"))
        self.assertFalse(util.robots_allows(rules, "https://github.com/a/b/commits/main"))
        self.assertTrue(util.robots_allows(rules, "https://github.com/openai/codex"))

    def test_longest_match_and_allow_wins_ties(self):
        rules = util.parse_robots("User-agent: *\nDisallow: /docs/\nAllow: /docs/public\n")
        self.assertTrue(util.robots_allows(rules, "https://x/docs/public/a"))
        self.assertFalse(util.robots_allows(rules, "https://x/docs/private"))

    def test_fetch_refuses_disallowed_page(self):
        util._robots_cache.clear()
        with mock.patch.object(util, "_get", return_value="User-agent: *\nDisallow: /secret\n") as get:
            with self.assertRaises(util.RobotsDisallowed):
                util.fetch("https://example.com/secret/page")
            self.assertEqual(util.fetch("https://example.com/open"), "User-agent: *\nDisallow: /secret\n")
        self.assertEqual(get.call_count, 2)  # robots.txt once, then the allowed page
        util._robots_cache.clear()


class EditorTests(unittest.TestCase):
    def test_pricing_note_rules_and_ai(self):
        note = ai.Editor(token="").pricing_note("Codex", ["Plus $25/month"], ["Plus $20/month"])
        self.assertEqual(note["headline"], "Codex pricing page text changed")
        self.assertIn("not a confirmed price or plan change", note["takeaway"])
        self.assertEqual(note["editor"], "pricing-watch")

        class FakeAI(ai.Editor):
            def chat(self, system, user, max_tokens=1500, retry=True):
                return json.dumps({"headline": "Codex Plus rises to $25", "takeaway": "Plus costs $5 more a month."})

        note = FakeAI(token="x").pricing_note("Codex", ["Plus $25/month"], ["Plus $20/month"])
        self.assertEqual((note["headline"], note["editor"]), ("Codex Plus rises to $25", "ai"))


    def test_brief_reports_source_gaps_instead_of_a_quiet_day(self):
        ed = ai.Editor(token="")
        brief = ed.brief("2026-11-28", [], [], run.AGENT_NAMES, source_gaps={"grok": ["changelog_unavailable"], "cursor": ["changelog_partial"]})
        self.assertEqual(brief["editor"], "rules")
        self.assertNotIn("Quiet day", brief["headline"])
        self.assertIn("Source scan incomplete", brief["headline"])
        self.assertIn("the changelog source for Grok could not be read", brief["source_note"])
        self.assertIn("the changelog source for Cursor was only partially read", brief["source_note"])

    def test_brief_keeps_source_gap_note_with_news_and_ai(self):
        ed = ai.Editor(token="t")
        entries = [{"agent": "devin", "title": "t", "headline": "h", "category": "feature"}]
        reply = json.dumps({"headline": "Devin ships h", "bullets": ["Devin: h"]})
        with mock.patch.object(ed, "chat", return_value=reply):
            brief = ed.brief("2026-11-28", entries, [], run.AGENT_NAMES, source_gaps={"grok": ["changelog_unavailable"]})
        self.assertEqual(brief["editor"], "ai")
        self.assertIn("the changelog source for Grok could not be read", brief["source_note"])

    def test_pricing_brief_fallback_does_not_claim_a_price_change(self):
        ed = ai.Editor(token="")
        changes = [{"agent": "codex", "added": ["250 credits"], "removed": ["free hosting"]}]
        brief = ed.brief("2026-11-28", [], changes, run.AGENT_NAMES)
        self.assertIn("pricing page text changed", brief["bullets"][0])
        self.assertIn("no price or plan change is confirmed", brief["bullets"][0])


    def test_text_change_is_reported_as_text_after_the_news_and_price_change_names_figures(self):
        ed = ai.Editor(token="")
        changes = [{"agent": "gemini", "added": ["Eligible students get 15 GB"], "removed": ["Students only"], "kind": "text"},
                   {"agent": "codex", "added": ["125 credits"], "removed": ["100 credits"], "kind": "price",
                    "figures_added": ["125 credit"], "figures_removed": ["100 credit"]}]
        entries = [{"agent": "devin", "title": "Devin 3.0", "category": "feature", "published": "2026-11-28"}]
        bullets = ed.brief("2026-11-28", entries, changes, run.AGENT_NAMES)["bullets"]
        self.assertEqual(bullets[0], "Codex: price or plan figures changed on the pricing page (new: 125 credit; gone: 100 credit).")
        self.assertEqual(bullets[-1], "Gemini: pricing page text changed; no price or plan figure changed.")
        text = ed.pricing_note("Gemini", changes[0]["added"], changes[0]["removed"], kind="text")
        self.assertEqual(text["headline"], "Gemini pricing page text changed")
        self.assertIn("Text change only", text["takeaway"])
        price = ed.pricing_note("Codex", changes[1]["added"], changes[1]["removed"], kind="price", figures_added=["125 credit"], figures_removed=["100 credit"])
        self.assertEqual(price["headline"], "Codex pricing page: price or plan figures changed")
        self.assertIn("new: 125 credit; gone: 100 credit", price["takeaway"])

    def test_site_labels_text_changes_and_run_log_counts_them_apart(self):
        text = {"id": "t1", "agent": "gemini", "category": "pricing", "title": "Gemini pricing page text changed", "url": "https://x",
                "published": "2026-12-02", "first_seen": "2026-12-02", "pricing": {"agent": "gemini", "added": [], "removed": [], "kind": "text"}}
        price = dict(text, id="p1", agent="codex", pricing={"agent": "codex", "added": [], "removed": [], "kind": "price"})
        self.assertIn(">Text change<", site.entry_html(text))
        self.assertIn(">Price change<", site.entry_html(price))
        self.assertIn(">Pricing<", site.entry_html(dict(text, pricing={"agent": "gemini", "added": [], "removed": []})))
        self.assertEqual(site.pricing_counts({"pricing": {"gemini": {"changed": True, "kind": "text"}, "codex": {"changed": True, "kind": "price"}, "devin": {"changed": False}}}), (1, 1))
        self.assertEqual(site.pricing_counts({"pricing_changes": 1, "pricing": {"gemini": {"changed": True}}}), (1, "–"))

    def test_changelog_outage_note_does_not_claim_the_pricing_page_failed(self):
        ed = ai.Editor(token="")
        changes = [{"agent": "devin", "added": ["Team $80/month"], "removed": ["Team $70/month"]}]
        brief = ed.brief("2026-11-28", [], changes, run.AGENT_NAMES, source_gaps={"devin": ["changelog_unavailable"]})
        self.assertIn("the changelog source for Devin could not be read", brief["source_note"])
        self.assertNotIn("pricing page could not be read", brief["source_note"])
        self.assertIn("Devin: Team price changed from $70/month to $80/month.", brief["bullets"][0])

    def test_source_gap_mapping_distinguishes_unavailable_and_partial(self):
        status = {
            "devin": {"ok": False},
            "codex": {"ok": True, "items": 0},
            "cursor": {"ok": True, "items": 5, "warning": "5 items, 50 on the previous run"},
            "grok": {"ok": True, "items": 60},
        }
        self.assertEqual(
            run.find_source_gaps(status),
            {"devin": ["changelog_unavailable"], "codex": ["changelog_unavailable"], "cursor": ["changelog_partial"]},
        )
        pricing = {"grok": {"ok": False}, "devin": {"ok": False}}
        self.assertEqual(
            run.find_source_gaps(status, pricing),
            {
                "devin": ["changelog_unavailable", "pricing_unavailable"],
                "codex": ["changelog_unavailable"],
                "cursor": ["changelog_partial"],
                "grok": ["pricing_unavailable"],
            },
        )

    def test_rules_fallback_without_token(self):
        ed = ai.Editor(token="")
        items = ed.enrich([{"id": "1", "agent": "grok", "title": "grok-4.7 is available", "body": "New model."}], run.AGENT_NAMES)
        self.assertEqual(items[0]["category"], "model")
        self.assertEqual(items[0]["editor"], "rules")

    def test_ai_response_is_used(self):
        ed = ai.Editor(token="t")
        reply = json.dumps({"items": [{"id": "1", "category": "pricing", "headline": "Pro now $25", "takeaway": "Budget more."}]})
        with mock.patch.object(ed, "chat", return_value=reply):
            items = ed.enrich([{"id": "1", "agent": "devin", "title": "Plans", "body": "..."}], run.AGENT_NAMES)
        self.assertEqual(items[0]["headline"], "Pro now $25")
        self.assertEqual(items[0]["editor"], "ai")


class EditorRobustnessTests(unittest.TestCase):
    def test_bad_ai_shapes_fall_back(self):
        ed = ai.Editor(token="t")
        for reply in ('{"items": null}', '{"items": [{"id": "1", "category": "model", "headline": 5}]}'):
            with mock.patch.object(ed, "chat", return_value=reply):
                items = ed.enrich([{"id": "1", "agent": "grok", "title": "t", "body": "b"}], run.AGENT_NAMES)
            self.assertEqual(items[0]["editor"], "rules")
        with mock.patch.object(ed, "chat", return_value='{"headline": "h", "bullets": [1, null]}'):
            b = ed.brief("2026-11-24", [{"agent": "grok", "title": "t", "headline": "t", "category": "model"}], [], run.AGENT_NAMES)
        self.assertEqual(b["editor"], "rules")

    def test_gemini_thinks_low_and_empty_reply_falls_back(self):
        ed = ai.Editor(token="k", base_url=ai.GEMINI, model="gemini-4-hydrogen")
        resp = mock.MagicMock()
        resp.__enter__.return_value = io.BytesIO(b'{"choices": [{"message": {"role": "assistant"}, "finish_reason": "length"}]}')
        with mock.patch("urllib.request.urlopen", return_value=resp) as op:
            self.assertIsNone(ed.chat("s", "u", max_tokens=100))
        sent = json.loads(op.call_args[0][0].data)
        self.assertEqual((sent["reasoning_effort"], sent["max_tokens"]), ("low", 4196))
        self.assertEqual(ed.errors, ["empty reply (finish_reason: length)"])

    def test_transient_503_and_timeout_are_retried_and_counted(self):
        import urllib.error

        def ok_response():
            resp = mock.MagicMock()
            resp.__enter__.return_value = io.BytesIO(b'{"choices": [{"message": {"content": "ok"}}]}')
            return resp

        err = urllib.error.HTTPError("u", 503, "Unavailable", {}, io.BytesIO(b'{"error": {"status": "UNAVAILABLE"}}'))
        ed = ai.Editor(token="k", base_url=ai.OPENAI)
        with mock.patch("urllib.request.urlopen", side_effect=[err, ok_response()]) as op, mock.patch("time.sleep"):
            self.assertEqual(ed.chat("s", "u"), "ok")
        self.assertEqual((op.call_count, ed.calls, ed.attempts, ed.errors), (2, 1, 2, []))

        ed = ai.Editor(token="k", base_url=ai.OPENAI)
        with mock.patch("urllib.request.urlopen", side_effect=[TimeoutError("timed out"), ok_response()]), mock.patch("time.sleep"):
            self.assertEqual(ed.chat("s", "u"), "ok")
        self.assertEqual((ed.calls, ed.attempts, ed.errors), (1, 2, []))

    def test_enrich_sends_sixteen_items_per_request(self):
        ed = ai.Editor(token="t")
        items = [{"id": str(i), "agent": "grok", "title": f"t{i}", "body": "b"} for i in range(17)]
        with mock.patch.object(ed, "chat", return_value=None) as chat:
            ed.enrich(items[:9], run.AGENT_NAMES)
            self.assertEqual(chat.call_count, 1)
            ed.enrich(items, run.AGENT_NAMES)
        self.assertEqual(chat.call_count, 3)
        self.assertEqual(len(json.loads(chat.call_args_list[1][0][1])), 16)
        self.assertEqual(chat.call_args_list[1][0][2], 200 * 16 + 100)  # output budget grows with the batch

    def test_pricing_pages_are_extracted_in_one_request(self):
        ed = ai.Editor(token="t")
        reply = json.dumps({"products": [
            {"product": "Devin", "plans": [{"plan": "Pro", "price": "$20/month", "note": "n"}]},
            {"product": "Cursor", "plans": "unreadable"},
        ]})
        with mock.patch.object(ed, "chat", return_value=reply) as chat:
            got = ed.summarize_pricing_pages({"Devin": "Pro $20", "Cursor": "Pro $20", "Grok": "SuperGrok $30"})
        self.assertEqual(chat.call_count, 1)
        self.assertIn("=== Grok pricing page:", chat.call_args[0][1])
        self.assertEqual(got, {"Devin": [{"plan": "Pro", "price": "$20/month", "note": "n"}], "Cursor": None, "Grok": None})

    def test_optional_request_is_not_retried_and_default_cap_is_twelve(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 503, "Unavailable", {}, io.BytesIO(b'{"error": {"status": "UNAVAILABLE"}}'))
        ed = ai.Editor(token="k", base_url=ai.OPENAI)
        with mock.patch.dict(os.environ, {"AI_MAX_CALLS": ""}):
            self.assertEqual(ai.Editor(token="k").max_calls, 12)
        with mock.patch("urllib.request.urlopen", side_effect=err) as op, mock.patch("time.sleep"):
            self.assertIsNone(ed.chat("s", "u", retry=False))
        self.assertEqual((op.call_count, ed.attempts), (1, 1))

    def test_gemini_daily_quota_error_is_spelled_out_and_stops(self):
        import urllib.error
        body = b'[{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for metric: GenerateRequestsPerDayPerProjectPerModel-FreeTier, limit: 20"}}]'
        err = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(body))
        ed = ai.Editor(token="k", base_url=ai.GEMINI, model="gemini-4-hydrogen")
        with mock.patch("urllib.request.urlopen", side_effect=err), mock.patch("time.sleep"):
            self.assertIsNone(ed.chat("s", "u"))
        self.assertIn("RESOURCE_EXHAUSTED: Quota exceeded for metric: GenerateRequestsPerDay", ed.errors[0])
        self.assertFalse(ed.enabled)

    def test_empty_env_uses_defaults_and_never_leaks_repo_token(self):
        env = {"AI_BASE_URL": "", "AI_MODEL": "", "AI_TOKEN": "", "GITHUB_TOKEN": "gh"}
        with mock.patch.dict(os.environ, env):
            ed = ai.Editor()
        self.assertEqual((ed.base_url, ed.model), (ai.GEMINI, "gemini-4-hydrogen"))
        self.assertFalse(ed.enabled)  # the repo token is never sent to an AI endpoint
        with mock.patch.dict(os.environ, dict(env, AI_TOKEN="AIza-k")):
            self.assertEqual(ai.Editor().base_url, ai.GEMINI)
        with mock.patch.dict(os.environ, dict(env, AI_TOKEN="sk-old")):
            self.assertEqual((ai.Editor().base_url, ai.Editor().model), (ai.OPENAI, "gpt-4.1-mini"))
        with mock.patch.dict(os.environ, dict(env, AI_TOKEN="k", AI_BASE_URL=ai.OPENAI, AI_MODEL="gpt-4.1-mini")):
            ed = ai.Editor()
        self.assertEqual((ed.base_url, ed.model, ed.token, ed.enabled), (ai.OPENAI, "gpt-4.1-mini", "k", True))


class TruthCorrectionTests(unittest.TestCase):
    def test_entry_labels_its_editor(self):
        html = site.entry_html({
            "id": "x1", "agent": "devin", "title": "A change", "url": "https://docs.devin.ai/release-notes/overview",
            "published": "2026-11-24", "category": "feature", "editor": "rules", "takeaway": "What it means.",
        })
        self.assertIn('<span class="cat editor">rule-based</span>', html)

    def test_autonomy_log_shows_failures_and_newsletter_state(self):
        runs = [{
            "date": "2026-11-24", "started": "2026-11-24T08:40:00+00:00", "trigger": "schedule",
            "sources": {"devin": {"ok": True, "items": 10}}, "new": 0, "pricing_changes": 0,
            "ai_calls": 3, "ai_attempts": 4, "ai_error_count": 7, "subscription_map": {"failed": 2}, "seconds": 42,
        }]
        html = site.autonomy_html(runs, [], {"campaigns": {"2026-11-24": {"status": "sent", "recipients": 1}}})
        self.assertIn("<th>AI calls/attempts</th><th>AI errors</th>", html)
        self.assertIn("<td>3/4</td><td>7</td>", html)
        self.assertIn("<td>7</td><td>2</td><td>sent · 1 recipient</td>", html)
        self.assertIn("The daily brief goes to the newsletter list once per day.", html)
        self.assertIn("It never rewrites a cell; a flagged cell waits for a check.", html)
        self.assertIn("which corrections to flagged map cells are approved", html)

    def test_newsletter_status_is_shown_once_per_utc_day(self):
        base = {"date": "2026-11-24", "sources": {"devin": {"ok": True, "items": 1}}, "new": 0}
        runs = [
            {**base, "started": "2026-11-24T08:00:00+00:00", "trigger": "schedule"},
            {**base, "started": "2026-11-24T09:00:00+00:00", "trigger": "push"},
            {**base, "started": "2026-11-24T10:00:00+00:00", "trigger": "workflow_dispatch"},
        ]
        html = site.autonomy_html(runs, [], {"campaigns": {"2026-11-24": {"status": "sent", "recipients": 1}}})
        self.assertIn("Newsletter for this UTC day", html)
        self.assertEqual(html.count("sent · 1 recipient"), 1)
        self.assertIn("2026-11-24 09:00 UTC</td><td>code push</td>", html)


class LegalSponsorTests(unittest.TestCase):
    def write_data(self, data):
        os.makedirs(data, exist_ok=True)
        for name, value in {
            "entries.json": [], "briefs.json": {}, "plans.json": {},
            "runs.json": [{"date": "2026-11-24", "trigger": "schedule", "sources": {}}],
            "newsletter.json": {"campaigns": {"2026-11-24": {"status": "sent", "recipients": 1, "sentDate": "2026-11-24"}}},
            "seen.json": [],
        }.items():
            with open(os.path.join(data, name), "w") as f:
                json.dump(value, f)

    def test_sponsor_line_and_today_card_sit_between_entries(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            self.write_data(data)
            entries = [{"id": f"e{i}", "agent": "devin", "title": f"Change {i}", "url": "https://example.com", "published": "2026-11-29", "category": "feature"} for i in range(3)]
            with open(os.path.join(data, "entries.json"), "w") as f:
                json.dump(entries, f)
            site.build(data, out)
            index = open(os.path.join(out, "index.html")).read()
            line = index[index.index('<div class="sponsor-line"'):index.index("</header>")]
            ad = line[line.index('<a class="sl-ad" href="sponsor.html"><b>Sponsor</b>'):]
            self.assertLess(line.index('class="sl-live"'), line.index('class="sl-ad"'))
            self.assertEqual([f"<span>Slot #{n}<i>: Your individual advertisement here</i></span>" in ad for n in (1, 2, 3)], [True] * 3)
            self.assertNotIn("<li", ad)
            self.assertIn('href="index.html#item-e0"', line)
            timeline = index[index.index('<div id="timeline">'):]
            self.assertEqual(timeline.count('class="sponsor-card"'), 1)
            self.assertLess(timeline.index('id="item-e1"'), timeline.index('class="sponsor-card"'))
            self.assertLess(timeline.index('class="sponsor-card"'), timeline.index('id="item-e2"'))

    def test_legal_page_and_footer_link_are_conditional(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            self.write_data(data)
            site.build(data, out)
            self.assertFalse(os.path.exists(os.path.join(out, "legal.html")))
            index = open(os.path.join(out, "index.html")).read()
            self.assertIn('href="sponsor.html">Sponsor</a>', index)
            self.assertIn('<div class="sponsor-line"', index)
            self.assertIn('<b>Sponsor</b><span class="sl-rot"><span>Slot #1', index)
            sponsor = open(os.path.join(out, "sponsor.html")).read()
            self.assertIn('<div class="sponsor-line"', sponsor)
            self.assertNotIn('class="sponsor-card"', sponsor)
            self.assertIn('href="sponsor.html" class=on aria-current=page', sponsor)
            self.assertIn("(planned)", sponsor)
            self.assertIn("No sponsor has booked yet", sponsor)
            with open(os.path.join(data, "legal.draft.md"), "w", encoding="utf-8") as f:
                f.write("## Privacy\n\nUnpublished draft.")
            site.build(data, out)
            self.assertFalse(os.path.exists(os.path.join(out, "legal.html")))
            self.assertNotIn('href="legal.html"', open(os.path.join(out, "index.html")).read())
            with open(os.path.join(data, "legal.md"), "w", encoding="utf-8") as f:
                f.write("## Imprint\n\nDraft.\n\n## Privacy\n\nNo cookies.")
            site.build(data, out)
            legal = open(os.path.join(out, "legal.html")).read()
            index = open(os.path.join(out, "index.html")).read()
            self.assertIn("<h2>Imprint</h2>", legal)
            self.assertIn("No cookies.", legal)
            self.assertIn('href="legal.html">Legal &amp; privacy</a>', index)

    def test_every_page_has_its_own_url_and_sitemap_lists_all_pages(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            self.write_data(data)
            entries = [{"id": "e1", "agent": "devin", "title": "Change", "url": "https://example.com", "published": "2026-11-29", "category": "feature"},
                       {"id": "e2", "agent": "devin", "title": "Late", "url": "https://example.com/late", "published": "2026-11-28", "first_seen": "2026-11-30", "category": "feature"}]
            with open(os.path.join(data, "entries.json"), "w") as f:
                json.dump(entries, f)
            site.build(data, out)
            pages = sorted(n for n in os.listdir(out) if n.endswith(".html"))
            self.assertIn("day-2026-11-29.html", pages)
            for name in pages:
                url = site.SITE_URL + "/" + ("" if name == "index.html" else name)
                html = open(os.path.join(out, name)).read()
                self.assertIn(f'<meta property="og:url" content="{url}">', html, name)
                self.assertIn(f'<link rel="canonical" href="{url}">', html, name)
            sitemap = open(os.path.join(out, "sitemap.xml")).read()
            locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
            self.assertEqual(sorted(locs), sorted(site.page_url(n) for n in pages))
            self.assertIn(f"<loc>{site.SITE_URL}/day-2026-11-29.html</loc><lastmod>2026-11-29</lastmod>", sitemap)
            self.assertIn(f"<loc>{site.SITE_URL}/day-2026-11-28.html</loc><lastmod>2026-11-30</lastmod>", sitemap)
            self.assertIn(f"Sitemap: {site.SITE_URL}/sitemap.xml", open(os.path.join(out, "robots.txt")).read())

    def test_sponsor_page_is_honest_and_payment_is_conditional(self):
        with mock.patch.dict(os.environ, {"SPONSOR_PRICE_LABEL": "", "SPONSOR_PAYMENT_URL": ""}):
            html = site.sponsor_html()
        self.assertIn("no meaningful reach to report yet", html)
        self.assertNotIn("recipient", html)
        self.assertIn("Ask about sponsoring", html)
        self.assertIn("no influence on the subscription map", html)
        with mock.patch.dict(os.environ, {"SPONSOR_PRICE_LABEL": "€25", "SPONSOR_PAYMENT_URL": "https://pay.example.com/x"}):
            html = site.sponsor_html()
        self.assertIn("Ask about sponsoring", html)
        self.assertNotIn('href="https://pay.example.com/x"', html)
        with mock.patch.object(site, "SPONSOR_SLOT_ENABLED", True), mock.patch.dict(os.environ, {"SPONSOR_PRICE_LABEL": "€25", "SPONSOR_PAYMENT_URL": "https://pay.example.com/x"}):
            html = site.sponsor_html()
        self.assertIn("Sponsor a day · €25", html)
        self.assertIn('href="https://pay.example.com/x"', html)

    def entry(self, section=None, agent="devin", category="feature"):
        return {
            "id": "x" + str(len(section or "") + len(agent)), "agent": agent, "title": "A change",
            "url": "https://docs.devin.ai/release-notes/overview", "published": "2026-11-24",
            "category": category, "editor": "rules", "takeaway": "What it means.", "section": section,
        }

    def test_admin_sections_stay_in_the_list_with_a_label(self):
        security = self.entry("Security")
        visible = self.entry("Sessions & Workspace")
        enterprise = self.entry("Enterprise & Settings")
        html = site.day_items_html([security, visible, enterprise])
        self.assertNotIn("<details", html)
        self.assertEqual(html.count("data-admin"), 2)
        self.assertEqual(html.count('<span class="cat c-admin">Enterprise admin</span>'), 2)
        self.assertLess(html.index('id="item-' + security["id"]), html.index('id="item-' + visible["id"]))

    def test_other_sections_and_agents_get_no_admin_label(self):
        normal = self.entry("Sessions & Workspace")
        grok = self.entry("Security", agent="grok")
        html = site.day_items_html([normal, grok])
        self.assertNotIn("data-admin", html)
        self.assertNotIn("c-admin", html)

    def test_enterprise_admin_is_a_category_chip(self):
        self.assertIn('<button data-cat="admin" class="chip">Enterprise admin</button>', site.filters())


class PipelineTests(unittest.TestCase):

    def test_run_writes_source_outage_note_into_a_quiet_brief(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            os.makedirs(data)
            existing = FAKE["devin"]()[0]
            existing["first_seen"] = "2026-11-27"
            util.save_json(os.path.join(data, "entries.json"), [existing])
            util.save_json(os.path.join(data, "briefs.json"), {})
            util.save_json(os.path.join(data, "plans.json"), {})
            util.save_json(os.path.join(data, "seen.json"), [])
            util.save_json(os.path.join(data, "runs.json"), [{
                "date": "2026-11-27",
                "sources": {a: {"ok": True, "items": 1} for a in sources.AGENTS},
            }])
            def collect(agent, **kw):
                if agent == "grok":
                    raise RuntimeError("source down")
                return []
            with mock.patch.object(sources, "collect", side_effect=collect), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-28"):
                run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
            brief = json.load(open(os.path.join(data, "briefs.json")))["2026-11-28"]
            self.assertIn("Source scan incomplete", brief["headline"])
            self.assertNotIn("Quiet day", brief["headline"])
            self.assertIn("could not be read", brief["source_note"])
            self.assertIn("source-note", open(os.path.join(out, "index.html")).read())

    def test_two_runs_build_site(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: FAKE[a]()), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-24"):
                first = run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
                brief = json.load(open(os.path.join(data, "briefs.json")))["2026-11-24"]
                second = run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
            self.assertGreater(first["new"], 10)
            self.assertEqual(second["new"], 0)
            briefs = json.load(open(os.path.join(data, "briefs.json")))
            self.assertEqual(briefs["2026-11-24"], brief)  # same-day rerun keeps the published brief
            for name in ("index.html", "archive.html", "pricing.html", "autonomy.html", "feed.xml", "data.json", "style.css"):
                self.assertTrue(os.path.exists(os.path.join(out, name)), name)
            pricing_html = open(os.path.join(out, "pricing.html")).read()
            boxes = [pricing_html.index(f'<details class="pricebox a-border-{k}" id="price-{k}"><summary>') for k in ("claude-code", "codex", "gemini", "grok", "cursor", "devin")]
            self.assertEqual(boxes, sorted(boxes))
            self.assertNotIn("<details open", pricing_html)
            html = open(os.path.join(out, "index.html")).read()
            archive = open(os.path.join(out, "archive.html")).read()
            feed = open(os.path.join(out, "feed.xml")).read()
            cursor_day = open(os.path.join(out, "day-2026-11-06.html")).read()
            self.assertIn("Voice Chat with Agents", cursor_day)
            self.assertIn('href="day-2026-11-06.html"', archive)
            self.assertEqual(len(json.load(open(os.path.join(data, "runs.json")))), 2)
            self.assertTrue(os.path.exists(os.path.join(out, "og.png")))
            self.assertIn('id="follow"', html)
            self.assertIn("What your AI subscriptions include, and what changed <span>today.</span>", html)
            self.assertIn("plans include, check your own stack in your browser, and get one daily brief of official changes.", html)
            self.assertIn("<b>Claude</b>, <b>ChatGPT</b>, <b>Gemini</b>, <b>Grok</b>, <b>Cursor</b> and <b>Devin</b> plans include", html)
            self.assertIn('href="stack-check.html">Check my stack', html)
            self.assertIn('href="#daily-brief">Read the daily brief', html)
            self.assertIn('href="#follow">Follow', html)
            self.assertLess(html.index('id="timeline"'), html.index('id="follow"'))
            self.assertEqual(html.count('<section class="day">'), 3)
            self.assertIn('<a href="archive.html">See the full archive</a>', html)
            self.assertNotIn('class="admin-items"', html)
            self.assertIn('<span class="cat c-admin">Enterprise admin</span>', html)
            self.assertIn('<a class="card a-border-cursor" href="day-2026-11-06.html"', html)
            self.assertNotIn('data-jump="cursor"', html)
            self.assertIn('data-jump="devin"', html)
            self.assertIn("docs.devin.ai/release-notes/overview#:~:text=", html)
            self.assertGreater(open(os.path.join(out, "feed.xml")).read().count("<item>"), 10)

    def test_run_log_is_honest(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            counts = {"grok": [FAKE["grok"](), []]}
            collect = lambda a, **kw: counts[a].pop(0) if a in counts else FAKE[a]()
            with mock.patch.object(sources, "collect", side_effect=collect), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-24"), \
                 mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "schedule"}):
                run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
                log = run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
            self.assertEqual(log["trigger"], "schedule")
            self.assertIn("0 items", log["sources"]["grok"]["warning"])
            self.assertNotIn("warning", log["sources"]["devin"])
            runs = json.load(open(os.path.join(data, "runs.json")))
            for r in runs:
                r["started"] = "2026-11-24T00:40:00+00:00"
            json.dump(runs, open(os.path.join(data, "runs.json"), "w"))
            self.assertFalse(run.ran_after_reset(data, "2026-11-24"))  # late backup slot after midnight
            for r in runs:
                r["started"] = "2026-11-24T08:41:00+00:00"
            json.dump(runs, open(os.path.join(data, "runs.json"), "w"))
            self.assertTrue(run.ran_after_reset(data, "2026-11-24"))
            runs[-1]["trigger"] = "push"  # a post-reset code push counts as today's collection too
            json.dump(runs, open(os.path.join(data, "runs.json"), "w"))
            self.assertTrue(run.ran_after_reset(data, "2026-11-24"))
            self.assertFalse(run.ran_after_reset(data, "2026-11-25"))
            workflow = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "daily.yml")).read()
            self.assertIn("skip_if_ran_today", workflow)
            self.assertIn('"$SKIP_IF_RAN_TODAY" != "true"', workflow)
            self.assertIn('"$SKIP_IF_RAN_TODAY" = "true" ]; }; then', workflow)  # a gated start before 08:00 UTC rebuilds only
            page = open(os.path.join(out, "autonomy.html")).read()
            self.assertNotIn("human edits", page.lower())
            self.assertIn("2 scheduled", page)
            self.assertIn("1 warning", page)

    def test_run_log_keeps_full_ai_error_count(self):
        class FlakyEditor(ai.Editor):
            def enrich(self, entries, agent_names, batch=ai.ENRICH_BATCH, retry=True):
                out = super().enrich(entries, agent_names, batch, retry)
                self.errors.extend(f"error {i}" for i in range(7))
                return out

        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: FAKE[a]()), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-24"):
                log = run.run(data, out, backfill_days=30, editor=FlakyEditor(token=""))
            saved = json.load(open(os.path.join(data, "runs.json")))[-1]
            self.assertEqual((log["ai_error_count"], len(log["ai_errors"])), (7, 5))
            self.assertEqual((saved["ai_error_count"], len(saved["ai_errors"])), (7, 5))

    def test_ai_rewrites_rule_backlog(self):
        class FakeAI(ai.Editor):
            def chat(self, system, user, max_tokens=1500, retry=True):
                self.calls += 1
                if user.startswith("["):
                    return json.dumps({"items": [{"id": x["id"], "category": "feature", "headline": "AI " + x["title"], "takeaway": "ok"} for x in json.loads(user)]})
                return None

        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: FAKE[a]()), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-24"):
                run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
                log = run.run(data, out, backfill_days=30, editor=FakeAI(token="x", max_calls=30))
            store = json.load(open(os.path.join(data, "entries.json")))
            self.assertGreater(log["ai_backlog"], 10)
            self.assertTrue(all(e["headline"].startswith("AI ") for e in store if e.get("editor") == "ai"))

    def counting_ai(self, fail=()):
        """Editor that answers every request and records its kind; kinds in `fail` get no answer."""
        class CountingAI(ai.Editor):
            kinds = []

            def chat(self, system, user, max_tokens=1500, retry=True):
                kind = ("note" if system.startswith("Lines were added") else "extract" if "pricing page text" in system
                        else "brief" if "Agent-Ticker daily brief" in system else "backlog" if not retry else "enrich")
                self.kinds.append(kind)
                self.calls += 1
                self.attempts += 1
                if kind in fail:
                    self.errors.append("HTTP 503: UNAVAILABLE")
                    return None
                if kind in ("enrich", "backlog"):
                    return json.dumps({"items": [{"id": x["id"], "category": "feature", "headline": "AI " + x["title"], "takeaway": "ok"} for x in json.loads(user)]})
                if kind == "extract":
                    names = re.findall(r"^=== (.+) pricing page:", user, re.M)
                    return json.dumps({"products": [{"product": n, "plans": [{"plan": "Pro", "price": "$20/month", "note": ""}]} for n in names]})
                if kind == "brief":
                    return json.dumps({"headline": "h", "bullets": ["Devin: b"]})
                return json.dumps({"headline": "Codex pricing", "takeaway": "t"})
        CountingAI.kinds = []
        return CountingAI(token="x")

    def pipeline_day(self, editor, collect_fresh=True):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        data, out = os.path.join(d, "data"), os.path.join(d, "public")
        with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: FAKE[a]()), \
             mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
             mock.patch.object(run, "today", return_value="2026-11-24"):
            run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
        plans = util.load_json(os.path.join(data, "plans.json"), {})
        for p in plans.values():
            p["stale"] = True  # as on 2 December: every pricing page still needed its plans
        util.save_json(os.path.join(data, "plans.json"), plans)
        fresh = {a: FAKE[a]() for a in FAKE}
        for i in range(9):  # 9 new entries, as collected on 2 December
            e = dict(fresh["grok"][0], id=f"grok-new-{i}", title=f"Grok change {i}", published="2026-11-25")
            fresh["grok"].append(e)
        with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: fresh[a]), \
             mock.patch.object(pricing, "fetch", return_value="Pro\n$25 per month"), \
             mock.patch.object(run, "today", return_value="2026-11-25"):
            log = run.run(data, out, backfill_days=30, editor=editor)
        return data, log

    def test_daily_run_stays_well_under_the_free_tier_limit(self):
        editor = self.counting_ai()
        data, log = self.pipeline_day(editor)
        self.assertEqual(log["new"], 9)
        self.assertEqual(log["pricing_changes"], 6)
        notes = log["pricing_changes"]
        self.assertEqual(editor.kinds.count("enrich"), 1)
        self.assertEqual(editor.kinds.count("extract"), 1)  # six pricing pages, one request
        self.assertEqual(editor.kinds.count("brief"), 1)
        self.assertEqual(editor.kinds.count("note"), notes)
        self.assertEqual(editor.kinds.count("backlog"), 2)
        self.assertEqual(log["ai_attempts"], 5 + notes)
        self.assertLessEqual(log["ai_attempts"], editor.max_calls)
        plans = util.load_json(os.path.join(data, "plans.json"), {})
        self.assertTrue(all(not p.get("stale") and p["plans"][0]["price"] == "$20/month" for p in plans.values()))

    def test_backlog_waits_after_a_failed_request_and_keeps_todays_pricing_note(self):
        editor = self.counting_ai(fail=("note",))
        data, log = self.pipeline_day(editor)
        self.assertNotIn("backlog", editor.kinds)
        self.assertEqual(editor.kinds.count("note"), log["pricing_changes"])  # not asked again in the same run
        store = util.load_json(os.path.join(data, "entries.json"), [])
        self.assertEqual(sum(1 for e in store if e.get("editor") == "pricing-watch"), log["pricing_changes"])

    def test_backlog_stops_after_its_first_failed_request(self):
        editor = self.counting_ai(fail=("backlog",))
        data, log = self.pipeline_day(editor)
        self.assertEqual(editor.kinds.count("backlog"), 1)
        self.assertEqual(log["ai_backlog"], 0)

    def burst_run(self, grok_new):
        """One collection on 2026-12-02 after an earlier day, with `grok_new` fresh Grok entries."""
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        data, out = os.path.join(d, "data"), os.path.join(d, "public")
        os.makedirs(data)
        existing = FAKE["devin"]()[0]
        existing["first_seen"] = "2026-12-01"
        util.save_json(os.path.join(data, "entries.json"), [existing])
        for name, value in (("briefs.json", {}), ("plans.json", {}), ("seen.json", []), ("runs.json", [])):
            util.save_json(os.path.join(data, name), value)
        fresh = [{
            "id": f"grok-{i}", "agent": "grok", "title": f"Grok change {i}", "body": f"Detail {i}",
            "url": f"https://docs.x.ai/docs/release-notes#{i}", "published": "2026-12-02",
            "date_precision": "day", "source": "https://docs.x.ai/docs/release-notes",
        } for i in range(grok_new)]
        collect = lambda agent, **kw: [dict(e) for e in fresh] if agent == "grok" else []
        with mock.patch.object(sources, "collect", side_effect=collect), \
             mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
             mock.patch.object(run, "today", return_value="2026-12-02"):
            log = run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
        return data, out, log

    def test_burst_day_holds_newsletter_and_marks_day_for_review(self):
        from ticker import brevo
        data, out, log = self.burst_run(util.BURST_NEW_PER_SOURCE + 1)
        self.assertEqual(log["new_by_source"], {"grok": 21})
        self.assertEqual(log["hold"], {"reason": "burst", "limit": 20, "sources": {"grok": 21}})
        self.assertEqual(json.load(open(os.path.join(data, "runs.json")))[-1]["hold"]["sources"], {"grok": 21})
        with mock.patch.object(brevo, "api", side_effect=AssertionError("held day must not call Brevo")):
            result = brevo.send_daily_brief(data, "2026-12-02", key="k")
            state = open(os.path.join(data, "newsletter.json")).read()
            again = brevo.send_daily_brief(data, "2026-12-02", key="k")
            verify = brevo.verify_daily_brief(data, "2026-12-02", key="k")
        self.assertEqual((result["status"], again["status"], verify["status"]), ("held", "held", "held"))
        self.assertEqual(open(os.path.join(data, "newsletter.json")).read(), state)  # backup slots must not create timestamp-only commits
        self.assertEqual(json.loads(state)["campaigns"]["2026-12-02"]["status"], "held")
        site.build(data, out)
        today = open(os.path.join(out, "index.html")).read()
        self.assertIn('class="review-hold-note"><b>Held for review</b> · The newsletter for this day was not sent: one collection brought Grok 21 new', today)
        self.assertIn("Grok change 0", today)  # entries stay listed as collected
        self.assertIn("Held for review", open(os.path.join(out, "day-2026-12-02.html")).read())
        autonomy = open(os.path.join(out, "autonomy.html")).read()
        self.assertIn('<td>21 <span class="warn review-hold">· held for review: Grok 21 new</span></td>', autonomy)
        self.assertIn("<td>held for review</td>", autonomy)
        self.assertIn('Days held for review so far: <a href="day-2026-12-02.html">2026-12-02</a> (Grok 21 new).', autonomy)

    def test_hold_on_a_day_already_sent_does_not_claim_it_was_held(self):
        data, out, log = self.burst_run(util.BURST_NEW_PER_SOURCE + 1)
        util.save_json(os.path.join(data, "newsletter.json"), {"campaigns": {"2026-12-02": {"id": 12, "status": "sent"}}})
        site.build(data, out)
        today = open(os.path.join(out, "index.html")).read()
        self.assertIn("<b>Marked for review</b> · The newsletter for this day had already gone out", today)
        self.assertNotIn("was not sent", today)

    def test_hold_covers_an_unsent_draft_and_outlives_the_capped_run_log(self):
        from ticker import brevo
        data, out, log = self.burst_run(util.BURST_NEW_PER_SOURCE + 1)
        util.save_json(os.path.join(data, "newsletter.json"), {"campaigns": {"2026-12-02": {"id": 12, "status": "draft"}}})
        with mock.patch.object(brevo, "api", side_effect=AssertionError("held draft must not be sent")):
            self.assertEqual(brevo.send_daily_brief(data, "2026-12-02", key="k")["status"], "held")
            self.assertEqual(brevo.verify_daily_brief(data, "2026-12-02", key="k")["status"], "held")
        self.assertEqual(json.load(open(os.path.join(data, "newsletter.json")))["campaigns"]["2026-12-02"]["id"], 12)
        util.save_json(os.path.join(data, "runs.json"), [])
        site.build(data, out)
        self.assertIn("<b>Held for review</b> · The newsletter for this day was not sent", open(os.path.join(out, "day-2026-12-02.html")).read())
        self.assertIn('Days held for review so far: <a href="day-2026-12-02.html">2026-12-02</a> (Grok 21 new).', open(os.path.join(out, "autonomy.html")).read())

    def test_released_hold_sends_once_and_stays_marked(self):
        from ticker import brevo
        data, out, log = self.burst_run(util.BURST_NEW_PER_SOURCE + 1)
        runs = json.load(open(os.path.join(data, "runs.json")))
        runs[-1]["hold"]["released"] = "2026-12-02T20:00:00+00:00"
        util.save_json(os.path.join(data, "runs.json"), runs)
        util.save_json(os.path.join(data, "newsletter.json"), {"campaigns": {"2026-12-02": {"name": "x", "status": "held", "hold": log["hold"]}}})
        self.assertIsNone(util.day_hold(runs, "2026-12-02"))
        self.assertEqual(util.day_hold(runs, "2026-12-02", include_released=True)["released"], "2026-12-02T20:00:00+00:00")
        with mock.patch.object(brevo, "find_campaign", return_value=None), \
             mock.patch.object(brevo, "choose_list", return_value={"id": 7, "name": "Agent-Ticker Daily"}), \
             mock.patch.object(brevo, "choose_sender", return_value={"id": 3, "name": "Agent-Ticker"}), \
             mock.patch.object(brevo, "api", return_value={"id": 42, "status": "sent"}) as api:
            self.assertEqual(brevo.send_daily_brief(data, "2026-12-02", key="k")["status"], "sent")
            self.assertEqual(brevo.send_daily_brief(data, "2026-12-02", key="k")["status"], "skipped")
        self.assertEqual([c.args[1:3] for c in api.call_args_list].count(("POST", "/emailCampaigns/42/sendNow")), 1)
        campaign = json.load(open(os.path.join(data, "newsletter.json")))["campaigns"]["2026-12-02"]
        self.assertEqual(campaign["hold"]["released"], "2026-12-02T20:00:00+00:00")
        util.save_json(os.path.join(data, "newsletter.json"), {"campaigns": {"2026-12-02": {"id": 12, "status": "draft", "hold": log["hold"]}}})
        with mock.patch.object(brevo, "api", return_value={"id": 12, "status": "sent"}):
            self.assertEqual(brevo.send_daily_brief(data, "2026-12-02", key="k")["status"], "sent")
        self.assertEqual(json.load(open(os.path.join(data, "newsletter.json")))["campaigns"]["2026-12-02"]["hold"]["released"], "2026-12-02T20:00:00+00:00")
        site.build(data, out)
        self.assertIn("<b>Released after review</b> · One collection brought Grok 21 new", open(os.path.join(out, "index.html")).read())
        self.assertIn("the newsletter for this day went out", open(os.path.join(out, "index.html")).read())
        self.assertIn("· held for review, released: Grok 21 new", open(os.path.join(out, "autonomy.html")).read())
        state = json.load(open(os.path.join(data, "newsletter.json")))
        state["campaigns"]["2026-12-02"]["status"] = "in_process"
        util.save_json(os.path.join(data, "newsletter.json"), state)
        site.build(data, out)
        today = open(os.path.join(out, "index.html")).read()
        self.assertIn("the newsletter for this day was handed to Brevo for sending", today)
        self.assertNotIn("went out", today)

    def test_normal_day_is_not_held_and_newsletter_sends(self):
        from ticker import brevo
        data, out, log = self.burst_run(util.BURST_NEW_PER_SOURCE)
        self.assertEqual(log["new_by_source"], {"grok": 20})
        self.assertNotIn("hold", log)
        self.assertIsNone(util.day_hold(json.load(open(os.path.join(data, "runs.json"))), "2026-12-02"))
        with mock.patch.object(brevo, "find_campaign", return_value=None), \
             mock.patch.object(brevo, "choose_list", return_value={"id": 7, "name": "Agent-Ticker Daily"}), \
             mock.patch.object(brevo, "choose_sender", return_value={"id": 3, "name": "Agent-Ticker"}), \
             mock.patch.object(brevo, "api", return_value={"id": 42, "status": "sent"}) as api:
            result = brevo.send_daily_brief(data, "2026-12-02", key="k")
        self.assertEqual(result["status"], "sent")
        self.assertIn(("POST", "/emailCampaigns/42/sendNow"), [c.args[1:3] for c in api.call_args_list])
        today = open(os.path.join(out, "index.html")).read()
        self.assertNotIn("review-hold-note", today)
        autonomy = open(os.path.join(out, "autonomy.html")).read()
        self.assertNotIn("review-hold", autonomy)
        self.assertIn("No day has been held for review since this check started.", autonomy)
        self.assertIn("Improvement shipped from the loop on 2 December 2026:", autonomy)
        self.assertIn("Improvement shipped from the loop on 3 December 2026:</b> the daily run needs fewer AI requests.", autonomy)
        self.assertIn("Latest improvement shipped on 7 December 2026", autonomy)
        self.assertIn("Improvement shipped from the loop on 7 December 2026:</b> the daily collection now has a second, independent morning trigger", autonomy)
        self.assertIn("skip_if_ran_today=true", autonomy)
        self.assertIn("If one source brings more than 20 new entries in a single collection, the newsletter is held for that day", autonomy)

    def test_first_run_backfill_is_not_held(self):
        self.assertIsNone(run.burst_hold({"devin": 20, "grok": 3}))
        self.assertEqual(run.burst_hold({"devin": 276})["sources"], {"devin": 276})
        with tempfile.TemporaryDirectory() as d:
            data, out = os.path.join(d, "data"), os.path.join(d, "public")
            big = [{"id": f"d{i}", "agent": "devin", "title": f"T{i}", "body": f"B{i}", "url": "https://docs.devin.ai/x", "published": "2026-11-20", "date_precision": "day"} for i in range(30)]
            with mock.patch.object(sources, "collect", side_effect=lambda a, **kw: [dict(e) for e in big] if a == "devin" else []), \
                 mock.patch.object(pricing, "fetch", return_value="Pro\n$20 per month"), \
                 mock.patch.object(run, "today", return_value="2026-11-24"):
                log = run.run(data, out, backfill_days=30, editor=ai.Editor(token=""))
            self.assertEqual(log["new_by_source"], {"devin": 30})
            self.assertNotIn("hold", log)

    def test_merge_keeps_month_published_separate_from_first_seen_and_drops_old_reworded_items(self):
        existing = [sources.entry("grok", "Already tracked", "Body", "https://docs.x.ai", "2026-11-01", sources.SOURCES["grok"], precision="month")]
        existing[0]["first_seen"] = "2026-11-24"
        old_reworded = sources.entry("grok", "Grok 4.20 and Grok 4.20 multi-agent are live", "Old March release.", "https://docs.x.ai", "2026-03-01", sources.SOURCES["grok"], precision="month")
        old_reworded["id"] = util.stable_id("grok", old_reworded["title"])
        current_month = sources.entry("grok", "December API update", "New December release.", "https://docs.x.ai", "2026-12-01", sources.SOURCES["grok"], precision="month")
        current_month["id"] = util.stable_id("grok", current_month["title"])
        seen = set()

        new = run.merge(existing, [old_reworded, current_month], "2026-12-15", 30, seen)

        self.assertEqual([e["title"] for e in new], ["December API update"])
        self.assertEqual(new[0]["published"], "2026-12-01")
        self.assertEqual(new[0]["date_precision"], "month")
        self.assertEqual(new[0]["first_seen"], "2026-12-15")
        self.assertIn(old_reworded["id"], seen)
        self.assertTrue(run.in_brief_window(new[0], "2026-12-12"))
        self.assertFalse(run.in_brief_window(old_reworded, "2026-12-12"))

        # Month-precision item from late October seen on Nov 20 (20 days after Oct 31) stays inside the 45-day window
        late_oct = sources.entry("grok", "Late October update", "Body.", "https://docs.x.ai", "2026-10-01", sources.SOURCES["grok"], precision="month")
        late_oct["id"] = util.stable_id("grok", late_oct["title"])
        kept_oct = run.merge(existing, [late_oct], "2026-11-20", 30, set())
        self.assertEqual([e["id"] for e in kept_oct], [late_oct["id"]])

    def test_merge_dedupes_same_content_under_renamed_guid_but_keeps_distinct_same_day_items(self):
        src = "https://x.ai/changelog/build/rss.xml"
        existing = [sources.entry("grok", "Grok Build 1.0.92", "Fixes and improvements.", "https://x.ai/changelog/build#v1.0.92", "2026-11-19", src)]
        existing[0]["id"] = util.stable_id("grok", "https://x.ai/changelog/build#v1.0.92")
        existing[0]["first_seen"] = "2026-11-29"
        renamed_dup = sources.entry("grok", "Grok Build 1.0.92", "Fixes and improvements.", "https://grok.com/product/build/changelog#v1.0.92", "2026-11-19", src)
        renamed_dup["id"] = util.stable_id("grok", "https://grok.com/product/build/changelog#v1.0.92")
        distinct_same_day = sources.entry("grok", "Grok Build 1.0.92", "Different update body.", "https://grok.com/product/build/changelog#v1.0.92-b", "2026-11-19", src)
        distinct_same_day["id"] = util.stable_id("grok", "https://grok.com/product/build/changelog#v1.0.92-b")
        seen = set()

        new = run.merge(existing, [renamed_dup, distinct_same_day], "2026-12-01", 30, seen)

        self.assertEqual([e["id"] for e in new], [distinct_same_day["id"]])
        self.assertIn(renamed_dup["id"], seen)

        # Distinct same-host IDE releases (e.g. JetBrains vs Zed) with identical text must both be kept
        ide_a = sources.entry("gemini", "Antigravity IDE 2.1.0", "Same release text.", "https://antigravity.google/releases?tab=jetbrains", "2026-11-30", sources.SOURCES["gemini"])
        ide_a["id"] = util.stable_id("gemini", ide_a["title"], ide_a["url"])
        ide_b = sources.entry("gemini", "Antigravity IDE 2.1.0", "Same release text.", "https://antigravity.google/releases?tab=zed", "2026-11-30", sources.SOURCES["gemini"])
        ide_b["id"] = util.stable_id("gemini", ide_b["title"], ide_b["url"])
        ide_new = run.merge([], [ide_a, ide_b], "2026-12-01", 30, set())
        self.assertEqual([e["id"] for e in ide_new], [ide_a["id"], ide_b["id"]])

    def test_rss_includes_newly_discovered_month_precision_entry_past_50_newer_items(self):
        newer = []
        for i in range(55):
            e = sources.entry("devin", f"Devin update {i}", "Body.", "https://docs.devin.ai", "2026-12-10", sources.SOURCES["devin"])
            e["first_seen"] = "2026-12-10"
            newer.append(e)
        grok = sources.entry("grok", "December Grok release", "Body.", "https://docs.x.ai", "2026-12-01", sources.SOURCES["grok"], precision="month")
        grok["first_seen"] = "2026-12-15"
        feed = site.rss(newer + [grok], {})
        self.assertIn("December Grok release", feed)


if __name__ == "__main__":
    unittest.main()
