"""Render the baseline as HTML, with evidence reused by the browser-only stack check."""
import json
from html import escape as esc

from .hero import render as page_hero
from . import panels
from .subscriptions import display_line

VENDORS = {
    "claude": ("Claude", "claude-code"),
    "chatgpt": ("ChatGPT", "codex"),
    "grok": ("Grok / X", "grok"),
    "cursor": ("Cursor", "cursor"),
    "devin": ("Devin", "devin"),
    "gemini": ("Google / Gemini", "gemini"),
}
LABELS = {
    "price_plans": "Price & plans",
    "billing_model": "Billing model",
    "usage_limits": "Usage limits",
    "top_model_access": "Model allowance",
    "coding_agent": "Local coding agent",
    "always_on_agent": "Scheduled cloud work",
    "cloud_coding_agent": "Cloud coding agent",
    "event_triggered_agent": "Event-triggered automation",
    "persistent_agent": "Ongoing personal agent",
    "bot_teams": "Reusable Bot teams",
}
ROW_KINDS = {
    "price_plans": "terms",
    "billing_model": "terms",
    "usage_limits": "terms",
    "top_model_access": "terms",
    "coding_agent": "capability",
    "always_on_agent": "capability",
    "cloud_coding_agent": "capability",
    "event_triggered_agent": "capability",
    "persistent_agent": "capability",
    "bot_teams": "capability",
}
GROK_CURRENT = ("The X Subscription Plus", "The X Subscription Premium", "The X Subscription Super", "The X Subscription Ultra")
GROK_ROUTINES = (*GROK_CURRENT[1:], "SuperGrok", "SuperGrok Plus", "SuperGrok Heavy", "X Premium+")
GROK_TIER_EVIDENCE = {
    "price_plans": dict.fromkeys(GROK_CURRENT, "conditional"),
    "billing_model": {**dict.fromkeys(GROK_CURRENT, "verified"), "SuperGrok": "conditional"},
    "usage_limits": dict.fromkeys((*GROK_CURRENT, "SuperGrok"), "conditional"),
    "top_model_access": dict.fromkeys(GROK_CURRENT[1:], "conditional"),
    "coding_agent": dict.fromkeys(GROK_CURRENT, "conditional"),
    "always_on_agent": {**dict.fromkeys(GROK_ROUTINES, "conditional"),
                        GROK_CURRENT[0]: "not checked", "SuperGrok Lite": "not checked"},
}


def plan_label(vendor, tier):
    return tier if vendor in ("grok", "gemini") else f"{VENDORS[vendor][0]} {tier}"


def tier_names(tiers):
    return [name for group in tiers.values() for name in group] if isinstance(tiers, dict) else list(tiers)


def tier_evidence(row, vendor, status, tiers, cell=None):
    names = tier_names(tiers)
    explicit = (cell or {}).get("tier_status", {})
    if explicit:
        return {plan_label(vendor, tier): explicit.get(tier, "not checked") for tier in names}
    if vendor == "grok" and status in ("verified", "conditional"):
        evidence = GROK_TIER_EVIDENCE.get(row, {})
        return {tier: evidence.get(tier, "not checked") for tier in names}
    return {plan_label(vendor, tier): status for tier in names}


def tier_values(vendor, cell, tiers):
    explicit = cell.get("tier_values", {})
    return {plan_label(vendor, tier): explicit[tier] for tier in tier_names(tiers) if tier in explicit}


def cell_html(vendor, cell, source, update, evidence, values):
    name, color = VENDORS[vendor]
    reviewed_hash = cell.get("reviewed_source_hash")
    changed = source.get("changed", "") >= cell["checked"] and not (reviewed_hash and source.get("hash") == reviewed_hash)
    reviewed_update = cell.get("reviewed_update_id")
    update = update if update.get("date", "") >= cell["checked"] and not (reviewed_update and update.get("id") == reviewed_update) else None
    verified = cell["status"] == "verified" and not changed and not update
    review_dates = [date for date in ((update or {}).get("date", ""), source["changed"] if changed else "") if date]
    review_date = max(review_dates) if review_dates else ""
    flags = []
    if update:
        link = esc(f'day-{update["published"]}.html#item-{update["id"]}')
        flags.append(f'<a class="map-flag" href="{link}" title="{esc(update["title"])}">New update, check</a>')
    if changed:
        link = f'<a href="{esc(cell["source_url"])}" title="Open the official source">Source changed, check <time>{esc(source["changed"])}</time></a>'
        shown = [line for line in map(display_line, source.get("changed_lines", [])) if line][:5]
        lines = "".join(f"<li>{esc(line)}</li>" for line in shown)
        detail = f'<details class="map-flag-detail"><summary>New source lines</summary><ul>{lines}</ul></details>' if shown else ""
        flags.append(f'<div class="map-flag map-flag-source">{link}{detail}</div>')
    if "error" in source:
        flags.append('<span class="map-flag">Source scan unavailable</span>')
    primary = cell["source_url"]
    extra = "".join(f'<li><a data-map-source href="{esc(url)}">{esc(url.split("/")[2])} · source {i}</a></li>'
                    for i, url in enumerate(dict.fromkeys(cell.get("source_urls", [])), start=2) if url != primary)
    notes = "".join(f'<p>{label}{esc(cell[key])}</p>' for key, label in (("note", ""), ("eu_note", "EU: ")) if cell.get(key))
    if extra:
        notes += f'<ul>{extra}</ul>'
    details = f'<details><summary>Notes &amp; sources</summary>{notes}</details>' if notes else ""
    scan = f'<small>Source scan <time>{esc(source["checked"])}</time></small>' if source.get("checked") else ''
    return f"""<article class="map-cell" data-vendor="{vendor}" data-status="{esc(cell['status'])}" data-verified="{str(verified).lower()}" data-tier-evidence="{esc(json.dumps(evidence))}" data-tier-values="{esc(json.dumps(values))}" data-value="{esc(cell['value'])}" data-note="{esc(cell.get('note') or '')}" data-eu-note="{esc(cell.get('eu_note') or '')}" data-review-date="{esc(review_date)}" data-scan-error="{esc(source.get('error', ''))}">
<h3 class="a-{color}">{name}</h3><span class="map-status">{esc(cell['status'].capitalize())}</span>
{''.join(flags)}<p>{esc(cell['value'])}</p><small><a data-map-source href="{esc(primary)}">Official source</a> · checked <time data-map-checked>{esc(cell['checked'])}</time></small>
{scan}{details}</article>"""


def plan_groups(meta):
    groups = []
    for vendor in meta["vendors"]:
        label, color = VENDORS[vendor]
        tiers = meta["tiers"][vendor]
        groups.append(f'<details class="plan-group"><summary class="a-{color}">{label}</summary>')
        if note := meta.get("plan_notes", {}).get(vendor):
            groups.append(f'<p class="muted">{esc(note)}</p>')
        for group, names in (tiers.items() if isinstance(tiers, dict) else [("current", tiers)]):
            for name in names:
                plan = plan_label(vendor, name)
                tag = " <small>(legacy)</small>" if group == "legacy" else ""
                groups.append(f'<label><input type="checkbox" data-plan data-vendor="{vendor}" data-legacy="{str(group == "legacy").lower()}" value="{esc(plan)}" autocomplete="off"><span>{esc(name)}{tag}</span></label>')
        groups.append("</details>")
    return "".join(groups)


def render(baseline, state, *, stack_check=False):
    if not baseline:
        return "<h1>Subscription map</h1><p>The baseline is not available in this build.</p>"
    meta = baseline["meta"]
    rows = []
    row_links = []
    priorities = []
    for row in meta["rows"]:
        cells = baseline["rows"][row]
        label = LABELS[row]
        row_links.append(f'<a class="chip" href="#{row}">{label}</a>')
        priorities.append(f'<label><input type="checkbox" data-priority="{row}" autocomplete="off"> {label}</label>')
        cards = "".join(cell_html(vendor, cells[vendor], state.get("sources", {}).get(cells[vendor]["source_url"], {}),
                                  state.get("updates", {}).get(row, {}).get(vendor, {}),
                                  tier_evidence(row, vendor, cells[vendor]["status"], meta["tiers"][vendor], cells[vendor]),
                                  tier_values(vendor, cells[vendor], meta["tiers"][vendor]))
                        for vendor in meta["vendors"])
        definition = meta.get("feature_definitions", {}).get(row, "")
        explanation = f'<p class="muted">{esc(definition)}</p>' if definition else ""
        attributes = f'id="{row}" data-label="{label}" data-kind="{ROW_KINDS[row]}"'
        content = f'{explanation}<div class="map-grid">{cards}</div>'
        if stack_check:
            rows.append(f'<section class="map-row" {attributes}><h2>{label}</h2>{content}</section>')
        else:
            rows.append(f'<details class="map-row map-category" {attributes}><summary><h2>{label}</h2></summary><div class="map-category-body">{content}</div></details>')
    definitions = "".join(f'<li><b>{esc(status.capitalize())}:</b> {esc(text)}</li>' for status, text in meta["status_definitions"].items())
    intro = page_hero("map", kicker=f"{len(meta['vendors'])} products / {len(baseline['rows'])} comparison rows / official sources",
                      title="Subscription map.", accent="The evidence.",
                      description="Compare what individual paid AI subscriptions include, from price",
                      continuation="and limits to coding, ongoing agents and reusable Bot teams.",
                      actions='<p class="cta"><a class="btn" href="stack-check.html">Check my stack <span aria-hidden="true">↗</span></a><a class="btn btn-quiet" href="#price_plans">Explore the evidence <span aria-hidden="true">↓</span></a></p>',
                      panel=panels.map_panel(len(baseline['rows']), len(meta['vendors']),
                                             sum(len(cells) for cells in baseline['rows'].values())))
    intro += f"""
<div class="evidence-legend" aria-label="Evidence status key"><span><i class="status-light verified"></i>Verified</span><span><i class="status-light conditional"></i>Conditional</span><span><i class="status-light off"></i>Not included / not checked</span><a href="#map-method">What these mean ↗</a></div>
<section class="map-guide"><p>{esc(meta['scope'])}</p>
<details id="map-method"><summary>What is checked and what is automated?</summary>
<p>Baseline edition <time>{esc(meta['checked'])}</time>; every cell carries its own check date. Scheduled cloud work can start without an open user session. Event-triggered work, an ongoing personal agent and reusable Bot teams are checked separately; a one-off remote coding run does not establish them.
No EU note is not a guarantee of availability.</p><ul>{definitions}</ul>
<p>Daily runs look for related new ticker items using keywords where the ticker covers the vendor. They also compare readable text from each cell’s primary source against the last successful scan, without AI. A first scan only sets a comparison point; an unavailable scan is reported separately.</p>
<p>Flags are review prompts: the page or topic may have changed without any plan entitlement changing. Automation never updates a cell’s claim, evidence status or editorial check date.</p></details></section>"""
    comparison = f'''<div class="section-heading"><span class="eyebrow">The evidence / All {len(meta['vendors'])} products</span><a href="stack-check.html">Check your stack ↗</a></div>
<div class="map-jumps" aria-label="Jump to comparison row">{"".join(row_links)}</div>
<div class="map-category-controls cta" hidden><button type="button" class="btn btn-quiet" data-map-open="true">Expand all categories</button><button type="button" class="btn btn-faint" data-map-open="false">Collapse all categories</button></div>{''.join(rows)}'''
    stack = f"""<div class="stack-check" id="stack-check" data-evidence-url="subscriptions.html" data-baseline-checked="{esc(meta['checked'])}">
<div id="stack-controls" hidden><section class="stack-console stack-inputs" aria-labelledby="stack-input-title"><div class="kicker">Personal console / browser only</div><h2 id="stack-input-title">Stack check</h2>
<p>Pick the subscriptions you pay for. No account: your choices stay on this page and are not sent or saved.</p>
<p>Start with what your stack does not cover or establish, and the documented plans that would change it. Then see what you already own. No AI or export needed.</p>
<fieldset id="stack-plans" tabindex="-1"><legend><span class="step-number">01</span> Your paid plans</legend><p class="muted">Open a vendor. Switch on the plans you have.</p><div class="plan-groups">{plan_groups(meta)}</div></fieldset>
<fieldset><legend><span class="step-number">02</span> Matters to me <small id="priority-count" aria-live="polite">0 of 3</small></legend>
<p class="muted">Optional: mark up to three things to put them first in your result.</p><div class="map-priorities">{"".join(priorities)}</div></fieldset>
</section><p id="stack-announcement" role="status" aria-atomic="true"></p>
<section class="stack-console" id="stack-results" hidden aria-labelledby="stack-result-title">
<div class="stack-result-head" id="stack-result-head"><div class="kicker">Your selected plans / dated official evidence</div><h2 id="stack-result-title">Your result</h2><p class="muted" id="stack-priority-answer">See what remains open, what your next tier changes, and what your plans already establish.</p>
<p id="stack-summary"></p>
<p id="stack-price-total"></p><details class="overlap-method"><summary>Prices behind this total</summary><div id="stack-price-facts"></div></details>
<details class="overlap-method"><summary>How overlap is counted</summary><p class="muted">The overlap count includes only capability rows and only verified, unflagged coverage. A capability counts once when two or more picked plans meet that bar; it doesn’t mean they offer the same product. Local coding, cloud coding, schedules, event triggers and ongoing personal agents are distinct. Price, billing, usage and named-model allowances appear as plan terms, not interchangeable capabilities. Conditional coverage may depend on tier, region or rollout.</p></details>
<div class="stack-result-nav cta" role="navigation" aria-label="Your result sections"><a class="btn" href="#stack-needs-title">03 Missing first ↓</a><a class="btn btn-quiet" href="#stack-export">04 Prompt &amp; export ↓</a><a class="btn btn-muted" href="#stack-verdict-title">05 Your coverage ↓</a><a class="btn btn-faint" href="#stack-other-title">06 Other plans ↓</a></div></div>
<fieldset class="stack-needs stack-stage"><legend id="stack-needs-title"><h3><span class="step-number">03</span> Missing first</h3></legend><p class="stack-stage-intro">Your first evaluation: capabilities left open or explicitly excluded, and every documented current-plan option.</p><p class="muted">Included with conditions and recheck pending are not missing capabilities. Open questions and explicit exclusions stay separate. Reusable role Bots are not the same as a project's coding workers.</p><div id="stack-needs"></div></fieldset>
<fieldset id="stack-export" class="stack-export stack-stage">
<legend><h3><span class="step-number">04</span> Prompt &amp; export</h3></legend><p class="stack-stage-intro">Put your stack to use: optionally get a short explanation from your preferred AI, or copy the full evidence.</p><p class="muted">The prompt separates confirmed access, benefits included with conditions, pending source rechecks, and open questions. It names every documented option for what is still open or excluded, then useful things you already own. The supplied facts should not send you away to research providers. It requests at most 250 words; responses can vary by model.</p>
<p class="muted">Copying only uses your clipboard. Nothing is sent automatically. If you paste it into an AI service, you share your selected plans with that service.</p>
<div class="stack-export-actions"><label>Format <select id="stack-format"><option value="markdown">AI explanation prompt (Markdown)</option><option value="json">Full evidence data (JSON)</option></select></label>
<button type="button" class="btn" id="stack-copy" disabled>Copy explanation prompt</button><span id="stack-copy-status" role="status"></span></div>
<div id="stack-copy-preview" hidden><label for="stack-copy-output">Export text</label><textarea id="stack-copy-output" rows="12" readonly spellcheck="false"></textarea></div></fieldset>
<fieldset class="stack-verdict stack-stage"><legend id="stack-verdict-title"><h3><span class="step-number">05</span> Your coverage</h3></legend><p class="stack-stage-intro">Your next tier's documented changes, followed by your included products, source-stated limits and conditions. Plan allowances are not separate budgets for each feature. When no task cap is stated, its exact limit is unknown.</p><p id="stack-picked"></p><div id="stack-next-tiers" class="stack-next-tiers"></div><section class="stack-coverage-box" aria-labelledby="stack-coverage-title"><h4 id="stack-coverage-title">What your plans cover, capability by capability</h4><p class="muted">One row per capability: its status and which of your plans it applies to. Open a row for the explanation, limits and official sources.</p><dl class="stack-legend muted" aria-label="Status labels"><dt>Confirmed</dt><dd>the official source states your tier includes it.</dd><dt>Included with conditions</dt><dd>included, with account, region or rollout limits.</dd><dt>Open</dt><dd>the sources do not establish it for your tier; not proof it is missing.</dd><dt>Recheck pending</dt><dd>confirmed before, but its official source changed or the vendor posted an update since the last review.</dd><dt>Not included</dt><dd>the source explicitly excludes it.</dd></dl><div id="stack-snapshot" class="stack-snapshot"></div></section><p id="stack-overlap"></p><p id="stack-next-step"></p><p class="muted">This is a dated source snapshot, not an account check. A confirmed category needs one qualifying plan, not every selected plan. Conditions and pending source rechecks are not missing capabilities. Matching capabilities do not mean identical tools or wasted subscriptions.</p></fieldset>
<fieldset class="stack-other-plans stack-stage"><legend id="stack-other-title"><h3><span class="step-number">06</span> What unselected plans would change</h3></legend><p class="stack-stage-intro">Compare other plans with your choices. Open a vendor, then a plan to see its price, benefits and conditions.</p><p id="stack-alternatives-summary"></p><p class="muted">Every unselected plan is compared, even when your plans already cover a category. Only an explicit exclusion counts as a missing capability; an alternative can also offer firmer evidence or a different product in a category you already cover.</p><div id="stack-alternatives"></div></fieldset>
<fieldset class="stack-stage stack-source-stage"><legend><h3><span class="step-number">07</span> Plan details &amp; official sources</h3></legend><p class="stack-stage-intro">Inspect the source-backed terms and capabilities for the plans you selected.</p>
<details class="stack-detail-section"><summary>Terms of your plans</summary><div id="stack-terms"></div></details>
<details class="stack-detail-section"><summary>What your plans cover</summary><div id="stack-owned"></div></details>
<section><h3>Open or excluded capabilities</h3><p class="muted">Other plans are shown for comparison, not as purchase recommendations.</p><div id="stack-gaps"></div></section>
</fieldset>
</section><p class="stack-empty-hint">Pick at least one paid plan in 01 to reveal your result, explanation prompt and plan comparison.</p></div><noscript>Enable JavaScript to compare your plans locally.</noscript></div>"""
    if stack_check:
        hero = page_hero("stack", kicker="Your subscriptions / browser only", title="Your stack.", accent="The full picture.",
                         description="Find what is missing, which plan changes that,",
                         continuation="and what you can already put to work.",
                         actions='<p class="cta"><a class="btn" href="#stack-plans" data-stack-plan-link hidden>Pick your plans <span aria-hidden="true">↓</span></a><a class="btn btn-quiet" href="#stack-needs-title" data-stack-result-link hidden>Missing first ↓</a><a class="btn btn-faint" href="#stack-export" data-stack-result-link hidden>Prompt &amp; export ↓</a></p>',
                         panel=panels.stack([(VENDORS[v][0], len(tier_names(meta['tiers'][v])))
                                             for v in meta['vendors']], len(baseline['rows'])))
        # Inert, source-backed card templates also power the selected-plan detail cards.
        return hero + stack + '<template id="stack-evidence">' + ''.join(rows) + '</template><script src="subscriptions.js" defer></script>'
    legacy = '''<script>(()=>{const redirect=()=>{if(location.hash.startsWith("#stack-"))location.replace("stack-check.html"+location.hash)};redirect();addEventListener("hashchange",redirect)})();</script><noscript><a href="stack-check.html">The Stack check has moved to its own page.</a></noscript>'''
    return intro + comparison + legacy + '<script src="subscription-map.js" defer></script>'
