"""Filter chips: All, then the agents, then the categories, each group fenced off by a divider."""
import json
from pathlib import Path
import re
import tempfile
import unittest

from ticker import site
from ticker.sources import AGENTS


class FilterMarkupTests(unittest.TestCase):
    def test_dividers_follow_all_and_the_last_agent(self):
        html = site.filters()
        parts = re.findall(r'data-all|data-agent="([a-z-]+)"|data-cat="([a-z]+)"|class="sep"', html)
        tokens = ["all" if not a and not c and i == 0 else a or c or "sep" for i, (a, c) in enumerate(parts)]
        agents = list(AGENTS)
        self.assertEqual(tokens[:len(agents) + 3], ["all", "sep", *agents, "sep"])
        self.assertEqual(agents[0], "claude-code")
        self.assertEqual(agents[-1], "devin")
        self.assertEqual(tokens.count("sep"), 2)

    def test_empty_filter_message_starts_hidden(self):
        with tempfile.TemporaryDirectory() as folder:
            data, out = Path(folder) / "data", Path(folder) / "public"
            data.mkdir()
            (data / "entries.json").write_text("[]")
            site.build(str(data), str(out))
            html = (out / "index.html").read_text()
        self.assertIn('<p id="filter-empty" class="stale" hidden>No changes match these filters.</p>', html)

    def test_rarer_categories_reach_back_past_the_latest_three_days(self):
        def entry(i, day, cat):
            return {"id": f"e{i}", "agent": "codex", "title": f"Change {i}", "body": "", "url": "https://example.com",
                    "published": day, "category": cat, "editor": "rules"}
        entries = [entry(1, "2026-11-29", "feature"), entry(2, "2026-11-28", "feature"), entry(3, "2026-11-27", "feature"),
                   entry(4, "2026-11-20", "fix"), entry(5, "2026-11-19", "feature"), entry(6, "2026-10-01", "model")]
        with tempfile.TemporaryDirectory() as folder:
            data, out = Path(folder) / "data", Path(folder) / "public"
            data.mkdir()
            (data / "entries.json").write_text(json.dumps(entries))
            site.build(str(data), str(out))
            html = (out / "index.html").read_text()
        timeline = html[html.index('id="timeline"'):]
        self.assertIn('<section class="day hidden" data-older><h4>', timeline)
        self.assertIn('id="item-e4"', timeline)
        self.assertNotIn('id="item-e5"', timeline)
        self.assertNotIn('id="item-e6"', timeline)
        self.assertEqual(timeline.count("data-older"), 1)


    def test_admin_entries_reach_back_like_the_rarer_categories(self):
        def entry(i, day, section=None, agent="devin"):
            return {"id": f"e{i}", "agent": agent, "title": f"Change {i}", "body": "", "url": "https://example.com",
                    "published": day, "category": "feature", "editor": "rules", "section": section}
        entries = [entry(1, "2026-11-29"), entry(2, "2026-11-28"), entry(3, "2026-11-27"),
                   entry(4, "2026-11-20", "Security"), entry(5, "2026-11-19", "Sessions"), entry(6, "2026-11-18", "Security", "grok")]
        with tempfile.TemporaryDirectory() as folder:
            data, out = Path(folder) / "data", Path(folder) / "public"
            data.mkdir()
            (data / "entries.json").write_text(json.dumps(entries))
            site.build(str(data), str(out))
            html = (out / "index.html").read_text()
        timeline = html[html.index('id="timeline"'):]
        self.assertIn('id="item-e4" data-agent="devin" data-cat="feature" data-admin', timeline)
        self.assertNotIn('id="item-e5"', timeline)
        self.assertNotIn('id="item-e6"', timeline)


if __name__ == "__main__":
    unittest.main()
