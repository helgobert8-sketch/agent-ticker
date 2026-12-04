"""The AI editor: classifies entries, writes one-line takeaways and the daily brief.

Uses Google Gemini (free tier) by default, or any OpenAI-compatible endpoint, with the AI_TOKEN secret.
Without a token every step falls back to deterministic rules, so the site never stalls.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

from .pricing import explicit_price_change  # noqa: F401  (re-exported for callers of ai.explicit_price_change)
from .util import clip

CATEGORIES = ("feature", "model", "pricing", "deprecation", "fix")

RULES = [
    ("deprecation", r"\b(deprecat\w*|end of life|retire[ds]?|retirement|sunset\w*|removed|removal|no longer (available|served|supported))\b"),
    ("pricing", r"(\b(pric(e|es|ing)|billing|credits?|quotas?|ACUs?|subscriptions?|discounts?|spend limits?|free tier|paid plans?)\b|\$\d)"),
    ("model", r"\b(models?|gpt-?\d[\w.-]*|o\d-[\w-]+|grok[- ](\d|code|voice|imagine)[\w.-]*|claude (opus|sonnet|haiku)|(opus|sonnet|haiku) \d[\d.]*|gemini|context window)\b"),
    ("fix", r"^(fixed|fixes|fix|bug ?fix(es)?)\b"),
]
RELEASE_TITLE = re.compile(r"^(?:(Claude Code|Codex CLI|Antigravity [A-Za-z ]+|Grok Build) \d|(Cursor IDE|Cursor SDK|Agents Window|Bugbot): v?\d)")


def heuristic_category(title, body, section=None):
    """Judge by the title (bodies mention plans, models and removals in passing); release bundles by their bullets."""
    if section and re.search(r"\bfix", section, re.I):
        return "fix"
    if RELEASE_TITLE.match(title):
        bullets = [l.strip("-•* ").lower() for l in body.splitlines() if l.strip().startswith(("-", "•", "*"))]
        return "fix" if bullets and all(b.startswith("fix") for b in bullets) else "feature"
    for cat, pat in RULES:
        if re.search(pat, title, re.I):
            return cat
    return "feature"


def heuristic_takeaway(entry):
    body = entry.get("body") or ""
    lines = [l.strip("-•* ").strip() for l in body.splitlines() if l.strip()]
    lines = [l for l in lines if not l.endswith(":") and not re.match(r"^(full changelog|what's changed)\b", l, re.I)]
    highlights = [l for l in lines if re.match(r"^(added|new|introduc|you can now|now )", l, re.I)] or lines
    return clip(highlights[0] if highlights else entry["title"], 200)


OPENAI = "https://api.openai.com/v1"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODEL = "gemini-4-hydrogen"
ENRICH_BATCH = 16  # changelog items per request; each item keeps its own text and output budget
MAX_ATTEMPTS = 12  # requests per run, retries included; the Gemini free tier allows 20 a day


def figure_summary(p):
    """'new: 125 credit; gone: 100 credit' for a price-kind pricing change."""
    parts = [f"{label}: {', '.join(list(p.get(key) or [])[:4])}" for label, key in (("new", "figures_added"), ("gone", "figures_removed")) if p.get(key)]
    return "; ".join(parts) or "see the changed lines"


class Editor:
    def __init__(self, token=None, base_url=None, model=None, max_calls=None):
        self.token = token if token is not None else os.environ.get("AI_TOKEN")
        openai_key = (self.token or "").startswith("sk-")  # never send an OpenAI key to the Gemini default
        self.base_url = base_url or os.environ.get("AI_BASE_URL") or (OPENAI if openai_key else GEMINI)
        self.model = model or os.environ.get("AI_MODEL") or ("gpt-4.1-mini" if openai_key else GEMINI_MODEL)
        self.max_calls = max_calls if max_calls is not None else int(os.environ.get("AI_MAX_CALLS") or MAX_ATTEMPTS)
        self.calls = 0
        self.attempts = 0
        self.errors = []
        self.enabled = bool(self.token) and os.environ.get("AI_DISABLED") != "1"
        self.gemini = "generativelanguage.googleapis.com" in self.base_url
        self.pace = float(os.environ.get("AI_PACE_SECONDS") or 7)

    def chat(self, system, user, max_tokens=1500, retry=True):
        """One request; `retry=False` for optional work, so an overloaded model costs a single attempt."""
        if not self.enabled or self.attempts >= self.max_calls:
            return None
        if self.calls and self.gemini:
            time.sleep(self.pace)  # Gemini's free tier allows only a few requests per minute
        self.calls += 1
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if self.gemini:
            # Gemini 3+/4 always think and thinking tokens count against max_tokens
            payload.update(reasoning_effort="low", max_tokens=max_tokens + 4096)
        tries = 3 if retry else 1
        for attempt in range(tries):
            if self.attempts >= self.max_calls:
                return None
            self.attempts += 1
            try:
                req = urllib.request.Request(
                    self.base_url.rstrip("/") + "/chat/completions",
                    data=json.dumps(payload).encode(),
                    headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.load(resp)
                choice = data["choices"][0]
                content = (choice.get("message") or {}).get("content")
                if not content:
                    self.errors.append(f"empty reply (finish_reason: {choice.get('finish_reason')})")
                    return None
                return content
            except urllib.error.HTTPError as exc:
                raw = exc.read() or b""
                code = self._error_code(exc, raw)
                exhausted = "insufficient_quota" in code or bool(re.search(rb"per ?day", raw, re.I))
                if exc.code in (429, 500, 502, 503, 504) and not exhausted and attempt < tries - 1:
                    time.sleep(15 * (attempt + 1))  # rate limit or overload: wait long enough for the spike to pass
                    continue
                self.errors.append(f"HTTP {exc.code}: {code}")
                if exc.code in (401, 403) or exhausted:
                    self.enabled = False  # every further call would fail the same way
                return None
            except Exception as exc:  # network or schema: degrade to rules after transient retries
                timeout = isinstance(exc, TimeoutError) or "timed out" in str(exc).lower() or "timeout" in type(exc).__name__.lower()
                if timeout and attempt < tries - 1:
                    time.sleep(15 * (attempt + 1))
                    continue
                self.errors.append(f"{type(exc).__name__}: {clip(str(exc), 160)}")
                return None

    @staticmethod
    def _error_code(exc, raw=b""):
        """OpenAI: {"error": {"code": ...}}; Gemini: [{"error": {"status": ..., "message": "Quota exceeded for metric ..."}}]."""
        try:
            body = json.loads(raw or b"{}")
            err = (body[0] if isinstance(body, list) and body else body).get("error") or {}
            code = err.get("code") if isinstance(err.get("code"), str) else None
            label = code or err.get("type") or err.get("status") or str(exc.reason)
            msg = err.get("message")
            if msg and not code:
                quota = re.findall(r"Quota exceeded for metric: [^\n*]+", msg)
                return f"{label}: {clip('; '.join(quota) if quota else msg, 300)}"
            return label
        except Exception:
            return str(exc.reason)

    @staticmethod
    def _json(text):
        if not text:
            return None
        m = re.search(r"\{.*\}|\[.*\]", text, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            return None

    def enrich(self, entries, agent_names, batch=ENRICH_BATCH, retry=True):
        """Set category, headline and takeaway on each entry (in place)."""
        system = (
            "You edit Agent-Ticker, a daily briefing for vibe coders on AI coding agents. "
            "For each changelog item return JSON {\"items\":[{\"id\":...,\"category\":one of "
            f"{list(CATEGORIES)},\"headline\":max 80 chars plain English,\"takeaway\":max 170 chars on what "
            "it means for someone building apps with this agent}]}. Category 'model' only when an AI model is added, "
            "changed or renamed; 'pricing' only for prices, plans, credits, quotas or billing; 'deprecation' only when "
            "something is deprecated, retired or removed; 'fix' only when the item is bug fixes; otherwise 'feature'. "
            "Keep identifiers such as env vars, flags and model ids exactly as written. "
            "Release notes that bundle many changes: headline the most useful change. Facts only from the text."
        )
        for i in range(0, len(entries), batch):
            chunk = entries[i : i + batch]
            items = [
                {"id": e["id"], "agent": agent_names[e["agent"]], "title": e["title"], "text": clip(e["body"], 900)}
                for e in chunk
            ]
            parsed = self._json(self.chat(system, json.dumps(items, ensure_ascii=False), 200 * len(chunk) + 100, retry=retry))
            by_id = {}
            if isinstance(parsed, dict):
                by_id = {str(x.get("id")): x for x in (parsed.get("items") or []) if isinstance(x, dict)}
            for e in chunk:
                got = by_id.get(e["id"])
                if got and got.get("category") in CATEGORIES and all(isinstance(got.get(k) or "", str) for k in ("headline", "takeaway")):
                    e["category"] = got["category"]
                    e["headline"] = clip(got.get("headline") or e["title"], 100)
                    e["takeaway"] = clip(got.get("takeaway") or heuristic_takeaway(e), 220)
                    e["editor"] = "ai"
                else:
                    e["category"] = heuristic_category(e["title"], e["body"], e.get("section"))
                    e["headline"] = e["title"]
                    e["takeaway"] = heuristic_takeaway(e)
                    e["editor"] = "rules"
        return entries

    @staticmethod
    def source_coverage_note(source_gaps, agent_names):
        """Human-readable caveat for unreadable or partly read changelog and pricing sources."""
        def names(kind):
            return [agent_names[a] for a, states in (source_gaps or {}).items() if kind in states and a in agent_names]

        def listed(items):
            if len(items) > 2:
                return ", ".join(items[:-1]) + " and " + items[-1]
            return " and ".join(items)

        parts = []
        changelogs = names("changelog_unavailable")
        if changelogs:
            noun = "changelog source" if len(changelogs) == 1 else "changelog sources"
            parts.append(f"the {noun} for {listed(changelogs)} could not be read")
        pricing = names("pricing_unavailable")
        if pricing:
            noun = "pricing page" if len(pricing) == 1 else "pricing pages"
            parts.append(f"the {noun} for {listed(pricing)} could not be read")
        partial = names("changelog_partial")
        if partial:
            noun = "changelog source" if len(partial) == 1 else "changelog sources"
            verb = "was" if len(partial) == 1 else "were"
            parts.append(f"the {noun} for {listed(partial)} {verb} only partially read")
        if not parts:
            return None
        return "Source coverage: " + "; ".join(parts) + ". This brief may be incomplete."

    def brief(self, day, entries, pricing_changes, agent_names, source_gaps=None):
        """Return {'headline','bullets':[...],'editor'} for one day's news."""
        source_note = self.source_coverage_note(source_gaps, agent_names)
        if not entries and not pricing_changes:
            if source_note:
                affected = [agent_names[a] for a in source_gaps if a in agent_names]
                label = ", ".join(affected[:-1]) + (" and " if len(affected) > 1 else "") + affected[-1] if affected else "tracked sources"
                return {"headline": f"Source scan incomplete: {label}.", "bullets": [], "editor": "rules", "source_note": source_note}
            return {"headline": "Quiet day: no official changes detected.", "bullets": [], "editor": "rules"}
        items = [
            {"agent": agent_names[e["agent"]], "category": e.get("category"), "headline": e.get("headline"), "takeaway": e.get("takeaway")}
            for e in entries[:30]
        ]
        for p in pricing_changes:
            item = {"agent": agent_names[p["agent"]], "category": "pricing", "added": p["added"][:8], "removed": p["removed"][:8]}
            if p.get("kind"):
                item.update(change=p["kind"], figures_added=p.get("figures_added") or [], figures_removed=p.get("figures_removed") or [])
            items.append(item)
        system = (
            "You write the Agent-Ticker daily brief for vibe coders. Return JSON {\"headline\": max 90 chars, "
            "\"bullets\": 3 to 5 strings, each max 180 chars, starting with the agent name}. Lead with price "
            "and model changes, then the most useful features. Pricing-watch input is a diff of lines from a pricing "
            "page, not proof of a price or plan change; never say prices, plans or limits changed unless the lines "
            "explicitly show that change. A pricing item with change 'text' changed only other wording: call it a text "
            "change on the pricing page, never a price, plan or limit change, and never lead with it. A pricing item "
            "with change 'price' has price or plan figures that are new to the page (figures_added) or gone from it "
            "(figures_removed); name those figures. No hype, no invented facts."
        )
        parsed = self._json(self.chat(system, f"Date: {day}\n" + json.dumps(items, ensure_ascii=False), 700))
        if isinstance(parsed, dict) and isinstance(parsed.get("headline"), str) and isinstance(parsed.get("bullets"), list):
            bullets = [clip(b, 220) for b in parsed["bullets"] if isinstance(b, str)][:5]
            if parsed["headline"].strip() and bullets:
                out = {"headline": clip(parsed["headline"], 120), "bullets": bullets, "editor": "ai"}
                if source_note:
                    out["source_note"] = source_note
                return out
        order = {"pricing": 0, "model": 1, "deprecation": 2, "feature": 3, "fix": 4}
        ranked = sorted(entries, key=lambda e: order.get(e.get("category"), 5))
        bullets, text_bullets = [], []
        for p in pricing_changes:
            name = agent_names[p["agent"]]
            change = explicit_price_change(p["added"], p["removed"])
            if change:
                plan, old_price, new_price = change
                bullets.append(f"{name}: {plan} price changed from {old_price} to {new_price}.")
            elif p.get("kind") == "price":
                bullets.append(f"{name}: price or plan figures changed on the pricing page ({figure_summary(p)}).")
            elif p.get("kind") == "text":
                text_bullets.append(f"{name}: pricing page text changed; no price or plan figure changed.")
            else:
                bullets.append(f"{name}: pricing page text changed; no price or plan change is confirmed.")
        bullets += [f"{agent_names[e['agent']]}: {e.get('headline') or e['title']}" for e in ranked] + text_bullets
        agents = sorted({agent_names[e["agent"]] for e in entries} | {agent_names[p["agent"]] for p in pricing_changes})
        n = len(entries) + len(pricing_changes)
        out = {"headline": f"{n} change{'s' if n != 1 else ''} across {', '.join(agents)}", "bullets": bullets[:5], "editor": "rules"}
        if source_note:
            out["source_note"] = source_note
        return out

    def pricing_note(self, agent_name, added, removed, retry=True, kind=None, figures_added=(), figures_removed=()):
        """Return {'headline','takeaway','editor'} saying what changed on a pricing page.

        kind is Price watch's classification: 'price' when a price or plan figure is new to the page or gone
        from it, 'text' when only other wording changed; None for changes recorded before the split.
        """
        if kind == "text":
            rule = ("Price watch found no price or plan figure added to or removed from the page: only other text "
                    "changed. Say the pricing page text changed; never say a price, plan or limit changed.")
        elif kind == "price":
            rule = ("Price watch found price or plan figures that are new to the page (figures_added) or no longer "
                    "on it (figures_removed). Say which figures changed; name a plan only when the lines show it.")
        else:
            rule = ("Never infer a price, plan or limit change from a line appearing or disappearing; say that pricing "
                    "page text changed and no price or plan change is confirmed unless the lines explicitly show the same plan, "
                    "price or limit changing.")
        system = (
            "Lines were added to and removed from an official pricing page since yesterday. Return JSON "
            "{\"headline\": max 80 chars saying what changed, starting with the product name, \"takeaway\": max 170 chars "
            "on what it means for someone paying for it}. These lines are fragments without their surrounding page "
            "context. " + rule + " Facts only from the lines."
        )
        payload = {"product": agent_name, "added": added[:8], "removed": removed[:8]}
        if kind == "price":
            payload.update(figures_added=list(figures_added)[:12], figures_removed=list(figures_removed)[:12])
        user = json.dumps(payload, ensure_ascii=False)
        parsed = self._json(self.chat(system, user, 400, retry=retry))
        if isinstance(parsed, dict) and all(isinstance(parsed.get(k), str) and parsed[k].strip() for k in ("headline", "takeaway")):
            return {"headline": clip(parsed["headline"], 100), "takeaway": clip(parsed["takeaway"], 220), "editor": "ai"}
        headline = f"{agent_name} pricing page text changed"
        parts = ([f"Lines added: {'; '.join(added[:4])}."] if added else []) + ([f"Lines removed: {'; '.join(removed[:3])}."] if removed else [])
        caveat = "This is a page-text diff, not a confirmed price or plan change."
        if kind == "text":
            caveat = "Text change only: no price or plan figure was added to or removed from the page."
        elif kind == "price":
            headline = f"{agent_name} pricing page: price or plan figures changed"
            change = explicit_price_change(added, removed)
            caveat = (f"{change[0]} price changed from {change[1]} to {change[2]}." if change
                      else f"Price or plan figures changed: {figure_summary({'figures_added': figures_added, 'figures_removed': figures_removed})}.")
        return {"headline": headline, "takeaway": clip(" ".join([caveat] + parts), 220), "editor": "pricing-watch"}

    def summarize_pricing(self, agent_name, text):
        """Extract current plans as [{'plan','price','note'}] from a pricing page snapshot."""
        return self.summarize_pricing_pages({agent_name: text}).get(agent_name)

    def summarize_pricing_pages(self, pages):
        """Extract current plans for several pricing pages ({product: text}) in one request: {product: plans or None}."""
        if not pages:
            return {}
        system = (
            "Extract the current paid and free plans from each product's pricing page text. Return JSON "
            "{\"products\":[{\"product\":name exactly as given,\"plans\":[{\"plan\":name,\"price\":as written e.g. '$20/month' "
            "or 'Contact sales',\"note\":max 90 chars}]}]}. Per product at most 6 plans; for API price tables give the "
            "flagship model rows instead. Keep the products apart. Only facts from that product's own text."
        )
        user = "\n\n".join(f"=== {name} pricing page:\n{clip(text, 6000)}" for name, text in pages.items())
        parsed = self._json(self.chat(system, user, 700 * len(pages)))
        found = {}
        if isinstance(parsed, dict) and isinstance(parsed.get("products"), list):
            found = {str(p.get("product")): p.get("plans") for p in parsed["products"] if isinstance(p, dict)}
        out = {}
        for name in pages:
            plans = found.get(name)
            out[name] = [
                {"plan": clip(str(p.get("plan", "")), 60), "price": clip(str(p.get("price", "")), 60), "note": clip(str(p.get("note", "")), 110)}
                for p in plans[:6]
                if isinstance(p, dict)
            ] if isinstance(plans, list) else None
        return out
