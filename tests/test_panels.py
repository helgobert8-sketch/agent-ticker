import unittest

from ticker import panels


class PanelCounts(unittest.TestCase):
    def test_figures_follow_the_supplied_page_data_not_fixed_demos(self):
        self.assertIn('>05</strong>', panels.stack([('A', 2), ('B', 3)], 7))
        self.assertIn('2 products · 7 evidence categories', panels.stack([('A', 2), ('B', 3)], 7))
        self.assertIn('>14</strong>', panels.map_panel(7, 2, 14))
        self.assertEqual(panels.map_panel(7, 2, 14).count('<i style='), 14)
        prices = panels.pricing({'a': {'plans': [1, 2]}, 'b': {'plans': [3]}}, {'a': 'A'})
        self.assertIn('>02</strong>', prices)
        self.assertIn('product price summaries', prices)
        self.assertIn('3 named plan rows', prices)
        dates = ['2026-11-30', '2026-11-29']
        self.assertIn('>02</strong>', panels.archive(dates))
        self.assertIn('oldest page 2026-11-29', panels.archive(dates))
        self.assertIn('>11</strong>', panels.autonomy(11, ['Read', 'Publish'], 4))
        self.assertIn('2 pipeline steps · 4 scheduled runs', panels.autonomy(11, ['Read', 'Publish'], 4))

    def test_empty_pages_never_invent_activity_or_dates(self):
        for html in [panels.stack([], 0), panels.map_panel(0, 0, 0), panels.pricing({}, {}),
                     panels.archive([]), panels.autonomy(0, [], 0)]:
            self.assertIn('>00</strong>', html)
        self.assertNotIn('<time', panels.archive([]))

    def test_data_labels_are_escaped_before_trusted_hero_insertion(self):
        self.assertNotIn('<script>', panels.stack([('<script>', 1)], 1))
        self.assertNotIn('<script>', panels.pricing({'x': {'plans': []}}, {'x': '<script>'}))
        self.assertNotIn('<script>', panels.autonomy(1, ['<script>'], 1))
