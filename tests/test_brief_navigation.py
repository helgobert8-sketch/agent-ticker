"""The summary link must expose every input change, not repeat the top five."""
import json
from pathlib import Path
import re
import tempfile
import unittest

from ticker import site


class BriefNavigationTests(unittest.TestCase):
    day = "2026-11-28"

    def entry(self, i, **overrides):
        return {"id": str(i), "agent": "devin", "title": f"Change {i}",
                "published": "2026-11-27", "first_seen": self.day,
                "url": "https://example.com/release", "takeaway": f"Details {i}",
                **overrides}

    def build(self, entries, count):
        with tempfile.TemporaryDirectory() as folder:
            data, out = Path(folder) / "data", Path(folder) / "public"
            data.mkdir()
            (data / "entries.json").write_text(json.dumps(entries))
            (data / "briefs.json").write_text(json.dumps({self.day: {
                "headline": "Daily summary", "bullets": [f"Summary {i}" for i in range(min(5, count))],
                "editor": "rules", "count": count,
            }}))
            site.build(str(data), str(out))
            return (out / "index.html").read_text(), (out / f"day-{self.day}.html").read_text()

    def section(self, html):
        return re.search(r'<section id="brief-changes".*?</section>', html, re.S).group()

    def test_twelve_previous_day_releases_are_linked_and_shown_in_full(self):
        home, day = self.build([self.entry(i) for i in range(12)], 12)
        target = 'href="day-2026-11-28.html#brief-changes"'
        self.assertIn(target, home)
        self.assertIn(target, day)
        section = self.section(day)
        self.assertIn("All 12 changes in this brief", section)
        self.assertIn("Found by Agent-Ticker on Sat, Nov 28, 2026", section)
        self.assertIn("source publication date, which may be earlier", section)
        self.assertIn("Fri, Nov 27, 2026", section)
        self.assertEqual(section.count('<article class="item"'), 12)
        for i in range(12):
            self.assertEqual(day.count(f'id="item-{i}"'), 1)

    def test_no_twenty_item_cap_and_no_old_backfill_or_duplicate_articles(self):
        entries = [self.entry(i, published=self.day if i == 0 else "2026-11-27") for i in range(25)]
        entries += [self.entry("price", published=self.day, pricing={"agent": "devin"}),
                    self.entry("old-backfill", published="2026-11-24"),
                    self.entry("later-discovery", published=self.day, first_seen="2026-11-29")]
        _, day = self.build(entries, 26)
        section = self.section(day)
        self.assertIn("All 26 changes in this brief", section)
        self.assertEqual(section.count('<article class="item"'), 26)
        self.assertIn('id="item-price"', section)
        self.assertNotIn('id="item-old-backfill"', section)
        self.assertNotIn('id="item-later-discovery"', section)
        self.assertIn("Other changes published on Sat, Nov 28, 2026", day)
        self.assertEqual(day.count('id="item-later-discovery"'), 1)
        self.assertEqual(day.count('id="item-0"'), 1)

    def test_quiet_brief_does_not_claim_old_discoveries_are_new_changes(self):
        home, day = self.build([self.entry("backfill", published="2026-11-24")], 0)
        self.assertNotIn("see all", home)
        self.assertIn("No new changes in this brief", self.section(day))
        self.assertNotIn("item-backfill", self.section(day))

    def brief(self, html):
        return re.search(r'<section class="brief">.*?</section>', html, re.S).group()

    def test_quiet_day_names_latest_earlier_change_and_stays_quiet(self):
        entries = [self.entry(1, title="Older change", published="2026-11-20"),
                   self.entry(2, title="Newest real change", published="2026-11-26")]
        home, _ = self.build(entries, 0)
        brief = self.brief(home)
        self.assertIn("Daily summary", brief)
        self.assertIn("Latest earlier change · Thu, Nov 26, 2026 · not today's news", brief)
        self.assertIn("Newest real change", brief)
        self.assertNotIn("Older change", brief)

    def test_day_with_changes_has_no_earlier_change_note(self):
        home, day = self.build([self.entry(i) for i in range(3)], 3)
        self.assertNotIn("Latest earlier change", home)
        self.assertNotIn("Latest earlier change", day)
