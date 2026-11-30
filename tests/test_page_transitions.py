"""Exercise transition direction using the tab order in the generated shell."""
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import unittest

from ticker import site

ROOT = Path(__file__).resolve().parents[1]


class ShellParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.script = None
        self.links = []
        self.in_nav = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "nav":
            self.in_nav = True
        if tag == "a" and self.in_nav:
            self.links.append(attrs["href"])
        if tag == "script" and attrs.get("src") == "page-transitions.js":
            self.script = attrs

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_nav = False


class PageTransitionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_direction_history_and_progressive_enhancement(self):
        parser = ShellParser()
        parser.feed(site.page("Today", "<h1>Today</h1>", "home"))
        self.assertEqual(parser.script["data-tabs"].split(","), parser.links)
        self.assertEqual(parser.script["blocking"], "render")
        subprocess.run(["node", str(ROOT / "tests/page-transitions.test.cjs"),
                        parser.script["data-tabs"]], check=True, cwd=ROOT)
