"""Filter chips: All, then the agents, then the categories, each group fenced off by a divider."""
import re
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


if __name__ == "__main__":
    unittest.main()
