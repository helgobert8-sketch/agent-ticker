import json
import re
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from ticker import ai, pricing, run, site, sources, subscription_page, subscriptions, util

UNCHANGED_SINCE_2026_11_29 = {
    ("always_on_agent", "chatgpt"), ("always_on_agent", "cursor"), ("always_on_agent", "gemini"), ("billing_model", "chatgpt"),
    ("billing_model", "devin"), ("billing_model", "gemini"), ("cloud_coding_agent", "devin"), ("cloud_coding_agent", "gemini"),
    ("event_triggered_agent", "cursor"), ("event_triggered_agent", "gemini"), ("persistent_agent", "chatgpt"), ("persistent_agent", "gemini"),
    ("price_plans", "chatgpt"), ("price_plans", "gemini"), ("price_plans", "grok"), ("top_model_access", "claude"),
    ("top_model_access", "devin"), ("top_model_access", "gemini"), ("usage_limits", "claude"), ("usage_limits", "devin"),
}

RELEASED_2026_11_30 = {("always_on_agent", "claude"), ("always_on_agent", "devin"), ("bot_teams", "chatgpt"), ("bot_teams", "devin"), ("event_triggered_agent", "claude"), ("event_triggered_agent", "devin")}

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-11-30"


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.data.mkdir()
        self.out = Path(tmp.name) / "site"
        shutil.copy(ROOT / "data" / subscriptions.BASELINE, self.data)

    def test_editorial_review_acknowledges_only_the_exact_source_and_update(self):
        cell = {"checked": "2026-11-29", "status": "verified", "value": "Scheduled work is included.",
                "source_url": "https://example.org/official", "reviewed_source_hash": "reviewed-hash", "reviewed_update_id": "reviewed-item"}
        source = {"changed": "2026-11-29", "hash": "reviewed-hash"}
        update = {"date": "2026-11-29", "id": "reviewed-item", "published": "2026-11-29", "title": "Scheduled work"}
        render = lambda: subscription_page.cell_html("claude", cell, source, update, {}, {})
        self.assertIn('data-verified="true"', render())
        self.assertNotIn("Source changed, check", render())
        self.assertNotIn("New update, check", render())
        source["hash"] = "new-source-content"
        self.assertIn("Source changed, check", render())
        self.assertIn('data-verified="false"', render())
        source["hash"] = "reviewed-hash"
        update["id"] = "new-update"
        self.assertIn("New update, check", render())

    def test_price_watch_shows_only_sourced_grok_subscription_prices(self):
        baseline, _ = subscriptions.load(self.data)
        cell = baseline["rows"]["price_plans"]["grok"]
        html = site.subscription_prices_html("grok", baseline, {})
        for tier in baseline["meta"]["tiers"]["grok"]["current"]:
            self.assertIn(tier, html)
        self.assertIn("USD $8/month or $80/year", html)
        self.assertIn("No published price", html)
        self.assertIn("US web list price", html)
        self.assertIn(cell["source_url"], html)
        self.assertNotIn("recheck these prices", html)
        self.assertEqual(site.subscription_prices_html("claude-code", baseline, {}), "")
        changed = {"sources": {cell["source_url"]: {"changed": "2026-12-02", "hash": "new"}}}
        self.assertIn("recheck these prices", site.subscription_prices_html("grok", baseline, changed))

    def test_watch_dedupes_primary_urls_and_preserves_the_baseline(self):
        baseline_path = self.data / subscriptions.BASELINE
        baseline_bytes = baseline_path.read_bytes()
        baseline, _ = subscriptions.load(self.data)
        self.assertEqual(len(baseline["rows"]), 10)
        self.assertTrue(all(len(row) == 6 for row in baseline["rows"].values()))
        url = baseline["rows"]["price_plans"]["claude"]["source_url"]
        self.assertEqual(url, baseline["rows"]["coding_agent"]["claude"]["source_url"])

        with patch.object(subscriptions, "fetch", return_value="<p>Official plan</p>") as fetch:
            initial = subscriptions.refresh(self.data, [], DAY)
        self.assertLess(initial["source_pages"], 60)
        self.assertEqual(fetch.call_count, initial["source_pages"])
        self.assertEqual([call.args[0] for call in fetch.call_args_list].count(url), 1)
        _, first = subscriptions.load(self.data)
        self.assertNotIn("changed", first["sources"][url])
        self.assertEqual(len(first["sources"][url]["hash"]), 64)

        def fetch_page(target, **kwargs):
            if target == url:
                return "<p>Updated official plan</p>"
            if "10291617" in target:
                raise util.RobotsDisallowed("fixture")
            return "<p>Official plan</p><script>Noise</script>"

        with patch.object(subscriptions, "fetch", side_effect=fetch_page):
            for day in ("2026-12-01", "2026-12-02"):
                self.assertEqual(subscriptions.refresh(self.data, [], day)["failed"], 1)
        _, later = subscriptions.load(self.data)
        self.assertEqual(later["sources"][url]["changed"], "2026-12-01")
        self.assertEqual(later["sources"][url]["checked"], "2026-12-02")
        unavailable = baseline["rows"]["always_on_agent"]["chatgpt"]["source_url"]
        self.assertIn("RobotsDisallowed", later["sources"][unavailable]["error"])
        self.assertEqual(first["sources"][unavailable]["hash"], later["sources"][unavailable]["hash"])
        self.assertEqual(baseline_path.read_bytes(), baseline_bytes)
        site.build(self.data, self.out)
        page = (self.out / "subscriptions.html").read_text()
        self.assertEqual(page.count("Source changed, check"), sum(cell["source_url"] == url for row in baseline["rows"].values() for cell in row.values()))
        self.assertEqual(page.count("Source scan unavailable"), sum(cell["source_url"] == unavailable for row in baseline["rows"].values() for cell in row.values()))
        self.assertIn("data-scan-error=", page)


    def test_source_fetch_is_retried_once_before_being_reported_unavailable(self):
        with patch.object(subscriptions, "fetch", side_effect=TimeoutError("slow")) as fetch:
            result = subscriptions.refresh(self.data, [], DAY)
        self.assertEqual(result["failed"], result["source_pages"])
        self.assertEqual(fetch.call_count, result["source_pages"] * 2)
        _, state = subscriptions.load(self.data)
        first = next(iter(state["sources"].values()))
        self.assertIn("after 2 attempts", first["error"])
        self.assertIn("TimeoutError", first["error"])

    def test_source_line_hashes_are_short(self):
        self.assertEqual(subscriptions.line_hashes("one\ntwo"), [subscriptions.hashlib.sha256(b"one").hexdigest()[:16], subscriptions.hashlib.sha256(b"two").hexdigest()[:16]])


    def test_source_normalization_prefers_article_content_and_drops_page_chrome(self):
        raw = """<html><body><nav>Notification: very high wait times</nav><article><h1>Plan facts</h1><p>Included in Pro</p></article><footer>Cookie preferences</footer></body></html>"""
        text = subscriptions.normalize_source(raw)
        self.assertIn("Plan facts", text)
        self.assertIn("Included in Pro", text)
        self.assertNotIn("high wait times", text)
        self.assertNotIn("Cookie preferences", text)
        self.assertIn("high wait times", pricing.normalize(raw))


    def test_relative_update_lines_do_not_flag_source_changes(self):
        with patch.object(subscriptions, "fetch", return_value="Plan facts\nUpdated: 5 days ago"):
            subscriptions.refresh(self.data, [], DAY)
        with patch.object(subscriptions, "fetch", return_value="Plan facts\nUpdated: 6 days ago"):
            subscriptions.refresh(self.data, [], "2026-11-27")
        _, state = subscriptions.load(self.data)
        self.assertTrue(all("changed" not in source for source in state["sources"].values()))

        with patch.object(subscriptions, "fetch", return_value="Plan facts\nNow includes hourly scheduled tasks"):
            subscriptions.refresh(self.data, [], "2026-11-28")
        _, state = subscriptions.load(self.data)
        self.assertTrue(all(source.get("changed") == "2026-11-28" for source in state["sources"].values()))
        self.assertIn("Now includes hourly scheduled tasks", next(iter(state["sources"].values()))["changed_lines"])

    def test_source_changed_flag_links_source_and_holds_clean_new_lines(self):
        self.assertEqual(subscriptions.display_line("- Incident.io"), "Incident.io")
        self.assertEqual(subscriptions.display_line("-"), "")
        self.assertEqual(subscriptions.display_line(subscriptions.display_line("- -15 % off")), "-15 % off")
        self.assertTrue(subscriptions.display_line("word " * 40).endswith("…"))
        baseline, _ = subscriptions.load(self.data)
        url = baseline["rows"]["always_on_agent"]["devin"]["source_url"]
        monitor = {"sources": {url: {
            "hash": "h", "checked": "2026-11-30", "changed": "2026-11-30",
            "changed_lines": ["-", "- A new trigger", "x" * 155 + " cut here"],
        }}}
        (self.data / subscriptions.MONITOR).write_text(json.dumps(monitor))
        site.build(self.data, self.out)
        page = (self.out / "subscriptions.html").read_text()
        flag = page[page.index('<div class="map-flag map-flag-source">'):]
        flag = flag[:flag.index("</div>")]
        self.assertIn(f'<a href="{url}"', flag)
        self.assertIn("<summary>New source lines</summary>", flag)
        self.assertIn("<li>A new trigger</li>", flag)
        self.assertIn("…</li>", flag)
        self.assertNotIn("<li>-", flag)

    def test_source_watch_version_rebase_keeps_open_change_flags(self):
        baseline, _ = subscriptions.load(self.data)
        url = baseline["rows"]["price_plans"]["claude"]["source_url"]
        monitor = {"sources": {url: {
            "hash": "old-hash", "checked": "2026-11-27", "version": 0,
            "changed": "2026-11-27", "changed_lines": ["open line"],
        }}}
        (self.data / subscriptions.MONITOR).write_text(json.dumps(monitor))

        with patch.object(subscriptions, "fetch", return_value="Plan facts"):
            subscriptions.refresh(self.data, [], "2026-11-28")

        _, state = subscriptions.load(self.data)
        source = state["sources"][url]
        self.assertEqual(source["changed"], "2026-11-27")
        self.assertEqual(source["changed_lines"], ["open line"])
        self.assertEqual(source["version"], subscriptions.SOURCE_WATCH_VERSION)

    def test_source_watch_ignores_page_navigation(self):
        page = "<nav>{}</nav><main><nav>On this page</nav><p>Plan facts</p></main><nav>Footer</nav>"
        self.assertEqual(subscriptions.normalize_source(page.format("Databricks")), "Plan facts")
        self.assertEqual(subscriptions.normalize_source(page.format("Databricks<li>Incident.io</li>")), "Plan facts")
        self.assertEqual(subscriptions.normalize_source("<div><nav>Menu</nav><p>Plan facts</p></div>"), "Plan facts")


    def test_chatgpt_schedules_have_dated_limits_without_inheriting_dots_region(self):
        baseline, _ = subscriptions.load(self.data)
        cell = baseline["rows"]["always_on_agent"]["chatgpt"]
        self.assertIn("10291617", cell["source_url"])
        self.assertEqual(cell["tier_status"]["Go"], "verified")
        for tier, count in (("Go",3),("Plus",5),("Pro 100",15)):
            self.assertIn(f"{count} active scheduled tasks",cell["tier_values"][tier])
        self.assertIsNone(cell["eu_note"])
        self.assertEqual(cell["checked"], "2026-11-29")
        dots = baseline["rows"]["persistent_agent"]["chatgpt"]
        self.assertIn("EU account access has nevertheless been reported", dots["eu_note"])
        self.assertEqual(dots["tier_status"]["Pro 100"], "conditional")

    def test_daily_pipeline_links_a_new_item_to_its_cell_only(self):
        linked = sources.entry("claude-code", "Scheduled tasks", "Set up your work.", "https://example.org/claude", DAY, "fixture")
        cursor = sources.entry("cursor", "Scheduled tasks", "A sixth tracked product.", "https://example.org/cursor", DAY, "fixture")
        unrelated = sources.entry("claude-code", "Shell bug", "Fixed a crash.", "https://example.org/other", DAY, "fixture")
        with patch.object(sources, "collect", side_effect=[[linked, unrelated], [cursor], [], []]), \
             patch.object(pricing, "fetch", return_value="Pro $20"), \
             patch.object(subscriptions, "fetch", return_value="Official plan"), \
             patch.object(run, "today", return_value=DAY):
            for expected in (2, 0):
                log = run.run(self.data, self.out, agents=["claude-code", "cursor"], editor=ai.Editor(token=""))
                self.assertEqual(log["subscription_map"]["ticker_matches"], expected)
                self.assertEqual(log["ai_calls"], 0)

        page = (self.out / "subscriptions.html").read_text()
        ticker_day = (self.out / f"day-{DAY}.html").read_text()
        self.assertEqual(page.count('class="map-cell"'), 60)
        self.assertEqual(page.count("New update, check"), 2)
        self.assertIn(f'href="day-{DAY}.html#item-{linked["id"]}"', page)
        self.assertIn(f'id="item-{linked["id"]}"', ticker_day)
        self.assertIn('href="subscriptions.html"', ticker_day)
        self.assertIn('data-vendor="claude" data-status="verified" data-verified="false"', page)
        self.assertIn(f'data-review-date="{DAY}"', page)
        self.assertIn('data-baseline-checked="2026-11-30"', (self.out / "stack-check.html").read_text())
        self.assertIn('Cloud scheduled tasks run unattended', page)
        for url in ("https://help.openai.com/en/articles/9793128-about-chatgpt-pro-tiers",
                    "https://openai.com/index/introducing-chatgpt-go/"):
            self.assertIn(f'data-map-source href="{url}"', page)

    def test_baseline_grok_evidence_is_scoped_to_the_checked_tiers(self):
        baseline, _ = subscriptions.load(self.data)
        tiers = baseline["meta"]["tiers"]["grok"]
        for row in ("top_model_access", "coding_agent"):
            status = baseline["rows"][row]["grok"]["status"]
            evidence = subscription_page.tier_evidence(row, "grok", status, tiers, baseline["rows"][row]["grok"])
            self.assertTrue(all(evidence[tier] == "not checked" for tier in tiers["legacy"]))
            self.assertEqual(evidence["The X Subscription Premium"], "verified")
        status = baseline["rows"]["always_on_agent"]["grok"]["status"]
        evidence = subscription_page.tier_evidence("always_on_agent", "grok", status, tiers, baseline["rows"]["always_on_agent"]["grok"])
        self.assertEqual(evidence["SuperGrok Lite"], "not checked")
        self.assertEqual(evidence["SuperGrok Heavy"], "verified")
        self.assertEqual(evidence["X Premium+"], "verified")
        self.assertIn("account link", baseline["rows"]["persistent_agent"]["grok"]["tier_values"]["X Premium+"])

    def test_baseline_top_model_access_is_tier_scoped_from_official_entitlements(self):
        baseline, _ = subscriptions.load(self.data)
        row = baseline["rows"]["top_model_access"]
        claude = subscription_page.tier_evidence("top_model_access", "claude", row["claude"]["status"], baseline["meta"]["tiers"]["claude"], row["claude"])
        gemini = subscription_page.tier_evidence("top_model_access", "gemini", row["gemini"]["status"], baseline["meta"]["tiers"]["gemini"], row["gemini"])
        chatgpt = subscription_page.tier_evidence("top_model_access", "chatgpt", row["chatgpt"]["status"], baseline["meta"]["tiers"]["chatgpt"], row["chatgpt"])
        values = subscription_page.tier_values("claude", row["claude"], baseline["meta"]["tiers"]["claude"])
        self.assertEqual(claude["Claude Pro"], "verified")
        self.assertIn("require usage credits", values["Claude Pro"])
        self.assertEqual(claude["Claude Max (formerly Max 5×)"], "verified")
        self.assertEqual(gemini["Google AI Plus"], "verified")
        self.assertEqual(gemini["Google AI Pro"], "verified")
        self.assertEqual(chatgpt["ChatGPT Go"], "verified")
        self.assertEqual(chatgpt["ChatGPT Plus"], "conditional")
        self.assertEqual(chatgpt["ChatGPT Pro 100"], "verified")
        self.assertEqual(subscription_page.ROW_KINDS["top_model_access"],"terms")

    def test_local_codex_is_included_without_promoting_its_cloud_caveats(self):
        baseline, _ = subscriptions.load(self.data)
        tiers = baseline["meta"]["tiers"]["chatgpt"]
        cell = baseline["rows"]["coding_agent"]["chatgpt"]
        evidence = subscription_page.tier_evidence("coding_agent", "chatgpt", cell["status"], tiers, cell)
        values = subscription_page.tier_values("chatgpt", cell, tiers)
        self.assertEqual(evidence["ChatGPT Go"], "verified")
        self.assertEqual(evidence["ChatGPT Plus"], "verified")
        self.assertEqual(evidence["ChatGPT Pro 500"], "verified")
        cloud = baseline["rows"]["cloud_coding_agent"]["chatgpt"]
        self.assertEqual(cloud["tier_status"]["Go"],"not included")
        self.assertEqual(cloud["tier_status"]["Plus"],"conditional")
        self.assertIn("rollout and workspace",cloud["tier_values"]["Plus"])
        for tier in ("Pro 100", "Pro 200", "Pro 500"):
            self.assertEqual(cloud["tier_status"][tier],"conditional")
            self.assertIn("rollout and workspace",cloud["tier_values"][tier])
        self.assertEqual(cell["checked"], "2026-12-01")

    def test_every_cell_has_dated_tier_level_evidence_and_cursor_is_not_a_second_bundle(self):
        baseline,_ = subscriptions.load(self.data)
        self.assertEqual(baseline["meta"]["vendors"],list(subscription_page.VENDORS))
        for row,cells in baseline["rows"].items():
            for vendor,cell in cells.items():
                names = set(subscription_page.tier_names(baseline["meta"]["tiers"][vendor]))
                self.assertEqual(set(cell["tier_status"]),names,(row,vendor))
                self.assertEqual(set(cell["tier_values"]),names,(row,vendor))
                expected = "2026-11-29" if (row, vendor) in UNCHANGED_SINCE_2026_11_29 else "2026-11-30" if (row, vendor) in RELEASED_2026_11_30 else "2026-12-01"
                self.assertEqual(cell["checked"],expected,(row,vendor))
                self.assertTrue(cell["source_url"].startswith("https://"))
                self.assertTrue(all(cell["tier_values"].values()))
        self.assertEqual(set(baseline["meta"]["tiers"]["cursor"]),{"legacy"})
        self.assertIn("select it once",baseline["meta"]["scope"])
        self.assertEqual(baseline["meta"]["status_counts"],Counter(cell["status"] for cells in baseline["rows"].values() for cell in cells.values()))
        start=baseline["rows"]["always_on_agent"]["cursor"]
        self.assertEqual(start["tier_status"]["Start (India only)"],"not checked")
        self.assertIn("Projects",start["tier_values"]["Start (India only)"])

    @unittest.skipUnless(shutil.which("node"), "Node exercises the rendered comparison data")
    def test_rendered_plan_stacks_and_sparse_go_comparisons(self):
        class Data(HTMLParser):
            def __init__(self):
                super().__init__(); self.rows=[]; self.plans=[]
            def handle_starttag(self,tag,attributes):
                a=dict(attributes)
                if 'data-plan' in a:
                    self.plans.append({'name':a['value'],'vendor':a['data-vendor'],'legacy':a.get('data-legacy')=='true'})
                if tag=='section' and a.get('class')=='map-row':
                    self.rows.append({'id':a['id'],'label':a['data-label'],'kind':a['data-kind'],'cells':{}})
                if tag=='article' and a.get('class')=='map-cell':
                    self.cell = self.rows[-1]['cells'][a['data-vendor']] = {
                        'tiers':json.loads(a['data-tier-evidence']),'details':json.loads(a['data-tier-values']),
                        'status':a['data-status'],'verified':a['data-verified']=='true',
                        'reviewDate':a['data-review-date'],'value':a['data-value'],
                        'euNote':a['data-eu-note'],'note':a.get('data-note',''),'sources':[],
                    }
                if tag=='a' and 'data-map-source' in a:
                    self.cell['sources'].append(a['href'])
        baseline,_=subscriptions.load(self.data)
        parsed=Data(); parsed.feed(subscription_page.render(baseline,{},stack_check=True))
        script="""
const assert=require('node:assert/strict');
const compare=require('./static/subscriptions.js');
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const selected=new Set(['Claude Max (formerly Max 5×)','ChatGPT Pro 100','X Premium+','Devin Max']);
const plans=input.plans.map(p=>({...p,selected:selected.has(p.name)}));
assert.equal(plans.filter(p=>p.selected).length,4);
const result=compare(input.rows,plans,new Set());
assert.equal(result.capabilityCount,6);
assert.ok(compare.customerSnapshot(result,new Set()).every(r=>r.state==='Confirmed'));
const resident=compare.customerSnapshot(result,new Set()).find(r=>r.rowId==='persistent_agent');
assert.deepEqual(resident.confirmedIn.slice().sort(),['Devin Max','X Premium+']);
const residentFacts=[...resident.conditionalFacts,...resident.unconfirmedFacts];
assert.match(residentFacts.find(f=>f.plan.startsWith('Claude Max')).detail,/public beta rolls out gradually/);
assert.match(resident.conditionalFacts.find(f=>f.plan==='ChatGPT Pro 100').euNote,/EEA.*EU.*reported/);
assert.ok(resident.conditionalFacts.find(f=>f.plan==='ChatGPT Pro 100').sources.some(url=>url.startsWith('https://help.openai.com/')));
assert.equal(result.alternatives.length,plans.length-4);
const google=result.alternatives.filter(p=>p.vendor==='gemini');
assert.equal(google.length,4);
assert.ok(google.every(p=>p.checks.length===6&&p.terms.length===4));
assert.ok(google.every(p=>p.checks.every(c=>c.relationship!=='adds')));
assert.ok(google.find(p=>p.plan==='Google AI Pro').terms.some(t=>t.value.includes('Carbon')));
const data=JSON.parse(compare.agentExport(input.rows,plans,new Set(),'json'));
assert.equal(data.unselectedPlans.length,plans.length-4);
assert.equal(data.unselectedEvidence.length,10);
assert.match(data.prompt,/Which plan changes that/);
assert.deepEqual(data.opportunities,[]);
assert.match(data.prompt,/Never transfer current X bundle rights/);
const small=plans.map(p=>({...p,selected:['ChatGPT Plus','Google AI Ultra 20×'].includes(p.name)}));
const smallResult=compare(input.rows,small,new Set());
const needs=compare.missingFirst(smallResult,new Set());
assert.equal(needs[0].rowId,'bot_teams');
assert.equal(needs[0].missing,false);
assert.ok(needs[0].selected.every(p=>p.status==='not checked'));
assert.deepEqual(needs[0].options.map(p=>p.plan),['The X Subscription Premium','The X Subscription Super','The X Subscription Ultra','Devin Max']);
assert.ok(needs[0].options.every(p=>p.detail&&p.sources.length>=2));
assert.match(needs[0].options.find(p=>p.plan==='Devin Max').detail,/quota.*on-demand/);
assert.match(smallResult.alternatives.find(p=>p.plan==='Devin Max').checks.find(c=>c.rowId==='bot_teams').value,/quota.*on-demand/);
assert.match(compare.customerSnapshot(result,new Set()).find(r=>r.rowId==='bot_teams').confirmedFacts.find(f=>f.plan==='X Premium+').detail,/Link.*legacy subscription/);
assert.equal(smallResult.alternatives.find(p=>p.plan==='Devin Max').checks.find(c=>c.rowId==='bot_teams').relationship,'confirmed alternative');
const smallJSON=JSON.parse(compare.agentExport(input.rows,small,new Set(),'json'));
assert.equal(smallJSON.opportunities[0].rowId,'bot_teams');
const smallMD=compare.agentExport(input.rows,small,new Set(),'markdown');
assert.ok(smallMD.indexOf('### Reusable Bot teams: not established')<smallMD.indexOf('## My stack at a glance'));
assert.match(smallMD.slice(smallMD.indexOf('## Missing first:'),smallMD.indexOf('## My stack at a glance')),/quota.*on-demand/);
assert.ok(smallMD.includes('https://docs.x.ai/grok-bot/faq'));
assert.ok(smallMD.includes('https://docs.devin.ai/work-with-devin/bots'));
const proOnly=plans.map(p=>({...p,selected:p.name==='ChatGPT Pro 100'}));
const proResult=compare(input.rows,proOnly,new Set());
const proSnapshot=compare.customerSnapshot(proResult,new Set());
assert.match(compare.nextStep(proResult,new Set()),/Compare The X Subscription \(Premium, Super, Ultra\) or Devin Max for documented coverage\./);
assert.match(compare.summaryText(1,proResult),/2 confirmed · 3 with conditions · 1 open · 0 not included/);
assert.deepEqual(compare.missingFirst(proResult,new Set()).map(r=>r.rowId),['bot_teams']);
for(const rowId of ['cloud_coding_agent','event_triggered_agent','persistent_agent']) {
  const benefit=proSnapshot.find(r=>r.rowId===rowId);
  assert.equal(benefit.state,'Included with conditions');
  assert.deepEqual(benefit.includedWithConditionsIn,['ChatGPT Pro 100']);
  assert.deepEqual(benefit.unconfirmedFacts,[]);
}
const proJSON=JSON.parse(compare.agentExport(input.rows,proOnly,new Set(),'json'));
assert.deepEqual(proJSON.opportunities.map(r=>r.rowId),['bot_teams']);
assert.deepEqual(proJSON.opportunities[0].options.map(p=>p.plan),['The X Subscription Premium','The X Subscription Super','The X Subscription Ultra','Devin Max']);
const sparse=plans.map(p=>({...p,selected:p.name==='ChatGPT Go'}));
const go=compare(input.rows,sparse,new Set());
const eventOptions=compare.missingFirst(go,new Set()).find(r=>r.rowId==='event_triggered_agent').options;
assert.ok(!eventOptions.some(p=>['The X Subscription Plus','SuperGrok Lite','Cursor Start (India only)'].includes(p.plan)));
assert.ok(eventOptions.some(p=>p.plan==='ChatGPT Pro 100'&&p.status==='conditional'));
assert.deepEqual(go.notIncludedGaps.map(g=>g.row.id).sort(),['cloud_coding_agent','event_triggered_agent','persistent_agent']);
assert.ok(go.alternatives.find(p=>p.plan==='Devin Max').checks.some(c=>c.rowId==='persistent_agent'&&c.relationship==='adds'));
assert.equal(go.alternatives.find(p=>p.plan==='ChatGPT Pro 100').checks.find(c=>c.rowId==='cloud_coding_agent').relationship,'conditional');
const xPlus=plans.map(p=>({...p,selected:p.name==='The X Subscription Plus'}));
const plusSnapshot=compare.customerSnapshot(compare(input.rows,xPlus,new Set()),new Set());
for(const plan of ['Cursor Pro','Cursor Pro+','Cursor Ultra','Cursor Start (India only)']) {
  const picked=plans.map(p=>({...p,selected:p.name===plan}));
  const compared=compare(input.rows,picked,new Set());
  const context=compare.customerSnapshot(compared,new Set()).find(r=>r.rowId==='persistent_agent');
  assert.equal(context.state,'Included with conditions',plan);
  assert.match(context.conditionalFacts[0].note,/Privacy Mode \(Legacy\)/);
  for(const alternative of compared.alternatives.filter(p=>p.vendor==='cursor')) {
    const check=alternative.checks.find(c=>c.rowId==='persistent_agent');
    assert.equal(check.status,'conditional');
    assert.notEqual(check.relationship,'confirms conditional');
  }
  const exported=JSON.parse(compare.agentExport(input.rows,picked,new Set(),'json'));
  assert.match(exported.snapshot.find(r=>r.rowId==='persistent_agent').conditionalFacts[0].note,/Privacy Mode \(Legacy\)/);
  assert.match(compare.agentExport(input.rows,picked,new Set(),'markdown'),/Privacy Mode \(Legacy\)/);
}
for(const rowId of ['always_on_agent','event_triggered_agent']) {
  const item=plusSnapshot.find(r=>r.rowId===rowId);
  assert.equal(item.state,'Open');
  assert.deepEqual(item.includedWithConditionsIn,[]);
  const fact=[...item.conditionalFacts,...item.unconfirmedFacts][0];
  assert.equal(fact.status,'not checked');
  assert.ok(fact.sources.includes('https://x.ai/news/grok-automations'));
}
for(const plan of ['The X Subscription Plus','SuperGrok Lite','Cursor Start (India only)']) {
  const picked=plans.map(p=>({...p,selected:p.name===plan}));
  const compared=compare(input.rows,picked,new Set());
  const needs=compare.missingFirst(compared,new Set());
  for(const rowId of ['always_on_agent','event_triggered_agent']) {
    assert.ok(needs.some(r=>r.rowId===rowId&&!r.missing));
  }
  if(plan.startsWith('Cursor')) {
    assert.ok(needs.some(r=>r.rowId==='bot_teams'&&!r.missing));
    assert.ok(!needs.some(r=>r.rowId==='persistent_agent'));
    const ongoing=compare.customerSnapshot(compared,new Set()).find(r=>r.rowId==='persistent_agent');
    assert.equal(ongoing.state,'Included with conditions');
    assert.deepEqual(ongoing.confirmedIn,[]);
    assert.deepEqual(ongoing.includedWithConditionsIn,['Cursor Start (India only)']);
    assert.deepEqual(ongoing.unconfirmedFacts,[]);
    assert.match(ongoing.conditionalFacts[0].detail,/Projects.*context over months/);
    assert.match(ongoing.conditionalFacts[0].detail,/provided Privacy Mode \(Legacy\) is not enabled/);
  }
}
"""
        subprocess.run(["node","-e",script],cwd=ROOT,input=json.dumps({'rows':parsed.rows,'plans':parsed.plans}),text=True,check=True)

    def test_stack_and_map_are_separate_destinations_with_shared_dated_evidence(self):
        site.build(self.data, self.out)
        stack = (self.out / 'stack-check.html').read_text()
        evidence = (self.out / 'subscriptions.html').read_text()
        home = (self.out / 'index.html').read_text()
        self.assertIn('href="stack-check.html">Check my stack', home)
        self.assertNotIn('data-plan', evidence)
        self.assertNotIn('src="subscriptions.js"', evidence)
        self.assertIn('<template id="stack-evidence">', stack)
        self.assertIn('data-evidence-url="subscriptions.html"', stack)
        self.assertIn('id="bot_teams"', evidence)
        self.assertIn('Reusable Bot teams', stack)
        hero = stack.split('id="stack-check"')[0]
        self.assertIn('href="#stack-plans" data-stack-plan-link hidden>Pick your plans', hero)
        self.assertEqual(stack.count('id="stack-next-tiers"'), 1)
        self.assertEqual(stack.count('id="stack-priority-answer"'), 1)
        self.assertEqual(stack.count('id="stack-price-facts"'), 1)
        self.assertNotIn('Explore the complete Subscription map', hero)
        self.assertEqual(stack.count('id="stack-plans"'), 1)
        self.assertRegex(stack, r'<fieldset id="stack-plans" tabindex="-1"><legend><span class="step-number">01</span> Your paid plans')
        for target in ('stack-needs-title', 'stack-export'):
            self.assertIn(f'href="#{target}" data-stack-result-link hidden', hero)
        self.assertLess(stack.index('id="stack-export"'), stack.index('id="stack-verdict-title"'))
        for body in (home, stack, evidence):
            nav = body.split('<nav aria-label="Main navigation">')[1].split('</nav>')[0]
            self.assertEqual(re.findall(r'>([^<>]+)</a>',nav), ['Today','Stack check','Subscription map','Price watch','Archive','How it runs','Sponsor'])
        self.assertIn('href="stack-check.html" class=on aria-current=page', stack)
        self.assertIn('href="subscriptions.html" class=on aria-current=page', evidence)

    @unittest.skipUnless(shutil.which('node'), 'Node checks the legacy fragment redirect')
    def test_legacy_stack_fragments_redirect_without_stealing_evidence_anchors(self):
        baseline,_ = subscriptions.load(self.data)
        page = subscription_page.render(baseline,{})
        script = re.search(r'<script>(.*?)</script>',page,re.S).group(1)
        harness = """
const vm=require('node:vm'),assert=require('node:assert/strict');
const script=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
for(const hash of ['#stack-check','#stack-copy-output','#bot_teams','#price_plans','']) {
  const redirects=[]; let changed;
  const location={hash,replace:url=>redirects.push(url)};
  vm.runInNewContext(script,{location,addEventListener:(_,fn)=>{changed=fn;}});
  assert.deepEqual(redirects,hash.startsWith('#stack-')?['stack-check.html'+hash]:[]);
  location.hash='#stack-export'; changed();
  assert.equal(redirects.at(-1),'stack-check.html#stack-export');
}
"""
        subprocess.run(['node','-e',harness],input=json.dumps(script),text=True,cwd=ROOT,check=True)

    def test_map_categories_start_collapsed_without_changing_stack_evidence(self):
        from html.parser import HTMLParser
        class Categories(HTMLParser):
            def __init__(self):
                super().__init__()
                self.categories = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'details' and 'map-category' in attrs.get('class', '').split():
                    self.categories.append(attrs)
        baseline,_ = subscriptions.load(self.data)
        evidence = subscription_page.render(baseline,{})
        parsed = Categories()
        parsed.feed(evidence)
        self.assertEqual([row['id'] for row in parsed.categories],baseline['meta']['rows'])
        self.assertTrue(all('open' not in row for row in parsed.categories))
        self.assertIn('src="subscription-map.js"',evidence)
        stack = subscription_page.render(baseline,{},stack_check=True)
        self.assertNotIn('src="subscription-map.js"',stack)
        self.assertNotIn('class="map-row map-category"',stack)

    @unittest.skipUnless(shutil.which('node'), 'Node checks comparison-category navigation')
    def test_map_category_interactions(self):
        subprocess.run(['node','--test','tests/subscription-map.test.cjs'],cwd=ROOT,check=True)

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the browser comparison rules")
    def test_stack_comparison(self):
        subprocess.run(["node", "--test", "tests/subscriptions.test.cjs"], cwd=ROOT, check=True, capture_output=False)
