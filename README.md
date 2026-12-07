# Agent-Ticker

What changed today at **Devin, Claude Code, Codex, Cursor, Gemini and Grok**: features, models and pricing, in one daily briefing for vibe coders.

Live: https://agent-ticker.one/

## How it runs itself

A morning Devin automation owned by the Chief of Staff starts the daily workflow after the 08:00 UTC Gemini quota reset with its once-per-day gate enabled. This independent trigger does not depend on GitHub's scheduler. A fence of off-peak GitHub Actions cron slots (`.github/workflows/daily.yml`, starting at 08:17 UTC) remains as the fallback, and after the quota reset a push to `main` can also perform the first missing collection of the day. Whichever trigger comes first collects; later pushes, manual gated starts and schedule slots rebuild without collecting and can retry the newsletter or deployment. Before the reset, automatic triggers only rebuild so they never spend the wrong quota day:

1. **Collect** official sources only: release notes, RSS feeds, GitHub releases via the REST API and pricing pages (see `ticker/sources.py`). Every page fetch checks the site's robots.txt first.
2. **Dedupe** against everything seen before (`data/entries.json`, `data/seen.json`).
3. **Edit** with an LLM (Google Gemini free tier by default, or any OpenAI-compatible API): category, headline, one-line takeaway, and the daily brief. Changelog items go 16 per request and all pricing pages that need their plans read go in one request, so a normal day needs about 6 requests. Without a token or on quota errors it falls back to rules, so the ticker never stalls.
4. **Watch pricing**: normalized snapshots in `data/pricing/` are diffed daily; price lines that move become a pricing item, written up by the AI editor. When the page cleanup changes, `NORMALIZE_VERSION` in `ticker/pricing.py` is bumped so snapshots are re-based without an alert.
5. **Publish** a static site, RSS (`feed.xml`) and JSON (`data.json`) to GitHub Pages, and commit the data back.

Every run is logged on the site's *How it runs* page with its trigger, plus a warning when a source returns 0 items or less than half of the previous run.

## Configuration

| Name | Kind | Default |
| --- | --- | --- |
| `AI_TOKEN` | secret | a Gemini API key (free tier); unset: rule-based editing only |
| `AI_BASE_URL` | variable | `https://generativelanguage.googleapis.com/v1beta/openai` (any OpenAI-compatible endpoint, e.g. `https://api.openai.com/v1`) |
| `AI_MODEL` | variable | `gemini-4-hydrogen` (e.g. `gpt-4.1-mini` for OpenAI) |

Rule-based editing is the fallback whenever the AI is missing or fails.
| `AI_MAX_CALLS` | env | `12` requests per run, retries included (Gemini free tier allows 20 requests a day) |
| `AI_BACKLOG_CALLS` | env | `2` requests per run: AI re-edits up to 32 older rule-written items (16 per request), only on a run without AI errors and without retries |
| `BREVO_API_KEY` | secret | sends the stored daily brief as one Brevo email campaign per UTC day; unset or unavailable: newsletter step skips/logs without failing the run |
| `BREVO_LIST_ID` / `BREVO_LIST_NAME` | variable | optional contact-list override; otherwise the sender discovers the Agent-Ticker list through the API and pins it in `data/newsletter.json` |
| `BREVO_SENDER_ID` / `BREVO_SENDER_EMAIL` | variable | optional sender override; otherwise the first active Brevo sender is used, falling back to the repository owner's public account email when the restricted key cannot read senders |
| `BREVO_SIGNUP_URL` | variable | optional public signup-form link overriding `signup_url` in `data/newsletter.json`; while neither is set the newsletter signup slot is not rendered |
| `SPONSOR_PRICE_LABEL` / `SPONSOR_PAYMENT_URL` | variable | optional price label and checkout link for sponsoring one day; without both, the sponsor page asks visitors to open an issue instead |

`data/legal.md` controls publication of `legal.html` and the legal links in the site and newsletter footers. The unapproved operator-review text is kept as `data/legal.draft.md`; copy it to `data/legal.md` only after Chris approves the imprint and privacy text.

Manual newsletter runs use the `Daily ticker` workflow's `brevo_action` input: `send-only` rebuilds from stored data and sends today's brief without collection or Gemini calls, `verify-only` prints the campaign status and recipient count from the Brevo API, and `list-status` prints only the discovered list's subscriber counts (never contact addresses). A manual full run normally may force a fresh collection; the independent morning trigger passes `skip_if_ran_today=true` so it collects only when no post-reset collection exists yet. Its one GitHub CLI call is:

```
gh workflow run daily.yml --repo helgobert8-sketch/agent-ticker --ref main -f brevo_action=full -f skip_if_ran_today=true
```

## Local run

The **Subscription map** starts from the checked baseline in `data/subscription_map_baseline_2026-11-25.json`. Each daily run fetches the primary official sources using the ticker's robots-aware fetcher and stores normalized text fingerprints and ticker matches in `data/subscription_map_monitor.json`. This uses no AI. The first successful scan is a fingerprint baseline, not a fact-check. After verifying a cell, update its editorial check date. For a same-day review, acknowledge the exact source `hash` in the cell's `reviewed_source_hash` and the reviewed ticker item's `id` in `reviewed_update_id`; do not clear monitor history. A later different fingerprint or item still flags the cell.

The map covers six products, with current Grok/Cursor bundles selected once under Grok / X and existing standalone Cursor plans listed separately. It distinguishes local coding, hosted coding, cloud schedules, event triggers and ongoing agents. Named-model allowances are buying terms, not interchangeable cross-vendor capabilities. Every unselected plan is compared, including when selected coverage is confirmed or conditional. The comparison is complete on the page; the optional 250-word explanation prompt uses these facts to highlight underused entitlements, compare an unselected offer and suggest a concrete next move, not outsource the research. Markdown and JSON retain dated evidence. The stack check runs in the browser and does not save or transmit selections.

```
python -m ticker.run --data-dir data --out-dir public
python -m unittest discover -s tests
```

No dependencies beyond the Python 3.10+ standard library.

### Offline build

Build only from checked-in data, without fetching sources, calling AI or sending email:

```
python -m ticker.run --build-only --data-dir data --out-dir public
python -m http.server 8000 --directory public
```

The chosen bold control-room design is used for local and published builds.
The local build does not change stored data. Push-triggered runs use the same
once-per-day gate: before the 08:00 UTC reset or after today's collection they
only publish the stored data; the first post-reset push can collect and send.

Not affiliated with Cognition, Anthropic, OpenAI, Anysphere, Google or xAI; every item links to its official source.
