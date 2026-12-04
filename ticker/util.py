import hashlib
import html
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

USER_AGENT = "AgentTicker/1.0 (+https://github.com/helgobert8-sketch/agent-ticker)"


ROBOTS_EXEMPT = {"api.github.com"}  # a documented REST API, not a crawled website
_robots_cache = {}


class RobotsDisallowed(Exception):
    pass


def _get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch(url, headers=None, timeout=30):
    """GET a page, but only if the site's robots.txt allows it."""
    if not robots_allows(robots_rules(url), url):
        raise RobotsDisallowed(f"robots.txt disallows {url}")
    return _get(url, headers, timeout)


def robots_rules(url):
    parts = urlsplit(url)
    if parts.netloc in ROBOTS_EXEMPT:
        return []
    key = f"{parts.scheme}://{parts.netloc}"
    if key not in _robots_cache:
        try:
            _robots_cache[key] = parse_robots(_get(key + "/robots.txt", timeout=15))
        except urllib.error.HTTPError as exc:
            if exc.code >= 500:
                raise
            _robots_cache[key] = [(False, "/")] if exc.code in (401, 403) else []
    return _robots_cache[key]


def parse_robots(text, agent="agentticker"):
    """Return [(allow, path)] for our user agent, falling back to the '*' group."""
    groups, current, in_rules = [], None, False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, val = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if current is None or in_rules:
                current, in_rules = {"agents": [], "rules": []}, False
                groups.append(current)
            current["agents"].append(val.lower())
        elif key in ("allow", "disallow") and current is not None:
            in_rules = True
            if val:
                current["rules"].append((key == "allow", val))
    mine = [g for g in groups if any(a != "*" and a in agent for a in g["agents"])]
    return [r for g in (mine or [g for g in groups if "*" in g["agents"]]) for r in g["rules"]]


def robots_allows(rules, url):
    """Longest matching rule wins, Allow wins ties; supports * and $ like Google and GitHub use."""
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    best = (-1, True)
    for allow, rule in rules:
        rx = re.escape(rule).replace(r"\*", ".*")
        if rx.endswith(r"\$"):
            rx = rx[:-2] + "$"
        if re.match(rx, path):
            best = max(best, (len(rule), allow))
    return best[1]


def github_headers():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def stable_id(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def today():
    return datetime.now(timezone.utc).date().isoformat()


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# Per-source new entries in one collection above which the day is held for review.
# Daily collections (launch backfill and the 2026-11-29 source expansion aside) stayed at or
# below 14 per source; the 2026-12-01 run brought 70 Grok entries, mostly reworded older ones.
BURST_NEW_PER_SOURCE = 20


def day_hold(runs, day, include_released=False):
    """The review hold a collection run put on this UTC day, or None.

    A hold the owner released after review (`"released": <iso time>` on the run's hold) no longer holds the
    newsletter; with include_released it is still returned, carrying that "released" time.
    """
    holds = [r["hold"] for r in runs if r.get("date") == day and r.get("hold")]
    released = [h["released"] for h in holds if h.get("released")]
    if not include_released:
        holds = [h for h in holds if not h.get("released")]
    if not holds:
        return None
    burst = {}
    for h in holds:
        for agent, n in (h.get("sources") or {}).items():
            burst[agent] = max(n, burst.get(agent, 0))
    out = {"reason": holds[0].get("reason", "burst"), "limit": holds[0].get("limit", BURST_NEW_PER_SOURCE), "sources": burst}
    if include_released and len(released) == len(holds):
        out["released"] = max(released)
    return out


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "br", "section", "ul", "ol", "table"}
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}

    def __init__(self, prefer_article=False):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.article_parts = []
        self.article_depth = 0
        self.main_parts = []
        self.main_depth = 0
        self.prefer_article = prefer_article
        self.skip = 0
        self.footnote_links = 0

    def append(self, text):
        self.parts.append(text)
        if self.article_depth:
            self.article_parts.append(text)
        if self.main_depth:
            self.main_parts.append(text)

    @staticmethod
    def footnote_link(tag, attrs):
        if tag != "a":
            return False
        attrs = dict(attrs)
        label = (attrs.get("aria-label") or "").lower()
        classes = attrs.get("class") or ""
        return attrs.get("href", "").startswith("#footnote") or "footnote" in classes or label.startswith("show footnote")

    def handle_starttag(self, tag, attrs):
        if self.footnote_link(tag, attrs):
            self.footnote_links += 1
            self.skip += 1
        if self.prefer_article and tag == "article" and not self.skip:
            self.article_depth += 1
        if self.prefer_article and tag == "main" and not self.skip:
            self.main_depth += 1
        if tag in self.SKIP or (self.prefer_article and tag == "nav"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.append("\n")
        if tag == "li" and not self.skip:
            self.append("- ")

    def handle_endtag(self, tag):
        if tag == "a" and self.footnote_links:
            self.footnote_links -= 1
            self.skip -= 1
        elif (tag in self.SKIP or (self.prefer_article and tag == "nav")) and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.append("\n")
        if self.prefer_article and tag == "article" and self.article_depth:
            self.article_depth -= 1
        if self.prefer_article and tag == "main" and self.main_depth:
            self.main_depth -= 1

    def handle_data(self, data):
        if not self.skip:
            self.append(data)


def html_to_text(markup, prefer_article=False):
    p = _TextExtractor(prefer_article=prefer_article)
    p.feed(markup)
    parts = p.parts
    if prefer_article:  # article, else main, else the whole page; navigation is left out
        parts = next((c for c in (p.article_parts, p.main_parts) if "".join(c).strip()), p.parts)
    text = "".join(parts)
    lines = [re.sub(r"[ \t\xa0]+", " ", line).strip() for line in text.splitlines()]
    out, blank = [], False
    for line in lines:
        if not line:
            if not blank and out:
                out.append("")
            blank = True
            continue
        out.append(line)
        blank = False
    return "\n".join(out).strip()


def md_structure(text):
    """Headings become 'Heading:' and list markers '•'; nothing else is touched."""
    text = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", r"\1:", text, flags=re.M)
    return re.sub(r"^\s*[-*+]\s+", "• ", text, flags=re.M)


def md_to_text(md):
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    md = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>])", r"\1", md)
    md = re.sub(r"\*{1,3}|`+", "", md)
    md = re.sub(r"(?<![\w\\])_{1,3}(?=\S)|(?<=\S)_{1,3}(?!\w)", "", md)
    return html.unescape(md).strip()


def clip_lines(text, n):
    """Like clip, but keeps line breaks so list items stay separate."""
    text = "\n".join(re.sub(r"[ \t]+", " ", l).strip() for l in (text or "").splitlines() if l.strip())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def clip(text, n):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def parse_date(value):
    value = value.strip()
    for fmt in ("%B %d, %Y", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=False)
        f.write("\n")


def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days
