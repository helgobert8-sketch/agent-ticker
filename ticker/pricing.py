"""Pricing watch: snapshot official pricing pages as text and detect changes."""
import difflib
import os
import re

from .util import fetch, html_to_text, load_json, md_to_text, save_json

NORMALIZE_VERSION = 2  # bump when normalize() changes: snapshots are then re-based without a pricing alert

PRICING_PAGES = {
    "devin": "https://devin.ai/pricing",
    "claude-code": "https://claude.com/pricing",
    "codex": "https://developers.openai.com/codex/pricing.md",
    "cursor": "https://cursor.com/pricing",
    "gemini": "https://gemini.google/subscriptions/",  # Google AI plan prices; Antigravity quotas depend on those plans
    "grok": "https://docs.x.ai/docs/models.md",
}

EXTRA_PRICING_PAGES = {
    "gemini": ["https://antigravity.google/docs/plans.md"],  # Antigravity quotas sit outside the consumer subscription price page
}

HTML_TAG = re.compile(r"</?[a-z][a-z0-9]*\b[^>]*>")  # lowercase only: MDX components carry prices in props
NOISE = re.compile(r"(dpl_[A-Za-z0-9]+|\?[^ )]*&w=\d+[^ )]*|\b\d{10,}\b)")
IGNORED_PRICE_TEXT = re.compile(r"(?:𝕏\s*Money|\bAPY\b|cashback)", re.I)


def normalize(raw, prefer_article=False):
    looks_html = raw.lstrip().startswith("<")
    if looks_html:
        text = html_to_text(raw, prefer_article=prefer_article)
    else:
        text = md_to_text(raw)
        text = HTML_TAG.sub("", text)  # markdown pages embed HTML tables
    text = NOISE.sub("", text)
    lines = [line.strip() for line in text.splitlines()]
    keep = [line for line in lines if line and len(line) < 400]
    return "\n".join(keep)


def price_lines(text):
    """Lines that carry prices or plan limits; the part of a pricing page worth diffing."""
    pat = re.compile(r"(\$\s?\d|€\s?\d|\d+\s?(?:USD|EUR)|per (?:month|user|seat|year)|/\s?(?:mo|month|1M|million)|credits?|quota|free|plan|tier|tokens?|rate limits?|usage limits?)", re.I)
    return [line for line in text.splitlines() if pat.search(line)]


def diff(old, new, limit=40):
    old_lines, new_lines = price_lines(old), price_lines(new)
    added, removed = [], []
    for line in difflib.ndiff(old_lines, new_lines):
        if line.startswith("+ "):
            added.append(line[2:])
        elif line.startswith("- "):
            removed.append(line[2:])
    return added[:limit], removed[:limit]


def snapshot_path(data_dir, agent):
    return os.path.join(data_dir, "pricing", f"{agent}.txt")


def check(agent, data_dir, raw=None):
    """Return dict(changed, added, removed, text). First snapshot is never a change."""
    page_texts = []
    if raw is not None:
        text = normalize(raw)
    else:
        pages = [PRICING_PAGES[agent], *EXTRA_PRICING_PAGES.get(agent, [])]
        page_texts = [(page, normalize(fetch(page))) for page in pages]
        text = "\n".join(page_text for _, page_text in page_texts)
    path = snapshot_path(data_dir, agent)
    vpath = os.path.join(data_dir, "pricing", "versions.json")
    versions = load_json(vpath, None)
    rebased = versions is not None and versions.get(agent) != NORMALIZE_VERSION
    old = open(path).read() if os.path.exists(path) else None
    result = {"agent": agent, "url": PRICING_PAGES[agent], "text": text, "first": old is None, "rebased": rebased and old is not None}
    if old is None or rebased:
        result.update(changed=False, added=[], removed=[])
    else:
        added, removed = diff(old, text)
        significant = [line for line in added + removed if not IGNORED_PRICE_TEXT.search(line)]
        result.update(changed=bool(significant), ignored_text_changed=bool((added or removed) and not significant), added=added, removed=removed)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text + "\n")
    extra_url = None
    for index, (page, page_text) in enumerate(page_texts[1:], 1):
        extra_path = snapshot_path(data_dir, f"{agent}-extra-{index}")
        old_extra = open(extra_path).read() if os.path.exists(extra_path) else None
        if old_extra is not None:
            extra_added, extra_removed = diff(old_extra, page_text)
            if extra_added or extra_removed:
                extra_url = page
        with open(extra_path, "w") as f:
            f.write(page_text + "\n")
    if extra_url and result.get("changed"):
        result["url"] = extra_url
    save_json(vpath, {**(versions or {}), agent: NORMALIZE_VERSION})
    return result
