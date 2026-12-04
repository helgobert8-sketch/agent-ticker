"""Daily routine: collect -> dedupe -> AI edit -> pricing watch -> brief -> log -> build.

    python -m ticker.run                 # full daily run (network + AI if a token is set)
    python -m ticker.run --build-only    # rebuild the site from data/
"""
import argparse
import os
import time
import traceback
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlparse

from . import pricing, site, sources, subscriptions
from .ai import ENRICH_BATCH, Editor
from .util import BURST_NEW_PER_SOURCE, days_between, load_json, now_iso, save_json, today

AGENT_NAMES = {k: v["name"] for k, v in sources.AGENTS.items()}


def in_brief_window(entry, cutoff):
    """Whether an entry's publication date falls inside the brief's recency window."""
    if entry.get("date_precision") == "month":
        return entry["published"][:7] >= cutoff[:7]
    return entry["published"] >= cutoff


def _content_key(entry):
    return (
        entry.get("agent"),
        entry.get("source"),
        (entry.get("title") or "").strip(),
        entry.get("published") or "",
        (entry.get("body") or "").strip(),
    )


def _host(entry):
    return urlparse(entry.get("url") or "").netloc.lower()


def _staleness_anchor(entry):
    """Latest calendar day a month-precision entry could have been published."""
    if entry.get("date_precision") == "month":
        published = date.fromisoformat(entry["published"])
        next_month = date(published.year + (published.month == 12), (published.month % 12) + 1, 1)
        return (next_month - timedelta(days=1)).isoformat()
    return entry["published"]


def merge(store, fresh, day, backfill_days, seen=None):
    """Add unseen entries; return the new ones. Old history is only taken on the first run.

    `seen` holds ids of items skipped as too old, so they never resurface as news later."""
    seen = set() if seen is None else seen
    known = {e["id"] for e in store} | seen
    known_hosts = {}
    for e in store:
        known_hosts.setdefault(_content_key(e), set()).add(_host(e))
    first_run = not store and not seen
    cutoff = (date.fromisoformat(day) - timedelta(days=backfill_days)).isoformat()
    new = []
    for e in fresh:
        if e["id"] in known:
            continue
        if not e.get("published"):
            e["published"] = day
        content_key = _content_key(e)
        host = _host(e)
        existing_hosts = known_hosts.get(content_key)
        if existing_hosts and host and any(h and h != host for h in existing_hosts):
            seen.add(e["id"])  # same item under a renamed guid/link across a domain migration
            known.add(e["id"])
            continue
        too_old = e["published"][:7] < cutoff[:7] if e.get("date_precision") == "month" else e["published"] < cutoff
        if (first_run and too_old) or (not first_run and days_between(_staleness_anchor(e), day) > 45):
            seen.add(e["id"])  # history before launch, or old items surfacing late, are not news
            known.add(e["id"])
            continue
        e["first_seen"] = day
        known.add(e["id"])
        known_hosts.setdefault(content_key, set()).add(host)
        new.append(e)
    return new


def new_by_source(new):
    return dict(sorted(Counter(e["agent"] for e in new if not e.get("pricing")).items()))


def burst_hold(counts, limit=BURST_NEW_PER_SOURCE):
    """Hold the newsletter when one source suddenly yields more new entries than a normal day."""
    burst = {agent: n for agent, n in counts.items() if n > limit}
    return {"reason": "burst", "limit": limit, "sources": burst} if burst else None


def find_source_gaps(source_status, pricing_status=None):
    """Map collection health to unavailable/partially read sources for the daily brief."""
    gaps = {}
    for agent, status in source_status.items():
        if not status.get("ok") or not status.get("items"):
            gaps.setdefault(agent, []).append("changelog_unavailable")
        elif status.get("warning"):
            gaps.setdefault(agent, []).append("changelog_partial")
    for agent, status in (pricing_status or {}).items():
        if not status.get("ok"):
            gaps.setdefault(agent, []).append("pricing_unavailable")
    return gaps


def run(data_dir="data", out_dir="public", backfill_days=30, agents=None, editor=None):
    started = time.time()
    day = today()
    editor = editor or Editor()
    store = load_json(os.path.join(data_dir, "entries.json"), [])
    briefs = load_json(os.path.join(data_dir, "briefs.json"), {})
    plans = load_json(os.path.join(data_dir, "plans.json"), {})
    runs = load_json(os.path.join(data_dir, "runs.json"), [])
    seen = set(load_json(os.path.join(data_dir, "seen.json"), []))
    trigger = os.environ.get("GITHUB_EVENT_NAME") or "local"
    log = {"date": day, "started": now_iso(), "trigger": trigger, "sources": {}, "pricing": {}, "new": 0}
    previous = runs[-1]["sources"] if runs else {}

    fresh = []
    for agent in agents or sources.AGENTS:
        try:
            got = sources.collect(agent, year_hint=int(day[:4]), month_hint=int(day[5:7]))
            fresh.extend(got)
            log["sources"][agent] = {"ok": True, "items": len(got)}
            before = previous.get(agent, {}).get("items") or 0
            if not got or len(got) < before / 2:
                log["sources"][agent]["warning"] = f"{len(got)} items, {before} on the previous run"
        except sources.PartialSourceError as exc:
            got = exc.entries
            fresh.extend(got)
            log["sources"][agent] = {"ok": True, "items": len(got), "warning": "partial source failure: " + "; ".join(exc.failures)[:160]}
        except Exception as exc:
            log["sources"][agent] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    first_run = not store and not seen
    new = merge(store, fresh, day, backfill_days, seen)
    log["new_by_source"] = new_by_source(new)
    hold = None if first_run else burst_hold(log["new_by_source"])
    if hold:
        log["hold"] = hold
    editor.enrich(new, AGENT_NAMES)
    for e in new:
        e.pop("body_full", None)

    pricing_changes = []
    pricing_items = []
    to_extract = {}
    for agent in agents or sources.AGENTS:
        try:
            res = pricing.check(agent, data_dir)
            log["pricing"][agent] = {"ok": True, "changed": res["changed"]}
            if res["changed"]:
                log["pricing"][agent]["kind"] = res["kind"]  # "price": a price or plan figure changed; "text": other wording only
            if res.get("ignored_text_changed"):
                log["pricing"][agent]["ignored_text_changed"] = True  # X-Money/cashback/APY-only diff: logged, no pricing alert
            if res["rebased"]:
                log["pricing"][agent]["rebased"] = True  # page cleanup changed: new baseline, no alert
            if res["changed"]:
                pricing_changes.append(res)
                pricing_items.append(pricing_entry(res, day, editor))
            if res["changed"] or res["first"] or res["rebased"] or agent not in plans or plans[agent].get("stale"):
                to_extract[agent] = res  # extracted together in one request after the loop
            if agent in plans:
                plans[agent]["checked"] = day
        except Exception as exc:
            log["pricing"][agent] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    if to_extract:
        extracted = editor.summarize_pricing_pages({AGENT_NAMES[a]: res["text"] for a, res in to_extract.items()})
        for agent, res in to_extract.items():
            got = extracted.get(AGENT_NAMES[agent])
            if got:
                plans[agent] = {"plans": got, "checked": day, "url": res["url"]}
            elif agent in plans:
                plans[agent]["stale"] = True  # retried on the next run; the page says it is outdated

    source_gaps = find_source_gaps(log["sources"], log["pricing"])
    subscription_checks = subscriptions.refresh(data_dir, [*new, *pricing_items], day)
    if subscription_checks is not None:
        log["subscription_map"] = subscription_checks

    store.extend(pricing_items)
    store.extend(new)
    store.sort(key=lambda e: (e["published"], e.get("first_seen", "")), reverse=True)

    brief_cutoff = (date.fromisoformat(day) - timedelta(days=3)).isoformat()
    todays = [e for e in store if e.get("first_seen") == day and not e.get("pricing") and in_brief_window(e, brief_cutoff)]
    todays_pricing = [e["pricing"] for e in store if e.get("first_seen") == day and e.get("pricing")]
    if day in briefs and not new and not pricing_changes and not (briefs[day].get("editor") == "rules" and editor.enabled and (todays or todays_pricing)):
        pass  # a rerun on the same day with nothing new keeps the published brief, unless AI can now rewrite it
    elif runs or todays or todays_pricing:  # first run backfills history; brief only real news
        briefs[day] = editor.brief(day, todays, todays_pricing, AGENT_NAMES, source_gaps=source_gaps)
        briefs[day]["count"] = len(todays) + len(todays_pricing)
    else:
        briefs[day] = {"headline": "Agent-Ticker went live and loaded the last 30 days of official changes.", "bullets": [], "editor": "rules", "count": 0}

    # Optional re-editing of older rule-written items: only on a clean run, one attempt per request, within the cap.
    backlog_calls = min(int(os.environ.get("AI_BACKLOG_CALLS", "2")), editor.max_calls - editor.attempts)
    if editor.enabled and not editor.errors and backlog_calls > 0:
        for e in [e for e in store if e.get("editor") == "pricing-watch" and e.get("pricing") and e.get("first_seen") != day][:1]:
            note = editor.pricing_note(AGENT_NAMES[e["agent"]], e["pricing"]["added"], e["pricing"]["removed"], retry=False, **pricing_kind(e["pricing"]))
            backlog_calls -= 1
            if note["editor"] == "ai":
                e.update(note)
        backlog = [e for e in store if e.get("editor") == "rules"][: max(backlog_calls, 0) * ENRICH_BATCH]
        before = {e["id"]: (e.get("category"), e.get("headline"), e.get("takeaway")) for e in backlog}
        for i in range(0, len(backlog), ENRICH_BATCH):
            if editor.errors:  # one failed request ends the optional work for this run
                break
            editor.enrich(backlog[i : i + ENRICH_BATCH], AGENT_NAMES, retry=False)
        for e in backlog:  # a failed call must not overwrite earlier text with rule output of a different shape
            if e.get("editor") != "ai":
                e["category"], e["headline"], e["takeaway"] = before[e["id"]]
        log["ai_backlog"] = sum(1 for e in backlog if e.get("editor") == "ai")

    log.update(
        new=len(new),
        pricing_changes=sum(1 for p in pricing_changes if p["kind"] == "price"),
        pricing_text_changes=sum(1 for p in pricing_changes if p["kind"] == "text"),
        ai_calls=editor.calls,
        ai_attempts=editor.attempts,
        ai_error_count=len(editor.errors),
        ai_errors=editor.errors[:5],
        ai_model=editor.model if editor.token else None,
        seconds=round(time.time() - started, 1),
    )
    runs.append(log)

    save_json(os.path.join(data_dir, "entries.json"), store)
    save_json(os.path.join(data_dir, "briefs.json"), briefs)
    save_json(os.path.join(data_dir, "plans.json"), plans)
    save_json(os.path.join(data_dir, "runs.json"), runs[-400:])
    save_json(os.path.join(data_dir, "seen.json"), sorted(seen))
    site.build(data_dir, out_dir)
    return log


def pricing_kind(p):
    """The price/text classification of a pricing change, as pricing_note keyword arguments."""
    return {"kind": p.get("kind"), "figures_added": p.get("figures_added") or [], "figures_removed": p.get("figures_removed") or []}


def pricing_title(agent, kind):
    name = AGENT_NAMES[agent]
    return f"{name} pricing page: price or plan figures changed" if kind == "price" else f"{name} pricing page text changed"


def pricing_entry(res, day, editor):
    from .util import stable_id

    added = "; ".join(res["added"][:6])
    removed = "; ".join(res["removed"][:6])
    body = (f"Lines added since the previous scan: {added}" if added else "") + (f"\nLines removed since the previous scan: {removed}" if removed else "")
    kind = pricing_kind(res)
    note = editor.pricing_note(AGENT_NAMES[res["agent"]], res["added"], res["removed"], **kind)
    return {
        "id": stable_id(res["agent"], "pricing", day),
        "agent": res["agent"],
        "title": pricing_title(res["agent"], res["kind"]),
        "headline": note["headline"],
        "takeaway": note["takeaway"],
        "body": body.strip(),
        "url": res["url"],
        "published": day,
        "first_seen": day,
        "date_precision": "day",
        "category": "pricing",
        "source": res["url"],
        "editor": note["editor"],
        "pricing": {"agent": res["agent"], "added": res["added"][:8], "removed": res["removed"][:8], **kind},
    }


def ran_after_reset(data_dir, day):
    runs = load_json(os.path.join(data_dir, "runs.json"), [])
    after_reset = f"{day}T08:00"  # a run before the Gemini reset must not count as that day's collection
    return any(r.get("date") == day and r.get("started", "") >= after_reset for r in runs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out-dir", default="public")
    ap.add_argument("--build-only", action="store_true")
    ap.add_argument("--backfill-days", type=int, default=30)
    ap.add_argument("--skip-if-ran-today", action="store_true", help="rebuild when an automatic trigger already collected today")
    args = ap.parse_args()
    if args.skip_if_ran_today and ran_after_reset(args.data_dir, today()):
        print("a run already collected today; rebuilding only")
        args.build_only = True
    if args.build_only:
        site.build(args.data_dir, args.out_dir)
        return
    try:
        log = run(args.data_dir, args.out_dir, args.backfill_days)
    except Exception:
        traceback.print_exc()
        raise
    print({k: log[k] for k in ("date", "new", "pricing_changes", "pricing_text_changes", "ai_calls", "seconds")})
    failed = [a for a, s in log["sources"].items() if not s["ok"]]
    if failed:
        print("source failures:", failed)
    if "subscription_map" in log:
        print("subscription map:", log["subscription_map"])
    if log.get("hold"):
        print("newsletter held for review:", log["hold"])


if __name__ == "__main__":
    main()
