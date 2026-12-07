"""Static site builder: index, daily archive, pricing, autonomy log, RSS and JSON."""
import html
import json
import os
import shutil
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime

from urllib.parse import quote

from . import subscription_page, subscriptions
from .hero import render as page_hero
from . import panels
from .pricing import PRICING_PAGES
from .sources import AGENTS
from .util import BURST_NEW_PER_SOURCE, day_hold, load_json

FILTER_WINDOW_DAYS = 30

SITE_URL = os.environ.get("SITE_URL", "https://agent-ticker.one").rstrip("/")
MAIN_PAGES = ["index.html", "stack-check.html", "subscriptions.html", "pricing.html", "archive.html", "autonomy.html", "sponsor.html"]
REPO_URL = "https://github.com/helgobert8-sketch/agent-ticker"
CAT_LABEL = {"feature": "Feature", "model": "Model", "pricing": "Pricing", "deprecation": "Removed", "fix": "Fix"}
ADMIN_LABEL = "Enterprise admin"
ADMIN_SECTIONS = {"Enterprise & Settings", "Security", "Slack & Microsoft Teams"}
E_ = html.escape
SUBSCRIPTION_PRICES = ("grok",)  # Price watch source lists API prices only; subscription prices come from the Subscription map


def nice_date(d, precision="day"):
    dt = date.fromisoformat(d)
    return dt.strftime("%B %Y") if precision == "month" else dt.strftime("%a, %b %-d, %Y")


def page_url(path):
    return f"{SITE_URL}/" if path == "index.html" else f"{SITE_URL}/{path}"


def subscription_prices_html(agent, baseline, monitor):
    baseline = baseline or {}
    cell = baseline.get("rows", {}).get("price_plans", {}).get(subscriptions.TICKER_VENDOR.get(agent, agent))
    tiers = baseline.get("meta", {}).get("tiers", {}).get(subscriptions.TICKER_VENDOR.get(agent, agent))
    if agent not in SUBSCRIPTION_PRICES or not cell or not tiers:
        return ""
    groups = tiers if isinstance(tiers, dict) else {"current": tiers}
    status, values = cell.get("tier_status", {}), cell.get("tier_values", {})
    rows = []
    for tier in groups.get("current", []):
        if status.get(tier) == "verified" and tier in values:
            name, _, price = values[tier].partition(": ")
            rows.append(f"<tr><td>{E_(tier)}</td><td><b>{E_((price or name).rstrip('.'))}</b></td><td>Official US web list price, before tax</td></tr>")
    legacy = [t for t in groups.get("legacy", []) if status.get(t) != "verified"]
    notes = list(dict.fromkeys(values[t] for t in legacy if t in values))
    if legacy:
        rows.append(f"<tr><td>{E_(', '.join(legacy))} (existing plans)</td><td><b>No published price</b></td>"
                    f"<td>{E_(' '.join(notes) or 'The official source states no current price for these plans.')}</td></tr>")
    if not rows:
        return ""
    source = (monitor or {}).get("sources", {}).get(cell["source_url"], {})
    reviewed = cell.get("reviewed_source_hash")
    changed = source.get("changed", "") >= cell["checked"] and not (reviewed and source.get("hash") == reviewed)
    flag = (f'<p class="muted">The official source changed on {E_(source["changed"])}; recheck these prices there.</p>' if changed else "")
    eu = f" {E_(cell['eu_note'])}" if cell.get("eu_note") else ""
    return (f'<h4>Subscriptions</h4><p class="muted">From the <a href="subscriptions.html">Subscription map</a>, checked {E_(cell["checked"])} · '
            f'<a href="{E_(cell["source_url"])}">official subscription pricing</a>.{eu}</p>{flag}<table>{"".join(rows)}</table>'
            f'<h4>Developer API</h4>')


def page(title, body, active, description="What changed today at Devin, Claude Code, Codex, Cursor, Gemini and Grok.", legal=False, path="index.html"):
    tabs = [("home", "index.html", "Today"), ("stack", "stack-check.html", "Stack check"), ("subscriptions", "subscriptions.html", "Subscription map"), ("pricing", "pricing.html", "Price watch"), ("archive", "archive.html", "Archive"), ("autonomy", "autonomy.html", "How it runs"), ("sponsor", "sponsor.html", "Sponsor")]
    nav = "".join(
        f'<a href="{href}"{" class=on aria-current=page" if key == active else ""}>{label}</a>'
        for key, href, label in tabs
    )
    tab_paths = ",".join(href for _, href, _ in tabs)
    footer_intro = ("Subscription facts use a checked baseline and are not rewritten by daily scans."
                    if active in ("subscriptions", "stack") else
                    "Agent-Ticker is collected and published every day without a human in the loop; items are written by an AI editor or its rule-based fallback.")
    legal_link = ' · <a href="legal.html">Legal &amp; privacy</a>' if legal else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E_(title)}</title><meta name="description" content="{E_(description)}">
<meta property="og:title" content="{E_(title)}"><meta property="og:description" content="{E_(description)}">
<meta property="og:type" content="website"><meta property="og:url" content="{page_url(path)}"><link rel="canonical" href="{page_url(path)}"><meta property="og:image" content="{SITE_URL}/og.png">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/og.png">
<link rel="alternate" type="application/rss+xml" title="Agent-Ticker" href="feed.xml">
<link rel="icon" href="favicon.ico" sizes="16x16 32x32 48x48 64x64">
<link rel="icon" href="favicon.svg" type="image/svg+xml" sizes="any">
<script src="themes.js"></script>
<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="control-room.css"><link rel="stylesheet" href="themes.css">
<link rel="stylesheet" href="page-transitions.css">
<script src="page-transitions.js" data-tabs="{E_(tab_paths)}" blocking="render"></script></head>
<body class="page-{E_(active)}"><a class="skip-link" href="#main">Skip to content</a><header><div class="wrap bar"><a class="logo" href="index.html"><span class="logo-mark" aria-hidden="true"><i></i><i></i><i></i></span>Agent<span class="logo-dash">—</span>Ticker</a><nav aria-label="Main navigation">{nav}</nav><div class="theme-picker" role="group" aria-label="Colour theme" hidden>
<button type="button" data-theme-choice="navy" aria-label="Dark blue theme" title="Dark blue" aria-pressed="true"></button>
<button type="button" data-theme-choice="light" aria-label="Light theme" title="Light" aria-pressed="false"></button>
<button type="button" data-theme-choice="amber" aria-label="Warm orange theme" title="Warm orange" aria-pressed="false"></button>
<button type="button" data-theme-choice="forest" aria-label="Deep green theme" title="Deep green" aria-pressed="false"></button>
</div></div>{SPONSOR_LINE}</header>
<main class="wrap" id="main">{body}</main>
<footer class="wrap"><p>{footer_intro}
Not affiliated with any vendor. <a href="feed.xml">RSS</a> · <a href="data.json">JSON</a> · <a href="{REPO_URL}">Source</a> ·
<a href="sponsor.html">Sponsor</a>{legal_link}</p></footer>
<script src="app.js"></script></body></html>"""


def entry_link(e):
    """Devin and xAI publish one long page; a text fragment jumps to the item on it."""
    if e["agent"] in ("devin", "grok") and not e.get("pricing") and "#" not in e["url"]:
        return f'{e["url"]}#:~:text={quote(e["title"][:80], safe="").replace("-", "%2D")}'
    return e["url"]


def is_admin(e):
    return e["agent"] == "devin" and e.get("section") in ADMIN_SECTIONS


PRICING_KIND_LABEL = {"price": "Price change", "text": "Text change"}


def pricing_kind(e):
    return (e.get("pricing") or {}).get("kind")


def entry_html(e):
    a = AGENTS[e["agent"]]
    cat = e.get("category", "feature")
    kind = pricing_kind(e) if cat == "pricing" else None
    cat_label = PRICING_KIND_LABEL.get(kind) or CAT_LABEL.get(cat, cat)
    when = nice_date(e["published"], e.get("date_precision", "day"))
    editor = {"ai": "AI editor", "rules": "rule-based", "pricing-watch": "price watch"}.get(e.get("editor"), e.get("editor") or "unmarked")
    admin = is_admin(e)
    return f"""<article class="item" id="item-{E_(e['id'])}" data-agent="{e['agent']}" data-cat="{cat}"{" data-admin" if admin else ""}>
<div class="meta"><span class="agent a-{e['agent']}">{E_(a['name'])}</span><span class="cat c-{cat}{' c-pricing-' + kind if kind else ''}">{E_(cat_label)}</span>{'<span class="cat c-admin">' + ADMIN_LABEL + '</span>' if admin else ""}<span class="cat editor">{E_(editor)}</span><time>{when}</time></div>
<h3><a href="{E_(entry_link(e))}" rel="noopener">{E_(e.get('headline') or e['title'])}</a></h3>
<p>{E_(e.get('takeaway') or '')}</p></article>"""


def day_items_html(items):
    return "".join(entry_html(e) for e in items)


def filters():
    agents = "".join(f'<button data-agent="{k}" class="chip a-{k}">{E_(v["name"])}</button>' for k, v in AGENTS.items())
    cats = "".join(f'<button data-cat="{k}" class="chip">{v}</button>' for k, v in {**CAT_LABEL, "admin": ADMIN_LABEL}.items())
    sep = '<span class="sep" aria-hidden="true"></span>'
    return f'<div class="filters"><button class="chip on" data-all>All</button>{sep}{agents}{sep}{cats}</div>'


def hold_sources_text(hold):
    return ", ".join(f"{AGENTS[a]['name'] if a in AGENTS else a} {n} new" for a, n in sorted((hold or {}).get("sources", {}).items()))


def recorded_hold(runs, campaigns, day):
    """The run log is capped, so an older day's hold also comes from the newsletter state it was recorded in."""
    return day_hold(runs, day, include_released=True) or ((campaigns or {}).get(day) or {}).get("hold")


def hold_note_html(hold, campaign=None):
    """Today and day pages say plainly that the day is marked for review, why, and whether the newsletter went out."""
    if not hold:
        return ""
    reason = (f'one collection brought {E_(hold_sources_text(hold))}, more than the {hold.get("limit", BURST_NEW_PER_SOURCE)} new entries per source '
              f'that trigger a review. The entries stay listed as collected until the day is checked.')
    if hold.get("released"):
        sent = (campaign or {}).get("status") == "sent"
        return (f'<p class="review-hold-note"><b>Released after review</b> · One collection brought {E_(hold_sources_text(hold))}, more than the '
                f'{hold.get("limit", BURST_NEW_PER_SOURCE)} new entries per source that trigger a review. The entries were checked and are genuine, '
                f'so the hold was released and the newsletter for this day {"went out" if sent else "was handed to Brevo for sending"}.</p>')
    if (campaign or {}).get("status") not in (None, "draft", "error", "held"):
        return f'<p class="review-hold-note"><b>Marked for review</b> · The newsletter for this day had already gone out; {reason}</p>'
    return f'<p class="review-hold-note"><b>Held for review</b> · The newsletter for this day was not sent: {reason}</p>'


def brief_html(day, brief, link=False, extra="", hold=None, campaign=None):
    bullets = "".join(f"<li>{E_(b)}</li>" for b in brief.get("bullets", []))
    shown, count = len(brief.get("bullets", [])), brief.get("count") or 0
    if count > shown and shown:
        bullets += f'<li class="more"><a href="day-{day}.html#brief-changes">Top {shown} of {count}: see all {count} changes</a></li>'
    title = f'<a href="day-{day}.html">{E_(brief["headline"])}</a>' if link else E_(brief["headline"])
    by = "AI editor" if brief.get("editor") == "ai" else "rule-based editor"
    note = f'<p class="muted source-note">{E_(brief["source_note"])}</p>' if brief.get("source_note") else ""
    return f"""<section class="brief"><div class="kicker">Daily brief · {nice_date(day)} · by the {by}</div>
{hold_note_html(hold, campaign)}<h2>{title}</h2>{f'<ul>{bullets}</ul>' if bullets else ''}{note}{extra}</section>"""


def is_quiet_brief(brief):
    return not brief.get("count") and not brief.get("bullets") and not brief.get("source_note")


def latest_earlier_change_html(day, entries):
    """On a quiet day, point to the most recent real change, dated, so Today is not empty."""
    e = next((e for e in sorted(entries, key=lambda e: e["published"], reverse=True) if e["published"] < day), None)
    if not e:
        return ""
    when = nice_date(e["published"], e.get("date_precision", "day"))
    return (f'<div class="latest-earlier"><div class="kicker">Latest earlier change · {when} · not today\'s news</div>'
            f'<p><span class="agent a-{e["agent"]}">{E_(AGENTS[e["agent"]]["name"])}</span> '
            f'<a href="{E_(entry_link(e))}" rel="noopener">{E_(e.get("headline") or e["title"])}</a></p></div>')


def newsletter_signup_html(signup_url=None):
    url = (signup_url or os.environ.get("BREVO_SIGNUP_URL", "")).strip()
    if not url.startswith(("https://", "http://")):
        return ""
    return f"""<div class="newsletter-signup"><h3>Get the daily brief by email</h3>
<p>The same daily brief lands in your inbox once a day.</p>
<p class="cta"><a class="btn" href="{E_(url)}" rel="noopener">Sign up for the newsletter</a></p></div>"""


def follow_html(signup_url=None):
    feed = f"{SITE_URL}/feed.xml"
    share = quote(f"What changed in your AI coding agents today: {SITE_URL}/", safe="")
    return f"""<section class="follow" id="follow"><h2>Follow Agent-Ticker</h2>
{newsletter_signup_html(signup_url)}
<p>Paste the feed address into any RSS reader (Feedly, Inoreader, NetNewsWire, Slack's /feed) and the daily brief and every new change arrive by themselves.</p>
<div class="copy"><input id="feed-url" readonly value="{feed}"><button class="btn" data-copy="{feed}">Copy feed URL</button></div>
<p class="cta"><a class="btn ghost" href="{REPO_URL}">Star or watch on GitHub</a><a class="btn ghost" href="https://x.com/intent/post?text={share}" rel="noopener">Share on X</a>
<button class="btn ghost" data-copy="{SITE_URL}/">Copy link</button></p></section>"""


def tape(entries):
    latest = entries[:12]
    items = "".join(f'<span><b class="a-{e["agent"]}">{E_(AGENTS[e["agent"]]["name"])}</b> {E_(e.get("headline") or e["title"])}</span>' for e in latest)
    return f'<div class="tape" aria-hidden="true"><div class="tape-in">{items}{items}</div></div>'


def stale_attr(last, days=7):
    """Agents quiet for a week get a note shown above their filtered timeline."""
    if not last or (date.today() - date.fromisoformat(last["published"])).days < days:
        return ""
    return f' data-stale="No changes since {nice_date(last["published"], last.get("date_precision", "day"))}."'


def last_change_by_agent(entries):
    out = {}
    for e in entries:
        out.setdefault(e["agent"], e)
    return out


def telemetry_html(runs):
    """Show the last collection, never confuse a code rebuild with a source scan."""
    last = next((r for r in reversed(runs) if r.get("sources")), None)
    if not last:
        return '<section class="telemetry" aria-label="Collection status"><p>No collection run recorded yet. <a href="autonomy.html">How it runs</a></p></section>'
    sources = last["sources"]
    ok = sum(bool(s.get("ok")) for s in sources.values())
    warning = any(s.get("warning") for s in sources.values())
    condition = "Sources read" if ok == len(sources) and not warning else "Sources · check run log"
    return f'''<section class="telemetry" aria-label="Last recorded collection">
<div class="telemetry-label"><span class="eyebrow">Recorded telemetry</span><a href="autonomy.html#run-log">View run log ↗</a></div>
<dl><div><dt>Last collection · UTC</dt><dd class="telemetry-date">{E_((last.get('started') or last['date']).replace('T', ' ')[:16])}</dd></div>
<div><dt>{condition}</dt><dd>{ok}<span> / {len(sources)}</span></dd></div>
<div><dt>New in that run</dt><dd>{last.get('new', 0):02d}<span> changes</span></dd></div>
<div><dt>Run trigger</dt><dd class="telemetry-mode">{E_(TRIGGERS.get(last.get('trigger'), last.get('trigger') or 'unrecorded'))}</dd></div></dl></section>'''


def agent_card(k, agent, latest, in_timeline):
    if latest and in_timeline:
        href, jump = f"index.html?agent={k}#timeline", f' data-jump="{k}"'
    elif latest:
        href, jump = f"day-{latest['published']}.html", ""
    else:
        href, jump = "archive.html", ""
    when = ("Last change " + nice_date(latest["published"], latest.get("date_precision", "day"))) if latest else "No changes yet"
    return (f'<a class="card a-border-{k}" href="{href}"{jump}{stale_attr(latest)}><span class="agent a-{k}">{E_(agent["name"])}</span>'
            f'<small>{E_(agent["maker"])}</small><span class="last">{when}</span></a>')


def markdown_html(text):
    parts = []
    for block in text.strip().split("\n\n"):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if lines[0].startswith("## "):
            parts.append(f"<h2>{E_(lines[0][3:])}</h2>")
            if len(lines) > 1:
                parts.append(f"<p>{E_(' '.join(lines[1:]))}</p>")
        elif lines[0].startswith("### "):
            parts.append(f"<h3>{E_(lines[0][4:])}</h3>")
            if len(lines) > 1:
                parts.append(f"<p>{E_(' '.join(lines[1:]))}</p>")
        elif all(line.startswith("- ") for line in lines):
            parts.append("<ul>" + "".join(f"<li>{E_(line[2:])}</li>" for line in lines) + "</ul>")
        else:
            parts.append(f"<p>{E_(' '.join(lines))}</p>")
    return "".join(parts)


SPONSOR_SLOT_ENABLED = False  # turn on only when the sponsor block is built and tested
SPONSOR_PLANS = [
    ("Sponsor line", "$49 per week per slot", "Up to three sponsors share the line under the navigation on every page; the slots take turns every few seconds, beside the day's headlines, for seven days."),
    ("Today card", "$29 per day", "One card marked Sponsored between the entries on Today: your name, a one-line pitch and a link, for one publication day."),
]
SPONSOR_LINE = ""
SPONSOR_CARD = """<aside class="sponsor-card" aria-label="Sponsored"><span class="cat">Sponsored</span>
<h3><a href="sponsor.html">Your ad here</a></h3><p>One card between the entries on Today, marked as sponsored, for one publication day.</p></aside>"""


def sponsor_line_html(items, slots=3):
    """Sticky line under the navigation: the latest headlines, then the sponsor slots; app.js rotates both."""
    news = "".join(
        f'<li><a href="index.html#item-{E_(e["id"])}"><b class="a-{e["agent"]}">{E_(AGENTS[e["agent"]]["name"])}</b>{E_(e.get("headline") or e["title"])}</a></li>'
        for e in items[:5]
    )
    ads = "".join(
        f'<span>Slot #{n}<i>: Your individual advertisement here</i></span>'
        for n in range(1, slots + 1)
    )
    return (f'<div class="sponsor-line" aria-label="Latest changes and sponsor slots"><div class="wrap">'
            f'<div class="sl-live"><span class="sl-tag">Live</span><ul class="sl-rot">{news}</ul></div>'
            f'<a class="sl-ad" href="sponsor.html"><b>Sponsor</b><span class="sl-rot">{ads}</span></a></div></div>')


def sponsor_html():
    price = os.environ.get("SPONSOR_PRICE_LABEL", "").strip()
    payment = os.environ.get("SPONSOR_PAYMENT_URL", "").strip()
    if SPONSOR_SLOT_ENABLED and price and payment.startswith(("https://", "http://")):
        cta = f'<p class="cta"><a class="btn" href="{E_(payment)}" rel="noopener">Sponsor a day · {E_(price)}</a></p>'
    else:
        cta = (f'<p class="cta"><a class="btn" href="{REPO_URL}/issues/new?title=Sponsor%20Agent-Ticker" rel="noopener">Ask about sponsoring</a></p>'
               '<p class="muted">Checkout is not open yet; booking starts once the site has steady readers.</p>')
    plans = "".join(f"<tr><td><b>{E_(name)}</b></td><td>{E_(cost)} <span class=\"muted\">(planned)</span></td><td>{E_(what)}</td></tr>" for name, cost, what in SPONSOR_PLANS)
    hero = page_hero('sponsor', kicker='How Agent-Ticker earns', title='Sponsor', accent='Agent-Ticker.',
                     description='The ticker stays free to read. It is meant to pay for',
                     continuation='itself through clearly labeled sponsor spots, nothing else.',
                     panel=panels.sponsor(SPONSOR_PLANS))
    return f"""{hero}
<h2>Where sponsors appear</h2>
<div class="table-scroll"><table><tr><th>Spot</th><th>Price</th><th>What you get</th></tr>{plans}</table></div>
<p class="muted">No sponsor has booked yet, so every spot is open. Prices are planned and may change before the first booking.</p>
<h2>Reach</h2>
<p>Agent-Ticker is new and has no meaningful reach to report yet. Reader and newsletter numbers will be published here once there are steady readers.</p>
<h2>Rules</h2>
<ul><li>Sponsors have no influence on the subscription map, the order of items, or the stack check.</li>
<li>One sponsor per slot at a time, and every sponsor block is marked as sponsored.</li></ul>
{cta}<p class="muted">Editorial collection and comparison remain source-based.</p>"""


def legal_html(markdown):
    return "<h1>Legal &amp; privacy</h1>" + markdown_html(markdown)


def build(data_dir="data", out_dir="public"):
    entries = load_json(os.path.join(data_dir, "entries.json"), [])
    briefs = load_json(os.path.join(data_dir, "briefs.json"), {})
    plans = load_json(os.path.join(data_dir, "plans.json"), {})
    runs = load_json(os.path.join(data_dir, "runs.json"), [])
    legal_path = os.path.join(data_dir, "legal.md")
    legal_enabled = os.path.exists(legal_path)
    os.makedirs(out_dir, exist_ok=True)
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
    for name in os.listdir(static):
        shutil.copy(os.path.join(static, name), os.path.join(out_dir, name))

    by_day = OrderedDict()
    for e in sorted(entries, key=lambda e: e["published"], reverse=True):
        by_day.setdefault(e["published"], []).append(e)
    days = sorted(set(briefs) | set(by_day), reverse=True)
    latest_brief_day = max(briefs) if briefs else None

    last = last_change_by_agent(entries)
    timeline_days = sorted(by_day.items(), reverse=True)[:3]
    timeline_dates = {d for d, _ in timeline_days}
    cards = "".join(
        agent_card(k, v, last.get(k), bool(last.get(k) and last[k]["published"] in timeline_dates))
        for k, v in AGENTS.items()
    )
    global SPONSOR_LINE
    SPONSOR_LINE = sponsor_line_html([e for _, items in timeline_days for e in items])
    timeline = []
    for i, (d, items) in enumerate(timeline_days):
        precision = "day" if any(e.get("date_precision", "day") == "day" for e in items) else "month"
        day_body = day_items_html(items) if i else day_items_html(items[:2]) + SPONSOR_CARD + day_items_html(items[2:])
        timeline.append(f'<section class="day"><h4>{nice_date(d, precision)}</h4>{day_body}</section>')
    if timeline_days:  # rarer categories reach back further; those days stay hidden until such a filter is on
        cutoff = (date.fromisoformat(timeline_days[0][0][:10]) - timedelta(days=FILTER_WINDOW_DAYS)).isoformat()
        for d, items in sorted(by_day.items(), reverse=True)[len(timeline_days):]:
            if d < cutoff:
                break
            items = [e for e in items if e.get("category", "feature") != "feature" or is_admin(e)]
            if not items:
                continue
            precision = "day" if any(e.get("date_precision", "day") == "day" for e in items) else "month"
            timeline.append(f'<section class="day hidden" data-older><h4>{nice_date(d, precision)}</h4>{day_items_html(items)}</section>')
    hero = f"""<section class="hero home-hero"><div class="hero-copy"><div class="kicker">Your AI stack. In focus.</div>
<h1>What your AI subscriptions include, and what changed <span>today.</span></h1>
<p>Compare what <b>Claude</b>, <b>ChatGPT</b>, <b>Gemini</b>, <b>Grok</b>, <b>Cursor</b> and <b>Devin</b> plans include, check your own stack in your browser, and get one daily brief of official changes.</p>
<p class="cta"><a class="btn" href="stack-check.html">Check my stack <span aria-hidden="true">↗</span></a><a class="btn btn-quiet" href="#daily-brief">Read the daily brief <span aria-hidden="true">↓</span></a><a class="btn btn-faint" href="#follow">Follow <span aria-hidden="true">↓</span></a></p>
<div class="hero-note">Official sources. Local stack check. No account.</div></div>
<a class="signal-console" href="autonomy.html" aria-label="See how Agent-Ticker collects, checks and publishes official changes">
<div class="console-top"><span>AT / SIGNAL ARRAY</span><span>01—06</span></div>
<div class="signal-dial" aria-hidden="true"><div class="dial-core"><b>06</b><span>tracked agents</span></div><i class="dial-node n1"></i><i class="dial-node n2"></i><i class="dial-node n3"></i><i class="dial-node n4"></i><i class="dial-node n5"></i><i class="dial-node n6"></i></div>
<div class="console-bottom"><span>Collect <i>→</i> Diff <i>→</i> Edit <i>→</i> Publish</span><strong>Inspect the system ↗</strong></div></a></section>"""
    newsletter_state = load_json(os.path.join(data_dir, "newsletter.json"), {})
    signup_url = os.environ.get("BREVO_SIGNUP_URL") or newsletter_state.get("signup_url")
    body = hero + telemetry_html(runs) + (tape(entries) if entries else "")
    if latest_brief_day:
        body += '<div class="section-heading" id="daily-brief"><span class="eyebrow">01 / Daily intelligence</span><span>One brief. Official changes.</span></div>' + brief_html(latest_brief_day, briefs[latest_brief_day], extra=latest_earlier_change_html(latest_brief_day, entries) if is_quiet_brief(briefs[latest_brief_day]) else "", hold=recorded_hold(runs, newsletter_state.get("campaigns"), latest_brief_day), campaign=(newsletter_state.get("campaigns") or {}).get(latest_brief_day))
    body += (f'<div class="section-heading"><span class="eyebrow">02 / Agent activity</span><a href="archive.html">Full archive ↗</a></div><section class="cards" aria-label="Filter by agent">{cards}</section>{filters()}<p id="stale-note" class="stale"></p><p id="filter-empty" class="stale" hidden>No changes match these filters.</p><div id="timeline">{"".join(timeline)}</div>'
             '<p class="muted archive-link"><a href="archive.html">See the full archive</a></p>')
    body += follow_html(signup_url)
    write(out_dir, "index.html", page("Agent-Ticker · what your AI subscriptions include, and what changed", body, "home", "Compare AI subscription plans, check your stack privately, and follow one daily brief of official changes.", legal=legal_enabled, path="index.html"))

    archive_items = []
    archive_dates = []
    day_lastmod = {}
    for d in days:
        b = briefs.get(d)
        n = len([e for e in by_day.get(d, [])])
        if b or n:
            day_body = brief_html(d, b, hold=recorded_hold(runs, newsletter_state.get("campaigns"), d), campaign=(newsletter_state.get("campaigns") or {}).get(d)) if b else f"<h1>{nice_date(d)}</h1>"
            published = by_day.get(d, [])
            if b:
                # Match the brief's input: first seen that day, excluding old backfill.
                cutoff = (date.fromisoformat(d) - timedelta(days=3)).isoformat()
                included = [
                    e for e in entries
                    if e.get("first_seen") == d and (
                        e.get("pricing")
                        or (e["published"][:7] >= cutoff[:7] if e.get("date_precision") == "month" else e["published"] >= cutoff)
                    )
                ]
                heading = f"All {len(included)} changes in this brief" if included else "No new changes in this brief"
                day_body += (f'<section id="brief-changes" aria-labelledby="brief-changes-title"><h2 id="brief-changes-title">{heading}</h2>'
                             f'<p class="muted">Found by Agent-Ticker on {nice_date(d)}. Each entry shows its source publication date, which may be earlier.</p>'
                             + "".join(entry_html(e) for e in included) + '</section>')
                included_ids = {e["id"] for e in included}
                published = [e for e in published if e["id"] not in included_ids]
                if published:
                    day_body += f"<h2>Other changes published on {nice_date(d)}</h2>"
            day_body += "".join(entry_html(e) for e in published)
            label = b["headline"] if b else f"{n} change{'s' if n != 1 else ''} published"
            write(out_dir, f"day-{d}.html", page(f"Agent-Ticker · {nice_date(d)}", day_body, "archive", label, legal=legal_enabled, path=f"day-{d}.html"))
            archive_items.append(f'<li><a href="day-{d}.html"><time>{d}</time> {E_(label)}</a></li>')
            archive_dates.append(d)
            day_lastmod[d] = max([d] + [e["first_seen"] for e in by_day.get(d, []) if e.get("first_seen")])
    archive_hero = page_hero("archive", kicker="Official changes / day by day", title="Archive.", accent="Changes over time.",
                             description="Every day with an official change. Days without a release are skipped;",
                             continuation="history starts with the 30 days loaded at launch.",
                             panel=panels.archive(archive_dates[:400]))
    write(out_dir, "archive.html", page("Agent-Ticker · Archive", archive_hero + f'<ul class="archive">{"".join(archive_items[:400])}</ul>', "archive", legal=legal_enabled, path="archive.html"))

    baseline, monitor = subscriptions.load(data_dir)
    rows = []
    for k, v in AGENTS.items():
        p = plans.get(k)
        last_price = next((e for e in entries if e["agent"] == k and e.get("category") == "pricing" and pricing_kind(e) != "text"), None)
        last_text = next((e for e in entries if e["agent"] == k and e.get("category") == "pricing" and pricing_kind(e) == "text"), None)
        plan_rows = "".join(f"<tr><td>{E_(x['plan'])}</td><td><b>{E_(x['price'])}</b></td><td>{E_(x['note'])}</td></tr>" for x in (p or {}).get("plans", []))
        rows.append(
            f"""<details class="pricebox a-border-{k}" id="price-{k}"><summary><h3><span class="agent a-{k}">{E_(v['name'])}</span></h3></summary><div class="pricebox-body">
<p class="muted">Checked {E_((p or {}).get('checked', 'daily'))} · <a href="{E_(PRICING_PAGES[k])}">official {'API ' if k in SUBSCRIPTION_PRICES else ''}pricing page</a>
{(' · last price change: ' + nice_date(last_price['published'])) if last_price else ''}{(' · last text change: ' + nice_date(last_text['published'])) if last_text else ''}</p>
{subscription_prices_html(k, baseline, monitor)}{'<p class="muted">The pricing page changed; this summary is being refreshed.</p>' if (p or {}).get('stale') else ''}
{f'<table>{plan_rows}</table>' if plan_rows else '<p class="muted">The plan table is filled in by the AI editor; until then, open the official pricing page.</p>'}</div></details>"""
        )
    pricing_hero = page_hero("pricing", kicker="Official pricing / daily comparison", title="Price watch.", accent="Spot the changes.",
                             description="Every day the ticker re-reads each official pricing page,",
                             continuation="compares it with yesterday and reports a price change only when a price or plan figure changed; other edits show as text changes.",
                             panel=panels.pricing(plans, {k: AGENTS.get(k, {}).get('name', k) for k in plans}))
    write(out_dir, "pricing.html", page("Agent-Ticker · Price watch", pricing_hero + "".join(rows), "pricing", legal=legal_enabled, path="pricing.html"))

    write(out_dir, "subscriptions.html", page("Agent-Ticker · Subscription map", subscription_page.render(baseline, monitor), "subscriptions",
                                            "Compare six AI products with dated official sources and tier-level evidence.", legal=legal_enabled, path="subscriptions.html"))
    write(out_dir, "stack-check.html", page("Agent-Ticker · Stack check", subscription_page.render(baseline, monitor, stack_check=True), "stack",
                                           "Find missing capabilities, specific alternatives and useful entitlements without sending or saving your selections.", legal=legal_enabled, path="stack-check.html"))
    write(out_dir, "autonomy.html", page("Agent-Ticker · How it runs itself", autonomy_html(runs, entries, newsletter_state), "autonomy", legal=legal_enabled, path="autonomy.html"))
    write(out_dir, "sponsor.html", page("Agent-Ticker · Sponsor", sponsor_html(), "sponsor", "Sponsor Agent-Ticker: an open ad slot on every page and a daily brief sponsor line, with planned prices.", legal=legal_enabled, path="sponsor.html"))
    legal_out = os.path.join(out_dir, "legal.html")
    if legal_enabled:
        with open(legal_path, encoding="utf-8") as f:
            write(out_dir, "legal.html", page("Agent-Ticker · Legal & privacy", legal_html(f.read()), "", "Legal and privacy information for Agent-Ticker.", legal=True, path="legal.html"))
    elif os.path.exists(legal_out):
        os.remove(legal_out)
    today = datetime.now(timezone.utc).date().isoformat()
    sitemap_pages = [(p, today) for p in MAIN_PAGES] + [(f"day-{d}.html", day_lastmod[d]) for d in archive_dates]
    if legal_enabled:
        sitemap_pages.append(("legal.html", today))
    write(out_dir, "sitemap.xml", sitemap(sitemap_pages))
    write(out_dir, "robots.txt", f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n")
    write(out_dir, "feed.xml", rss(entries, briefs))
    write(out_dir, "data.json", json.dumps({"generated": datetime.now(timezone.utc).isoformat(), "entries": entries[:300], "briefs": briefs, "plans": plans}, ensure_ascii=False))
    write(out_dir, ".nojekyll", "")
    return out_dir


TRIGGERS = {"schedule": "scheduled", "workflow_dispatch": "manual start", "push": "code push"}


def run_time(r):
    return (r.get("started") or r["date"]).replace("T", " ")[:16] + (" UTC" if r.get("started") else "")


def newsletter_cell(campaign):
    if not campaign:
        return "no record"
    status = campaign.get("status") or "unknown"
    if status == "held":
        return "held for review"
    recipients = campaign.get("recipients")
    if status == "sent":
        if recipients is None:
            return "sent"
        return f"sent · {recipients} recipient{'s' if recipients != 1 else ''}"
    return status


def pricing_counts(r):
    """(price changes, text changes) of one run; runs before the split only recorded a total."""
    changed = [s for s in (r.get("pricing") or {}).values() if s.get("changed")]
    if changed and all(s.get("kind") for s in changed):
        return sum(1 for s in changed if s["kind"] == "price"), sum(1 for s in changed if s["kind"] == "text")
    return r.get("pricing_changes", 0), r.get("pricing_text_changes", "–")


def autonomy_html(runs, entries, newsletter=None):
    total_runs = len(runs)
    scheduled = sum(1 for r in runs if r.get("trigger") == "schedule")
    ai_items = sum(1 for e in entries if e.get("editor") == "ai")
    last = runs[-1] if runs else None
    campaigns = (newsletter or {}).get("campaigns") or {}
    rows = []
    latest_newsletter_row = {}
    for i, r in enumerate(runs):
        latest_newsletter_row[r.get("date")] = i
    display_runs = list(enumerate(runs))[-60:]
    for i, r in reversed(display_runs):
        ok = sum(1 for s in r["sources"].values() if s.get("ok"))
        warns = [f"{a}: {s['warning']}" for a, s in r["sources"].items() if s.get("warning")]
        warn = f' <span class="warn" title="{E_("; ".join(warns))}">· {len(warns)} warning{"s" if len(warns) != 1 else ""}</span>' if warns else ""
        ai_errors = r.get("ai_error_count", len(r.get("ai_errors") or []))
        map_failed = (r.get("subscription_map") or {}).get("failed")
        newsletter_status = newsletter_cell(campaigns.get(r.get("date"))) if latest_newsletter_row.get(r.get("date")) == i else "–"
        ai_calls = r.get("ai_calls", 0)
        ai_usage = str(ai_calls) if r.get("ai_attempts", ai_calls) == ai_calls else f"{ai_calls}/{r.get('ai_attempts')}"
        price_count, text_count = pricing_counts(r)
        held = (f' <span class="warn review-hold">· {"held for review, released" if r["hold"].get("released") else "held for review"}: '
                f'{E_(hold_sources_text(r["hold"]))}</span>') if r.get("hold") else ""
        rows.append(
            f"<tr><td>{run_time(r)}</td><td>{TRIGGERS.get(r.get('trigger'), r.get('trigger') or '–')}</td><td>{ok}/{len(r['sources'])}{warn}</td><td>{r.get('new', 0)}{held}</td>"
            f"<td>{price_count}</td><td>{text_count}</td><td>{ai_usage}</td><td>{ai_errors}</td><td>{map_failed if map_failed is not None else '–'}</td>"
            f"<td>{E_(newsletter_status)}</td><td>{r.get('seconds', '')}s</td></tr>"
        )
    steps = [
        ("Every day", "A morning Devin automation owned by the Chief of Staff manually starts the workflow after the 08:00 UTC quota reset with its once-per-day gate enabled. GitHub's off-peak schedule fence stays as the fallback, and after the reset the first code push can also start a missing collection. Whichever trigger comes first collects; later pushes, gated starts or slots rebuild without collecting. No server, no human."),
        ("Collect", "It reads the official changelogs: Devin release notes, Claude Code and Codex GitHub releases, the ChatGPT/Codex changelog, Cursor's changelog and product release feeds, Google Antigravity releases, and xAI's API, Grok Build and Grok Bot notes."),
        ("Watch prices", "It re-reads each official pricing page and diffs the price and plan lines against yesterday's snapshot. A change counts as a price change only when a price or plan figure is new to the page or gone from it; any other edit is logged and shown as a text change."),
        ("Watch the map", "Each run re-reads the map's sources and flags cells whose source changed. Related ticker items can also mark a cell as worth checking. It never rewrites a cell; a flagged cell waits for a check."),
        ("Edit", "An AI editor (Google Gemini, on its free tier) tags every new item as feature, model, pricing, removal or fix, writes a one-line takeaway and the daily brief. If the AI is unavailable, rule-based editing takes over so the site never stalls."),
        ("Publish", "It rebuilds this site, the RSS feed and the JSON API, commits the data and deploys to GitHub Pages."),
        ("Send", f"The daily brief goes to the newsletter list once per day. If one source brings more than {BURST_NEW_PER_SOURCE} new entries in a single collection, the newsletter is held for that day and the day is marked for review."),
        ("Report", "Every collection run is logged below with what started it, source failures, a warning when a source suddenly returns far fewer items, and a review mark when one source brings an unusual burst of new entries."),
    ]
    step_html = "".join(f"<li><b>{E_(a)}</b><p>{E_(b)}</p></li>" for a, b in steps)
    loop = [
        ("Suggest", "Every morning a Chief of Staff Bot (a Devin agent working for the owner) sends the owner three concrete ideas to improve the site, drawn from the latest runs and the pages as they stand."),
        ("Pick", "The owner picks one of the three."),
        ("Build", "The Bot has the chosen idea implemented as a pull request; the tests and an automated code review run before it is merged."),
        ("Ship", "The merge rebuilds and deploys the site through the same pipeline as the daily collection."),
    ]
    loop_html = "".join(f"<li><b>{E_(a)}</b><p>{E_(b)}</p></li>" for a, b in loop)
    held_days = sorted({r["date"] for r in runs if r.get("hold")} | {d for d, c in campaigns.items() if (c or {}).get("hold")}, reverse=True)
    held_html = ("Days held for review so far: " + ", ".join(
        f'<a href="day-{E_(d)}.html">{E_(d)}</a> ({E_(hold_sources_text(recorded_hold(runs, campaigns, d)))})' for d in held_days) + "."
                 if held_days else "No day has been held for review since this check started.")
    hero = page_hero("autonomy", kicker="Behind the signal", title="How Agent-Ticker", accent="runs itself.",
                     description="From official source to daily brief.", continuation="A visible trail, not a black box.",
                     panel=panels.autonomy(total_runs, [title for title, _ in steps], scheduled))
    return f"""{hero}
{telemetry_html(runs)}
<div class="stats"><div><b>{total_runs}</b><span>runs, {scheduled} scheduled</span></div><div><b>{len(entries)}</b><span>changes tracked</span></div>
<div><b>{ai_items}</b><span>items written by AI</span></div><div><b>{run_time(last) if last else "–"}</b><span>last run{(" (" + TRIGGERS.get(last.get("trigger"), "") + ")") if last and last.get("trigger") in TRIGGERS else ""}</span></div></div>
<div class="section-heading"><span class="eyebrow">The daily pipeline</span><span>Automated, with a rule-based fallback</span></div>
<ol class="steps">{step_html}</ol><p class="system-note">Only official, publicly offered sources are read. Before every page fetch the ticker checks the site's robots.txt and skips anything it disallows; GitHub releases come from GitHub's REST API. The human only steers: which agents to track, what the site looks like, which corrections to flagged map cells are approved, and which daily improvement suggestion gets built.</p>
<div class="section-heading" id="improvement-loop"><span class="eyebrow">The daily improvement loop</span><span>Latest improvement shipped on 7 December 2026</span></div>
<ol class="steps">{loop_html}</ol><p class="system-note">The site does not measure visitors: no analytics, no tracking, no traffic or search figures. The suggestions therefore rest only on the run log above and the published pages themselves.</p>
<p class="system-note"><b>First improvement shipped from the loop, on 1 December 2026:</b> on a quiet day, Today also shows the most recent earlier change with its date, labelled as an earlier change and not as today's news. The brief still says it was a quiet day.</p>
<p class="system-note" id="burst-hold"><b>Improvement shipped from the loop on 2 December 2026:</b> when one source brings more than {BURST_NEW_PER_SOURCE} new entries in a single collection, the newsletter is held for that day and the day is marked for review in the run log below and on Today. On 1 December reworded older Grok entries arrived as new and went out in the newsletter; apart from the launch backfill and the 29 November source expansion, no daily collection has brought more than 14 from one source. {held_html}</p>
<p class="system-note" id="fewer-ai-requests"><b>Improvement shipped from the loop on 3 December 2026:</b> the daily run needs fewer AI requests. Changelog items go to the AI editor 16 at a time instead of 8, all pricing pages that need their plans read go in one request, and older rule-written items are re-edited only on a run without AI errors, with no retries. A run may now use at most 12 requests, retries included, instead of 18; the Gemini free tier allows 20 a day. From 30 November to 2 December every run used all 18 attempts and recorded AI errors, on 2 December including the daily limit. With the inputs recorded on 2 December (9 new items, one pricing change, six pricing pages to read) a run now plans 6 requests instead of 14. Each item still gets its own text and output room, so the summaries are written the same way.</p>
<p class="system-note" id="price-or-text"><b>Improvement shipped from the loop on 4 December 2026:</b> Price watch reports a pricing page change as a price change only when a price or plan figure changed: an amount of money, a percentage, a multiplier, or a number of credits, tokens, requests, sessions, seats or storage that is new to the page or gone from it. A change that only touches other text is shown as a text change, in the run log below, on Today and Price watch, and in the newsletter, where it comes after the real news. Checked against the stored snapshots, the Gemini changes of 30 November (a renumbered footnote) and 2 December (eligibility and storage wording) and the Devin change of 3 December (reworded plan cards, the same $80 Teams price and 100-member limit) are text changes; the Codex change of 4 December, where credit amounts changed, is a price change.</p>
<p class="system-note" id="morning-trigger"><b>Improvement shipped from the loop on 7 December 2026:</b> the daily collection now has a second, independent morning trigger after the 08:00 UTC quota reset. The existing Chief of Staff automation manually starts this workflow with <code>skip_if_ran_today=true</code>; GitHub's cron fence remains only the fallback. The first post-reset trigger collects and sends once. A later gated manual start or delayed cron start sees that collection in <code>data/runs.json</code>, rebuilds without collecting, and the newsletter sender keeps one campaign per UTC day.</p>
<div class="section-heading" id="run-log"><h2>Run log</h2><span>Recorded history · scroll for all columns →</span></div><div class="table-scroll" tabindex="0" role="region" aria-label="Run log, scroll horizontally for all columns"><table class="log"><tr><th>Started</th><th>Trigger</th><th>Sources OK</th><th>New items</th><th>Price changes</th><th>Text changes</th><th>AI calls/attempts</th><th>AI errors</th><th>Map sources failed</th><th>Newsletter for this UTC day</th><th>Runtime</th></tr>{''.join(rows)}</table></div>"""


def rss(entries, briefs):
    """Daily briefs plus the latest individual changes, newest first."""
    items = []
    for d in sorted(briefs, reverse=True)[:30]:
        b = briefs[d]
        desc = "<ul>" + "".join(f"<li>{E_(x)}</li>" for x in b.get("bullets", [])) + "</ul>"
        if b.get("source_note"):
            desc += f"<p>{E_(b['source_note'])}</p>"
        items.append((d + "T06:30:00", f"Brief · {nice_date(d)}: {b['headline']}", f"{SITE_URL}/day-{d}.html", desc, f"brief-{d}"))
    recent = sorted(entries, key=lambda e: (e.get("first_seen") or e["published"], e["published"]), reverse=True)[:50]
    for e in recent:
        title = f"{AGENTS[e['agent']]['name']}: {e.get('headline') or e['title']}"
        items.append((e["published"] + "T06:00:00", title, entry_link(e), e.get("takeaway") or "", e["id"]))
    out = []
    for when, title, link, desc, guid in sorted(items, reverse=True):
        pub = format_datetime(datetime.fromisoformat(when + "+00:00"))
        out.append(
            f"<item><title>{E_(title)}</title><link>{E_(link)}</link><guid isPermaLink=\"false\">{E_(guid)}</guid>"
            f"<pubDate>{pub}</pubDate><description>{E_(desc)}</description></item>"
        )
    items = out
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Agent-Ticker</title><link>{SITE_URL}/</link>
<description>Daily changes at Devin, Claude Code, Codex, Cursor, Gemini and Grok, from official sources.</description><language>en</language>
{''.join(items)}</channel></rss>
"""


def sitemap(pages):
    urls = "".join(f"<url><loc>{E_(page_url(p))}</loc><lastmod>{d}</lastmod></url>\n" for p, d in pages)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'


def write(out_dir, name, content):
    with open(os.path.join(out_dir, name), "w") as f:
        f.write(content)
