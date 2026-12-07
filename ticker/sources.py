"""Collectors for official changelogs. Each returns a list of entry dicts."""
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

from .util import clip, clip_lines, fetch, github_headers, html_to_text, md_structure, md_to_text, parse_date, stable_id

ATOM = {"a": "http://www.w3.org/2005/Atom"}
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"

AGENTS = {
    "claude-code": {"name": "Claude Code", "maker": "Anthropic", "home": "https://claude.com/product/claude-code"},
    "codex": {"name": "Codex", "maker": "OpenAI", "home": "https://developers.openai.com/codex"},
    "gemini": {"name": "Gemini", "maker": "Google", "home": "https://antigravity.google"},
    "grok": {"name": "Grok", "maker": "xAI", "home": "https://docs.x.ai"},
    "cursor": {"name": "Cursor", "maker": "Anysphere (SpaceX)", "home": "https://cursor.com"},
    "devin": {"name": "Devin", "maker": "Cognition", "home": "https://devin.ai"},
}

SOURCES = {
    "devin": "https://docs.devin.ai/release-notes/overview.md",
    "claude-code": "https://github.com/anthropics/claude-code/releases.atom",
    "codex": "https://github.com/openai/codex/releases.atom",
    "cursor": "https://cursor.com/changelog/rss.xml",
    "gemini": "https://antigravity.google/docs/changelog.md",
    "grok": "https://docs.x.ai/docs/release-notes.md",
}

EXTRA_RSS_SOURCES = {
    "codex": ["https://learn.chatgpt.com/docs/changelog/rss.xml"],
    "cursor": ["https://cursor.com/docs/release-notes/rss.xml"],
    "grok": [
        "https://x.ai/changelog/build/rss.xml",
        "https://x.ai/changelog/bot/rss.xml",
    ],
}

RSS_CHANNEL_HOSTS = {
    "codex": {"chatgpt.com", "openai.com"},
    "cursor": {"cursor.com"},
    "grok": {"grok.com", "x.ai"},
}

GITHUB_RELEASES_API = {
    "claude-code": "https://api.github.com/repos/anthropics/claude-code/releases?per_page=30",
    "codex": "https://api.github.com/repos/openai/codex/releases?per_page=60",
    "gemini": "https://api.github.com/repos/google-antigravity/antigravity-cli/releases?per_page=30",
}

PRERELEASE = re.compile(r"(alpha|beta|rc|preview|nightly)", re.I)

MONTHS = "January February March April May June July August September October November December".split()


def entry(agent, title, body, url, published, source, precision="day"):
    return {
        "id": stable_id(agent, title.strip(), published or ""),
        "agent": agent,
        "title": clip(title, 160),
        "body": clip_lines(body, 1500),
        "url": url,
        "published": published,
        "date_precision": precision,
        "source": source,
    }


DATE_LINE = re.compile(r"^\*\*([A-Z][a-z]+ \d{1,2}, \d{4})\*\*$")
TITLE_LINE = re.compile(r"^(?:#{2,6} +(.+)|\*\*(.+)\*\*)$")


def parse_devin(md, url="https://docs.devin.ai/release-notes/overview"):
    """Items are headings or bold lines followed by text. A title followed directly by another title is a
    section; a title whose text is followed by deeper titles is an intro shared by those items."""
    out, day, section = [], None, None
    title, level, body, intros = None, 0, [], []

    def flush(next_level):
        nonlocal section
        if title and body and day and next_level > level:
            intros.append((level, " ".join(body)))
        elif title and body and day:
            text = " ".join([t for _, t in intros] + body)
            e = entry("devin", title, md_to_text(text), url, day, SOURCES["devin"])
            e["section"] = section
            out.append(e)
        elif title:
            section = title
        intros[:] = [(lv, t) for lv, t in intros if lv < next_level]

    for line in md.splitlines():
        line = line.strip()
        m = DATE_LINE.match(line)
        if m:
            flush(0)
            day, section, title, body, intros = parse_date(m.group(1)), None, None, [], []
            continue
        if not day or not line:
            continue
        t = TITLE_LINE.match(line)
        if t:
            new_level = len(line) - len(line.lstrip("#")) if t.group(1) else 7
            flush(new_level)
            title, level, body = (t.group(1) or t.group(2)).strip(), new_level, []
        elif title:
            body.append(line)
    flush(0)
    return out


def parse_xai(md, url="https://docs.x.ai/docs/release-notes", year_hint=None, month_hint=None):
    """Month headings without a year belong to year_hint, or the year before once they pass month_hint."""
    out, month, year = [], None, year_hint
    for block in re.split(r"^(?=#{2,3} )", md, flags=re.M):
        head, _, rest = block.partition("\n")
        if head.startswith("## "):
            name = head[3:].strip()
            m = re.match(r"([A-Z][a-z]+)(?: (\d{4}))?$", name)
            if m and m.group(1) in MONTHS:
                if month and MONTHS.index(m.group(1)) > MONTHS.index(month) and year:
                    year -= 1  # list runs newest first; wrapping past January means the year before
                elif not month and year and month_hint and MONTHS.index(m.group(1)) + 1 > month_hint:
                    year -= 1  # newest heading is still last year's month, e.g. "December" read in January
                month = m.group(1)
                if m.group(2):
                    year = int(m.group(2))
            continue
        if head.startswith("### ") and month and year:
            published = f"{year}-{MONTHS.index(month) + 1:02d}-01"
            title = head[4:].strip()
            e = entry("grok", title, md_to_text(rest), url, published, SOURCES["grok"], precision="month")
            e["id"] = stable_id("grok", title)
            out.append(e)
    return out


def feed_body(text):
    return html_to_text(text) if re.match(r"\s*<[a-z][a-z0-9]*[\s>]", text or "", re.I) else md_to_text(md_structure(text or ""))


def _host_matches(url, allowed_hosts):
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return any(host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts)


def validate_rss_channel(root, agent):
    """Reject a feed whose own channel identity belongs to another product."""
    allowed_hosts = RSS_CHANNEL_HOSTS.get(agent)
    if not allowed_hosts:
        return
    channel_link = root.findtext(".//channel/link") or ""
    if not channel_link:
        raise ValueError(f"{agent} RSS feed has no channel link to verify")
    if not _host_matches(channel_link, allowed_hosts):
        raise ValueError(f"{agent} RSS feed channel points to foreign host {urlparse(channel_link).netloc}")


def parse_rss(agent, xml_text, source, default_link, guid_ids=False):
    out = []
    root = ET.fromstring(xml_text)
    validate_rss_channel(root, agent)
    for item in root.iter("item"):
        title = item.findtext("title") or ""
        link = item.findtext("link") or default_link
        published = parse_date(item.findtext("pubDate") or "")
        body = item.findtext(CONTENT) or item.findtext("description") or ""
        e = entry(agent, title, feed_body(body), link, published, source)
        if guid_ids:
            e["id"] = stable_id(agent, item.findtext("guid") or link)
        out.append(e)
    return out


def parse_cursor(xml_text):
    return parse_rss("cursor", xml_text, SOURCES["cursor"], "https://cursor.com/changelog")


def parse_codex_changelog(xml_text, github_versions=()):
    """Keep product updates and CLI releases missing from GitHub's limited release window."""
    items = parse_rss("codex", xml_text, EXTRA_RSS_SOURCES["codex"][0], "https://developers.openai.com/codex/changelog", guid_ids=True)
    out = []
    for e in items:
        match = re.match(r"Codex CLI Release:\s*([\w.-]+)\s*$", e["title"], re.I)
        if not match:
            out.append(e)
            continue
        version = match.group(1)
        if not github_versions or version in github_versions:
            continue
        e["title"] = f"Codex CLI {version}"
        e["id"] = stable_id("codex", e["title"], e["published"] or "")  # same identity as the GitHub release
        out.append(e)
    return out


ANTIGRAVITY_VERSION = re.compile(r"^### \[v?([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$", re.M)
ANTIGRAVITY_DATE = re.compile(r"^([A-Z][a-z]+ \d{1,2}, \d{4})$", re.M)


def parse_antigravity(md, url="https://antigravity.google/docs/changelog"):
    """One entry per Antigravity product release; the page groups releases under product sections."""
    sections, surface, lines = [], None, []
    for line in md.splitlines():
        if line.startswith("## "):
            if surface:
                sections.append((surface, "\n".join(lines)))
            surface, lines = line[3:].strip(), []
        elif surface:
            lines.append(line)
    if surface:
        sections.append((surface, "\n".join(lines)))

    out = []
    for surface, text in sections:
        matches = list(ANTIGRAVITY_VERSION.finditer(text))
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            chunk = text[match.end() : end]
            date_match = ANTIGRAVITY_DATE.search(chunk)
            if not date_match:
                continue
            rest = chunk[date_match.end() :]
            title_match = re.search(r"^### +(.+)$", rest, re.M)
            headline = title_match.group(1).strip() if title_match else ""
            body = rest[title_match.end() :] if title_match else rest
            body = re.sub(r"\n?---\s*$", "", (headline + "\n" + body).strip())
            product = surface if surface.startswith("Antigravity") else f"Antigravity {surface}"
            version = match.group(1).strip().lstrip("v")
            title = f"{product} {version}"
            link = urljoin(url, match.group(2))
            e = entry("gemini", title, md_to_text(body), link, parse_date(date_match.group(1)), SOURCES["gemini"])
            # CLI releases match the faster GitHub release; other surfaces need their link because IDE platforms reuse versions.
            e["id"] = stable_id("gemini", title) if product == "Antigravity CLI" else stable_id("gemini", title, link)
            out.append(e)
    return out


def _release_title(agent, tag):
    name = {"claude-code": "Claude Code", "codex": "Codex CLI", "gemini": "Antigravity CLI"}[agent]
    version = re.sub(r"^(rust-)?v?", "", tag)
    return f"{name} {version}"


def parse_github_atom(agent, xml_text):
    out = []
    for e in ET.fromstring(xml_text).findall("a:entry", ATOM):
        tag = e.findtext("a:title", "", ATOM)
        if PRERELEASE.search(tag):
            continue
        link = e.find("a:link", ATOM).get("href")
        body = md_structure(html_to_text(e.findtext("a:content", "", ATOM)))
        if len(body) < 40:
            continue
        published = parse_date(e.findtext("a:updated", "", ATOM))
        out.append(entry(agent, _release_title(agent, tag), body, link, published, SOURCES[agent]))
    return out


def parse_github_api(agent, json_text):
    out = []
    for r in json.loads(json_text):
        if r.get("prerelease") or r.get("draft") or PRERELEASE.search(r.get("tag_name", "")):
            continue
        body = md_to_text(md_structure(r.get("body") or ""))
        if len(body) < 40:
            continue
        published = parse_date(r.get("published_at") or r.get("created_at") or "")
        e = entry(agent, _release_title(agent, r["tag_name"]), body, r["html_url"], published, r["url"])
        if agent == "gemini":
            e["id"] = stable_id(agent, e["title"])
        out.append(e)
    return out


class PartialSourceError(Exception):
    """One source failed while another source for the same agent still produced entries."""

    def __init__(self, entries, failures):
        super().__init__("; ".join(failures))
        self.entries = entries
        self.failures = failures


def collect(agent, year_hint=None, month_hint=None):
    """Fetch one agent's official changelogs. Raises on network/parse failure."""
    if agent not in AGENTS:
        raise KeyError(agent)
    calls = []
    github_versions = set()

    def github():
        items = parse_github_api(agent, fetch(GITHUB_RELEASES_API[agent], headers=github_headers()))  # github.com's robots.txt disallows *.atom
        if agent == "codex":
            github_versions.update(e["title"].removeprefix("Codex CLI ") for e in items)
        return items

    if agent == "devin":
        calls.append((SOURCES[agent], lambda: parse_devin(fetch(SOURCES[agent]))))
    elif agent == "claude-code":
        calls.append((GITHUB_RELEASES_API[agent], github))
    elif agent == "codex":
        calls.append((GITHUB_RELEASES_API[agent], github))
        calls.extend((url, lambda url=url: parse_codex_changelog(fetch(url), github_versions)) for url in EXTRA_RSS_SOURCES[agent])
    elif agent == "cursor":
        calls.append((SOURCES[agent], lambda: parse_cursor(fetch(SOURCES[agent]))))
        calls.extend((url, lambda url=url: parse_rss(agent, fetch(url), url, "https://cursor.com/docs/release-notes", guid_ids=True)) for url in EXTRA_RSS_SOURCES[agent])
    elif agent == "gemini":
        calls.append((GITHUB_RELEASES_API[agent], github))
        calls.append((SOURCES[agent], lambda: parse_antigravity(fetch(SOURCES[agent]))))
    elif agent == "grok":
        calls.append((SOURCES[agent], lambda: parse_xai(fetch(SOURCES[agent]), year_hint=year_hint, month_hint=month_hint)))
        calls.extend((url, lambda url=url: parse_rss(agent, fetch(url), url, url.removesuffix("/rss.xml"), guid_ids=True)) for url in EXTRA_RSS_SOURCES[agent])

    entries, failures = [], []
    for label, call in calls:
        try:
            entries.extend(call())
        except Exception as exc:
            failures.append(f"{label}: {type(exc).__name__}: {exc}"[:200])
    if failures and entries:
        raise PartialSourceError(entries, failures)
    if failures:
        raise RuntimeError(failures[0])
    return entries
