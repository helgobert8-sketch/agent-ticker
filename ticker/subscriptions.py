"""Monitor the subscription map's primary sources and related ticker items."""
import hashlib
import os
import re
from collections import Counter

from .pricing import normalize
from .util import clip, fetch, load_json, save_json

BASELINE = "subscription_map_baseline_2026-11-25.json"
SOURCE_WATCH_VERSION = 4  # independent of pricing snapshots: bump when source-watch normalization or line hashes change
MONITOR = "subscription_map_monitor.json"
TICKER_VENDOR = {"claude-code": "claude", "codex": "chatgpt", "grok": "grok", "cursor": "cursor", "devin": "devin", "gemini": "gemini"}
ROW_TERMS = {
    "price_plans": r"\b(?:pricing|price changes?|subscription tiers?|plan pricing|monthly price)\b",
    "billing_model": r"\b(?:billing|overage|top[ -]?ups?|pay.as.you.go|prepaid credits|usage.based)\b",
    "usage_limits": r"\b(?:rate limits?|usage limits?|quotas?|allowances?|weekly (?:cap|pool|limit))\b",
    "top_model_access": r"\b(?:model (?:access|availability|picker|selection|support)|(?:adds? support|now available) for [^.\n]{0,25}(?:model|opus|sonnet|gpt|grok|gemini|swe)|(?:opus|sonnet|fable|gpt|grok|gemini|swe)[ -]\d+(?:\.\d+)*\b[^.\n]{0,30}\b(?:available|support|launch|preview))\b",
    "coding_agent": r"\b(?:coding agents?|remote agents?|cloud (?:agents?|sessions?|coding)|local agents?|agent (?:in|for) (?:your |the )?(?:IDE|terminal))\b",
    "always_on_agent": r"\b(?:scheduled (?:tasks?|actions?|runs?|sessions?|automations?|routines?)|scheduling|recurring (?:tasks?|runs?|work)|cloud routines?)\b",
    "cloud_coding_agent": r"\b(?:cloud (?:agents?|sessions?|coding)|remote agents?|background (?:agents?|coding))\b",
    "event_triggered_agent": r"\b(?:event.triggered|webhooks?|GitHub triggers?|Slack triggers?|triggered automations?)\b",
    "persistent_agent": r"\b(?:always.on|persistent agents?|personal agents?|coordinator agents?|ongoing (?:work|projects?)|Devin Bots?|Grok Bot|dots)\b",
    "bot_teams": r"\b(?:bot teams?|role.bots?|specialist bots?|multi.agent|agent teams?|agent orchestration|coordinat(?:e|ion)|delegat(?:e|ion)|Devin Bots?|Grok Bots?)\b",
}
ROW_PATTERNS = {row: re.compile(pattern, re.I) for row, pattern in ROW_TERMS.items()}
RELATIVE_UPDATE_LINE = re.compile(
    r"^updated:?\s+(?:(?:over\s+)?(?:\d+|a|an)\s+(?:minute|hour|day|week|month|year)s?\s+ago|yesterday)$",
    re.I,
)


def normalize_source(raw):
    return "\n".join(line for line in normalize(raw, prefer_article=True).splitlines() if not RELATIVE_UPDATE_LINE.fullmatch(line))


LIST_MARKER = re.compile(r"^[-•*](?:\s+|$)")
LINE_LIMIT = 160


def display_line(line):
    """A changed source line as shown on the map: no list marker, no punctuation-only lines, cut on a word."""
    line = LIST_MARKER.sub("", line.strip())
    if not re.search(r"\w", line):
        return ""
    if len(line) == LINE_LIMIT and not line.endswith("…"):  # stored before word-boundary clipping
        return line.rsplit(" ", 1)[0] + "…"
    return clip(line, LINE_LIMIT)


def line_hashes(text):
    return [hashlib.sha256(line.encode()).hexdigest()[:16] for line in text.splitlines()]


def added_lines(text, before, hashes):
    old_counts = Counter(before.get("line_hashes", []))
    new_counts = Counter(hashes)
    added = new_counts - old_counts
    lines = []
    for line, digest in zip(text.splitlines(), hashes):
        if added[digest]:
            added[digest] -= 1
            if shown := display_line(line):
                lines.append(shown)
        if len(lines) == 5:
            break
    return lines


def load(data_dir):
    return load_json(os.path.join(data_dir, BASELINE), None), load_json(os.path.join(data_dir, MONITOR), {})


def refresh(data_dir, items, day):
    baseline, state = load(data_dir)
    if not baseline:
        return None
    rows = baseline["rows"]
    urls = dict.fromkeys(cell["source_url"] for row in rows.values() for cell in row.values())
    old_sources = state.get("sources", {})
    sources = {}
    for url in urls:
        before = old_sources.get(url, {})
        record = sources[url] = {k: v for k, v in before.items() if k != "error"}
        content = None
        errors = []
        for _attempt in range(2):
            try:
                content = normalize_source(fetch(url, timeout=25))
                if not content:
                    raise ValueError("No readable text")
                break
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
        else:
            record["error"] = ("after 2 attempts: " + "; ".join(errors))[:200]
            continue
        digest = hashlib.sha256(content.encode()).hexdigest()
        hashes = line_hashes(content)
        same_version = before.get("version") == SOURCE_WATCH_VERSION
        if same_version and before.get("hash") and before["hash"] != digest:
            record["changed"] = day
            changed_lines = added_lines(content, before, hashes)
            if changed_lines:
                record["changed_lines"] = changed_lines
            else:
                record.pop("changed_lines", None)
        record.update(hash=digest, checked=day, version=SOURCE_WATCH_VERSION, line_hashes=hashes)

    updates = state.get("updates", {})
    matches = 0
    for item in items:
        vendor = TICKER_VENDOR.get(item["agent"])
        if vendor is None:
            continue
        text = "\n".join((item["title"], item.get("body", "")))
        for row, pattern in ROW_PATTERNS.items():
            cell = rows.get(row, {}).get(vendor)
            if not cell or cell["checked"] > day or not pattern.search(text):
                continue
            updates.setdefault(row, {})[vendor] = {
                "date": day, "id": item["id"], "published": item["published"], "title": item["title"],
            }
            matches += 1

    save_json(os.path.join(data_dir, MONITOR), {"sources": sources, "updates": updates})
    return {"source_pages": len(urls), "failed": sum("error" in record for record in sources.values()), "ticker_matches": matches}
