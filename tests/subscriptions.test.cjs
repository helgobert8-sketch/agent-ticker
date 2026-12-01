const assert = require("node:assert/strict");
const test = require("node:test");
const compare = require("../static/subscriptions.js");

function providerCatalogue(vendor = "claude") {
  const baseline = require("../data/subscription_map_baseline_2026-11-25.json");
  const tiers = baseline.meta.tiers[vendor];
  const names = Array.isArray(tiers) ? tiers : Object.keys(baseline.rows.price_plans[vendor].tier_status);
  const label = vendor[0].toUpperCase() + vendor.slice(1);
  const planName = name => ["gemini", "grok"].includes(vendor) ? name : label + " " + name;
  return {
    plans: names.map((name, index) => ({ name: planName(name), vendor, selected: index === 0 })),
    rows: baseline.meta.rows.map(id => {
      const raw = baseline.rows[id][vendor];
      return { id, label: id, cells: { [vendor]: {
        status: raw.status, verified: raw.status === "verified", vendorLabel: label, checked: raw.checked,
        tiers: Object.fromEntries(names.map(name => [planName(name), raw.tier_status[name]])),
        details: Object.fromEntries(names.map(name => [planName(name), raw.tier_values[name]])),
        value: raw.value, note: raw.note || "", euNote: raw.eu_note || "",
        sources: [raw.source_url, ...(raw.source_urls || [])],
      } } };
    }),
  };
}

test("Claude Pro's next tier exposes real price, allowance, model and separate API-credit differences", () => {
  const { rows, plans } = providerCatalogue();
  const [tier] = compare.nextTierComparisons(rows, plans);
  assert.equal(tier.currentPlan, "Claude Pro");
  assert.equal(tier.nextPlan, "Claude Max (formerly Max 5×)");
  assert.deepEqual(tier.differences.map(item => item.rowId), ["price_plans", "usage_limits", "top_model_access", "billing_model"]);
  const byId = Object.fromEntries(tier.differences.map(item => [item.rowId, item]));
  assert.match(byId.price_plans.current.value, /\$20\/month/);
  assert.match(byId.price_plans.next.value, /\$100\/month/);
  assert.match(byId.usage_limits.next.value, /5× Pro/);
  assert.match(byId.top_model_access.current.value, /require usage credits/);
  assert.match(byId.top_model_access.next.value, /50% of the weekly allowance/);
  assert.match(byId.billing_model.next.value, /not extra Claude app or Claude Code allowance/);
  assert.ok(byId.usage_limits.next.checked);
  assert.ok(byId.top_model_access.next.sources.length);
  const json = JSON.parse(compare.agentExport(rows, plans, new Set(), "json"));
  assert.deepEqual(json.nextTierComparisons[0], tier);
  const markdown = compare.agentExport(rows, plans, new Set(), "markdown");
  assert.match(markdown, /## Next tier, same provider/);
  assert.ok(markdown.includes(byId.top_model_access.next.value));
  assert.ok(markdown.includes(byId.top_model_access.next.sources[0]));
});

test("next tier is above the highest selected current tier; top and legacy plans are not upsold", () => {
  const { rows, plans } = providerCatalogue();
  plans[1].selected = true;
  assert.equal(compare.nextTierComparisons(rows, plans)[0].currentPlan, plans[1].name);
  assert.equal(compare.nextTierComparisons(rows, plans)[0].nextPlan, plans[2].name);
  plans[2].selected = true;
  assert.equal(compare.nextTierComparisons(rows, plans)[0].state, "no higher tier");
  const legacy = plans.map(plan => ({ ...plan, legacy: true }));
  assert.equal(compare.nextTierComparisons(rows, legacy)[0].state, "legacy");
  assert.deepEqual(compare.nextTierComparisons(rows, legacy)[0].differences, []);
  assert.deepEqual(compare.nextTierComparisons(rows, plans.map(plan => ({ ...plan, selected: false }))), []);
});

test("flagged, unknown or vendor-only terms never become proven next-tier benefits", () => {
  const { rows, plans } = providerCatalogue();
  rows.find(row => row.id === "usage_limits").cells.claude.reviewDate = "2026-12-01";
  const models = rows.find(row => row.id === "top_model_access").cells.claude;
  models.tiers[plans[0].name] = "not checked";
  rows.find(row => row.id === "billing_model").cells.claude.details = {};
  const [tier] = compare.nextTierComparisons(rows, plans);
  assert.deepEqual(tier.differences.map(item => item.rowId), ["price_plans"]);
  assert.equal(tier.unresolved.length, 3);
  assert.match(tier.message, /No tier-specific benefit difference/);
  assert.ok(tier.unresolved.some(item => item.currentStatus === "review needed"));
});

test("a source flag cannot silently erase Devin Pro to Max's documented Bot-team difference", () => {
  const { rows, plans } = providerCatalogue("devin");
  const bot = rows.find(row => row.id === "bot_teams");
  assert.equal(bot.cells.devin.tiers["Devin Pro"], "not included");
  assert.equal(bot.cells.devin.tiers["Devin Max"], "verified");
  assert.ok(compare.nextTierComparisons(rows, plans)[0].differences.some(item => item.rowId === "bot_teams"));
  // Only source-review metadata changes; underlying tier facts stay real.
  bot.cells.devin.reviewDate = "2026-12-01";
  const [tier] = compare.nextTierComparisons(rows, plans);
  assert.ok(!tier.differences.some(item => item.rowId === "bot_teams"));
  assert.ok(tier.unresolved.some(item => item.rowId === "bot_teams" &&
    item.currentStatus === "review needed" && item.nextStatus === "review needed"));
  const json = JSON.parse(compare.agentExport(rows, plans, new Set(), "json"));
  assert.ok(json.nextTierComparisons[0].unresolved.some(item => item.rowId === "bot_teams"));
  assert.match(compare.agentExport(rows, plans, new Set(), "markdown"), /No proven change established for:.*bot_teams \(review needed → review needed\)/);
});

test("confirmed selected capabilities retain their own dated source and distinct plan-wide allowance", () => {
  const { rows, plans } = providerCatalogue();
  const snapshot = compare.customerSnapshot(compare(rows, plans, new Set()), new Set());
  const cloud = snapshot.find(item => item.rowId === "cloud_coding_agent");
  const [fact] = cloud.confirmedFacts;
  assert.match(fact.detail, /share plan usage/);
  assert.equal(fact.plan, "Claude Pro");
  assert.equal(fact.planAllowance.plan, "Claude Pro");
  assert.match(fact.planAllowance.value, /five-hour and weekly/);
  assert.ok(fact.sources.length && fact.planAllowance.sources.length && fact.checked && fact.planAllowance.checked);
  const json = JSON.parse(compare.agentExport(rows, plans, new Set(), "json"));
  assert.deepEqual(json.snapshot.find(item => item.rowId === cloud.rowId).confirmedFacts, cloud.confirmedFacts);
  const markdown = compare.agentExport(rows, plans, new Set(), "markdown");
  assert.match(markdown, /Plan allowance \(not a separate quota for this feature\)/);
  assert.ok(markdown.includes(fact.detail) && markdown.includes(fact.planAllowance.value));
});

test("missing, vendor-only and flagged allowances never become confirmed per-capability quotas", () => {
  const { rows, plans } = providerCatalogue();
  const usage = rows.find(row => row.id === "usage_limits");
  const cloudFact = entries => compare.customerSnapshot(compare(entries, plans, new Set()), new Set())
    .find(item => item.rowId === "cloud_coding_agent").confirmedFacts[0];
  assert.equal(cloudFact(rows.filter(row => row !== usage)).planAllowance, null);
  assert.match(compare.agentExport(rows.filter(row => row !== usage), plans, new Set(), "markdown"), /No plan-limit evidence is available/);
  usage.cells.claude.reviewDate = "2026-12-01";
  assert.equal(cloudFact(rows).planAllowance.status, "review needed");
  assert.match(compare.agentExport(rows, plans, new Set(), "markdown"), /Unconfirmed plan allowance \(review needed\)/);
  usage.cells.claude.details = {};
  assert.equal(cloudFact(rows).planAllowance.valueScope, "vendor");
  assert.match(compare.agentExport(rows, plans, new Set(), "markdown"), /No allowance for this selected tier is established/);
  assert.equal(compare.customerSnapshot(compare(rows, plans, new Set()), new Set())
    .find(item => item.rowId === "cloud_coding_agent").state, "Confirmed");
});

test("the first answer follows marked priorities and preserves confirmed, conditional, open and pending meanings", () => {
  const { rows, plans } = providerCatalogue();
  const answer = ids => compare.priorityAnswer(compare(rows, plans, new Set(ids)), new Set(ids));
  assert.match(answer(["cloud_coding_agent"]), /Your priority — cloud_coding_agent: confirmed in Claude Pro/);
  assert.match(answer(["bot_teams"]), /access is not established/);
  assert.match(answer(["top_model_access"]), /Opus is included; Fable.*require usage credits/);
  assert.match(answer(["persistent_agent"]), /included with conditions/);
  rows.find(row => row.id === "always_on_agent").cells.claude.reviewDate = "2026-12-01";
  assert.match(answer(["always_on_agent"]), /previously documented.*source recheck pending/);
  const multiple = answer(["cloud_coding_agent", "bot_teams"]);
  assert.match(multiple, /Your priorities — /);
  assert.ok(multiple.includes("cloud_coding_agent") && multiple.includes("bot_teams"));
  const devin = providerCatalogue("devin");
  assert.match(compare.priorityAnswer(compare(devin.rows, devin.plans, new Set(["bot_teams"])), new Set(["bot_teams"])), /not included/);
});

test("monthly totals use the actual monthly base, never the annual alternative or separate API credits", () => {
  const { rows, plans } = providerCatalogue();
  let price = compare.monthlyPrices(rows, plans);
  assert.equal(price.groups[0].minorUnits, 2000);
  assert.equal(price.complete, true);
  assert.match(price.text, /USD \$20\.00/);
  assert.ok(price.entries[0].value.includes("$200/year"));
  plans[1].selected = true;
  price = compare.monthlyPrices(rows, plans);
  assert.equal(price.groups[0].minorUnits, 12000);
  plans[0].selected = false;
  assert.equal(compare.monthlyPrices(rows, plans).groups[0].minorUnits, 10000);
  const data = JSON.parse(compare.agentExport(rows, plans, new Set(["top_model_access"]), "json"));
  assert.equal(data.monthlyPrices.groups[0].minorUnits, 10000);
  assert.match(data.priorityAnswer, /Fable/);
  const md = compare.agentExport(rows, plans, new Set(["top_model_access"]), "markdown");
  assert.ok(md.includes(data.monthlyPrices.text) && md.includes(data.priorityAnswer));
});

test("USD, German EUR examples and tax-inclusive Indian INR remain separate and dated", () => {
  const catalogues = ["claude", "gemini", "cursor"].map(vendor => providerCatalogue(vendor));
  for (const plan of catalogues[1].plans) plan.selected = plan.name === "Google AI Pro";
  for (const plan of catalogues[2].plans) plan.selected = plan.name.includes("Start");
  const rows = catalogues[0].rows.map(row => ({ ...row, cells: Object.assign({}, ...catalogues.map(catalogue => catalogue.rows.find(other => other.id === row.id).cells)) }));
  const price = compare.monthlyPrices(rows, catalogues.flatMap(catalogue => catalogue.plans));
  assert.equal(price.complete, true);
  assert.deepEqual(Object.fromEntries(price.groups.map(group => [group.currency, group.minorUnits])), { USD: 2000, EUR: 2199, INR: 64900 });
  assert.match(price.text, /totals by currency/);
  assert.ok(price.entries.some(entry => entry.value.includes("including tax")));
  assert.ok(price.entries.some(entry => entry.value.includes("Germany") && entry.euNote.includes("country examples")));
  assert.ok(price.entries.every(entry => entry.checked && entry.sources.length));
});

test("ambiguous, conditional, flagged, annual-only and unknown-currency prices never produce a false full total", () => {
  const { rows, plans } = providerCatalogue();
  const cell = rows.find(row => row.id === "price_plans").cells.claude;
  for (const value of ["USD $200/year", "€4.99 or €9.99/month", "$20/month", "USD $1/month first month then $20/month"]) {
    cell.details["Claude Pro"] = value;
    const price = compare.monthlyPrices(rows, plans);
    assert.equal(price.pricedCount, 0, value);
    assert.equal(price.complete, false);
    assert.match(price.text, /not established/);
  }
  cell.details["Claude Pro"] = "USD $20/month";
  cell.reviewDate = "2026-12-01";
  assert.equal(compare.monthlyPrices(rows, plans).excluded[0].status, "review needed");
  assert.equal(compare.monthlyPrices(rows, plans).excluded[0].reviewSince, "2026-12-01");
  const google = providerCatalogue("gemini");
  assert.equal(compare.monthlyPrices(google.rows, google.plans).excluded[0].status, "conditional");
  const fresh = providerCatalogue();
  const mixedRows = fresh.rows.map(row => ({ ...row, cells: { ...row.cells, ...google.rows.find(other => other.id === row.id).cells } }));
  const subtotal = compare.monthlyPrices(mixedRows, [...fresh.plans, ...google.plans]);
  assert.equal(subtotal.complete, false);
  assert.match(subtotal.text, /subtotal \(1 of 2 plans\): USD \$20\.00/);
  assert.equal(subtotal.excluded[0].plan, "Google AI Plus");
});

const tierCell = (names, status, verified = false) => ({
  tiers: Object.fromEntries(names.map(name => [name, status])), verified,
});
const aPlans = ["A Pro", "A Ultra"];
const aVerified = tierCell(aPlans, "verified", true);
const aStale = tierCell(aPlans, "verified");
const aConditional = tierCell(aPlans, "conditional");
const bVerified = tierCell(["B Pro"], "verified", true);
const cVerified = tierCell(["C Pro"], "verified", true);
const dConditional = tierCell(["D Legacy"], "conditional");
const unchecked = tierCell(["A Pro", "A Ultra", "B Pro", "C Pro"], "not checked");
const rows = [
  { id: "price", cells: { a: aVerified, b: bVerified, c: cVerified, d: tierCell(["D"], "verified", true) } },
  { id: "usage", cells: { a: aConditional, b: unchecked, c: cVerified, d: dConditional } },
  { id: "model", cells: { a: unchecked, b: unchecked, c: cVerified } },
  { id: "coding", cells: { a: aStale, b: unchecked, c: unchecked, d: dConditional } },
];
const plans = [
  { name: "A Pro", vendor: "a", selected: true },
  { name: "A Ultra", vendor: "a", selected: true },
  { name: "B Pro", vendor: "b", selected: true },
  { name: "C Pro", vendor: "c", selected: false },
  { name: "D Legacy", vendor: "d", selected: false },
];

test("customer snapshot separates confirmed, conditional, flagged, unknown and excluded access", () => {
  const picked = ["A Pro", "B Pro"].map((name, i) => ({ name, vendor: "ab"[i], selected: true }));
  const makeRow = (id, a, b, reviewDate = "") => ({ id, label: id, cells: {
    a: { ...tierCell(["A Pro"], a, true), reviewDate },
    b: tierCell(["B Pro"], b, true),
  } });
  const sample = [
    makeRow("cloud_coding_agent", "verified", "conditional"),
    makeRow("coding_agent", "verified", "not included", "2026-11-29"),
    makeRow("always_on_agent", "not included", "not included"),
  ];
  const marked = new Set(["always_on_agent"]);
  const comparison = compare(sample, picked, marked);
  const snapshot = compare.customerSnapshot(comparison, marked);
  assert.deepEqual(snapshot.map(item => item.state), ["Not included", "Confirmed", "Recheck pending"]);
  assert.equal(snapshot[0].mustHave, true);
  assert.deepEqual(snapshot[1].confirmedIn, ["A Pro"]);
  assert.deepEqual(snapshot[1].includedWithConditionsIn, ["B Pro"]);
  assert.deepEqual(snapshot[1].checkAccessFor, []);
  assert.deepEqual(snapshot[2].checkAccessFor, []);
  assert.deepEqual(snapshot[2].recheckPendingIn, ["A Pro"]);
  assert.match(compare.nextStep(comparison, marked), /always_on_agent is not included in any picked plan/);
  assert.equal(comparison.overlap, 0);
});

test("Pro 100-style coverage keeps three conditional benefits out of Missing first in both exports", () => {
  const selected = { name: "ChatGPT Pro 100", vendor: "chatgpt", selected: true };
  const plans = [selected,
    { name: "The X Subscription Premium", vendor: "grok", selected: false },
    { name: "Devin Max", vendor: "devin", selected: false }];
  const conditions = "Account linking, eligible workspace and rollout conditions still apply.";
  const euNote = "Official individual Dots access excludes EEA, UK and Switzerland; reported EU access does not establish a general rollout.";
  const source = "https://example.test/official-benefits";
  const rows = [
    ["coding_agent", "Local coding agent", "verified"],
    ["always_on_agent", "Scheduled cloud work", "verified"],
    ["cloud_coding_agent", "Cloud coding agent", "conditional"],
    ["event_triggered_agent", "Event-triggered automation", "conditional"],
    ["persistent_agent", "Ongoing personal agent", "conditional"],
    ["bot_teams", "Reusable Bot teams", "not checked"],
  ].map(([id, label, status]) => ({ id, label, cells: Object.fromEntries(plans.map(plan => [plan.vendor, {
    tiers: { [plan.name]: plan.selected ? status : "verified" }, verified: true,
    details: { [plan.name]: plan.selected ? conditions : "Documented reusable role Bots, with plan quota limits." },
    euNote: plan.selected && id === "persistent_agent" ? euNote : "", sources: [source], checked: "2026-11-30",
  }])) }));
  const comparison = compare(rows, plans, new Set());
  const snapshot = compare.customerSnapshot(comparison, new Set());
  assert.equal(snapshot.filter(item => item.state === "Confirmed").length, 2);
  assert.equal(snapshot.filter(item => item.state === "Included with conditions").length, 3);
  assert.equal(snapshot.filter(item => item.state === "Open").length, 1);
  assert.match(compare.summaryText(1, comparison), /2 confirmed · 3 with conditions · 1 open · 0 not included/);
  const data = JSON.parse(compare.agentExport(rows, plans, new Set(), "json"));
  assert.deepEqual(data.opportunities.map(item => item.rowId), ["bot_teams"]);
  assert.deepEqual(data.opportunities[0].options.map(item => item.plan), ["The X Subscription Premium", "Devin Max"]);
  const persistent = data.snapshot.find(item => item.rowId === "persistent_agent");
  assert.deepEqual(persistent.checkAccessFor, []);
  assert.deepEqual(persistent.includedWithConditionsIn, ["ChatGPT Pro 100"]);
  assert.equal(persistent.conditionalFacts[0].euNote, euNote);
  assert.deepEqual(persistent.conditionalFacts[0].sources, [source]);
  assert.deepEqual(persistent.unconfirmedFacts, []);
  assert.match(data.prompt, /Included with conditions in Missing first/);
  assert.match(data.prompt, /briefly name ALL of them/);
  const markdown = compare.agentExport(rows, plans, new Set(), "markdown");
  const missing = markdown.split("## Missing first: documented options")[1].split("## My stack at a glance")[0];
  assert.match(missing, /### Reusable Bot teams/);
  assert.match(missing, /The X Subscription Premium/);
  assert.match(missing, /Devin Max/);
  assert.doesNotMatch(missing, /### Cloud coding agent|### Event-triggered automation|### Ongoing personal agent/);
  assert.ok(markdown.includes(euNote));
  assert.ok(markdown.includes(conditions));
});

test("a review flag preserves conditional selected and alternative entitlements as recheck pending", () => {
  const plan = { name: "A Pro", vendor: "a", selected: true };
  const row = { id: "cloud_coding_agent", label: "Cloud", cells: {
    a: { ...tierCell(["A Pro"], "conditional", true), reviewDate: "2026-11-30" },
    b: { ...tierCell(["B Pro"], "conditional", true), reviewDate: "2026-11-30" },
  } };
  const comparison = compare([row], [plan, { name: "B Pro", vendor: "b", selected: false }], new Set());
  const snapshot = compare.customerSnapshot(comparison, new Set())[0];
  assert.equal(compare.planStatus(plan, row), "review needed");
  assert.equal(snapshot.state, "Recheck pending");
  assert.deepEqual(snapshot.includedWithConditionsIn, []);
  assert.deepEqual(snapshot.unconfirmedFacts, []);
  assert.equal(snapshot.recheckFacts[0].status, "review needed");
  assert.equal(snapshot.recheckFacts[0].documentedStatus, "conditional");
  assert.deepEqual(compare.missingFirst(comparison, new Set()), []);
  assert.match(compare.alternativeVerdict(comparison.alternatives[0]), /source recheck pending/);
  assert.doesNotMatch(compare.alternativeVerdict(comparison.alternatives[0]), /Coverage remains open/);
});

test("documented Claude and Devin source flags are dated rechecks, never open gaps or buying advice", () => {
  for (const [vendor, name, status] of [["claude", "Claude Pro", "verified"], ["devin", "Devin Max", "conditional"]]) {
    const picked = { name, vendor, selected: true };
    const other = { name: "ChatGPT Pro 100", vendor: "chatgpt", selected: false };
    const row = { id: "always_on_agent", label: "Scheduled cloud work", cells: {
      [vendor]: { ...tierCell([name], status), status, checked: "2026-11-29", reviewDate: "2026-11-30",
        details: { [name]: "Documented schedules, within the plan quota." }, note: "Account linking still applies.",
        euNote: "Regional eligibility still applies.", sources: ["https://example.test/official-schedules"] },
      chatgpt: tierCell([other.name], "verified", true),
    } };
    const comparison = compare([row], [picked, other], new Set());
    const snapshot = compare.customerSnapshot(comparison, new Set())[0];
    assert.equal(snapshot.state, "Recheck pending");
    assert.deepEqual(snapshot.confirmedIn, []);
    assert.deepEqual(snapshot.includedWithConditionsIn, []);
    assert.deepEqual(snapshot.checkAccessFor, []);
    assert.deepEqual(snapshot.recheckPendingIn, [name]);
    assert.deepEqual(comparison.gaps, []);
    assert.deepEqual(compare.missingFirst(comparison, new Set()), []);
    assert.match(compare.summaryText(1, comparison), /0 confirmed · 0 with conditions · 0 open · 0 not included · 1 recheck pending$/);
    const fact = snapshot.recheckFacts[0];
    assert.equal(fact.documentedStatus, status);
    assert.equal(fact.checked, "2026-11-29");
    assert.equal(fact.reviewSince, "2026-11-30");
    assert.match(fact.coverageNote, /on 2026-11-29 · source flagged 2026-11-30, recheck pending/);
    assert.equal(fact.note, row.cells[vendor].note);
    assert.equal(fact.euNote, row.cells[vendor].euNote);
    assert.deepEqual(fact.sources, row.cells[vendor].sources);
    assert.match(compare.nextStep(comparison, new Set()), /^Recheck pending/);
    assert.doesNotMatch(compare.nextStep(comparison, new Set()), /in your account|Compare /);
    assert.equal(comparison.alternatives[0].checks[0].relationship, "confirms recheck");
    assert.doesNotMatch(compare.alternativeVerdict(comparison.alternatives[0]), /unconfirmed|Adds an explicitly missing/);
    const json = JSON.parse(compare.agentExport([row], [picked, other], new Set(), "json"));
    assert.deepEqual(json.gaps, []);
    assert.deepEqual(json.opportunities, []);
    assert.equal(json.snapshot[0].recheckFacts[0].coverageNote, fact.coverageNote);
    assert.doesNotMatch(json.prompt, /Open means not checked or review needed/);
    const markdown = compare.agentExport([row], [picked, other], new Set(), "markdown");
    assert.ok(markdown.includes(fact.coverageNote));
    assert.doesNotMatch(markdown.split("## Missing first: documented options")[1].split("## My stack at a glance")[0], /### Scheduled cloud work/);
    assert.doesNotMatch(markdown.split("## Gaps\n")[1].split("## Compared but not selected")[0], /- Scheduled cloud work/);
    row.cells.chatgpt.tiers[other.name] = "not checked";
    const mixed = compare([row], [picked, { ...other, selected: true }], new Set());
    const mixedSnapshot = compare.customerSnapshot(mixed, new Set())[0];
    assert.equal(mixedSnapshot.state, "Recheck pending");
    assert.deepEqual(mixedSnapshot.checkAccessFor, [other.name]);
    assert.deepEqual(mixed.gaps, []);
  }
});

test("flagged documented plans do not count as overlap and fresh evidence keeps precedence", () => {
  const plans = [
    { name: "Claude Pro", vendor: "claude", selected: true },
    { name: "Devin Max", vendor: "devin", selected: true },
    { name: "ChatGPT Pro 100", vendor: "chatgpt", selected: false },
  ];
  const row = { id: "always_on_agent", label: "Scheduled cloud work", cells: Object.fromEntries(plans.map(plan => [plan.vendor, {
    ...tierCell([plan.name], "verified", !plan.selected), status: "verified", checked: "2026-11-29",
    reviewDate: plan.selected ? "2026-11-30" : "",
  }])) };
  const pending = compare([row], plans, new Set());
  assert.equal(pending.overlap, 0);
  assert.equal(compare.customerSnapshot(pending, new Set())[0].state, "Recheck pending");
  plans[2].selected = true;
  for (const [status, state] of [["verified", "Confirmed"], ["conditional", "Included with conditions"]]) {
    row.cells.chatgpt.tiers[plans[2].name] = status;
    const result = compare([row], plans, new Set());
    const snapshot = compare.customerSnapshot(result, new Set())[0];
    assert.equal(snapshot.state, state);
    assert.equal(snapshot.recheckFacts.length, 2);
    assert.deepEqual(snapshot.checkAccessFor, []);
    assert.equal(result.overlap, 0);
    assert.doesNotMatch(compare.summaryText(3, result), /recheck pending/);
  }
  row.cells.chatgpt.tiers[plans[2].name] = "verified";
  row.cells.claude.reviewDate = "";
  row.cells.claude.verified = true;
  const refreshed = compare([row], plans, new Set());
  assert.equal(refreshed.overlap, 1);
  assert.equal(compare.customerSnapshot(refreshed, new Set())[0].state, "Confirmed");
});

test("Missing first retains every documented current option without a vendor or three-plan cap", () => {
  const plans = [
    { name: "Owned", vendor: "a", selected: true },
    { name: "B Pro", vendor: "b" }, { name: "B Max", vendor: "b" },
    { name: "C Pro", vendor: "c" }, { name: "D Pro", vendor: "d" },
    { name: "E Conditional", vendor: "e" },
    { name: "F Legacy", vendor: "f", legacy: true },
    { name: "G Unchecked", vendor: "g" },
  ];
  const cells = {};
  for (const plan of plans) {
    cells[plan.vendor] ||= { tiers: {}, verified: true, sources: ["https://example.test/options"], value: "Official access conditions and quota remain." };
    cells[plan.vendor].tiers[plan.name] = plan.selected || plan.vendor === "g" ? "not checked" : plan.vendor === "e" ? "conditional" : "verified";
  }
  const row = { id: "bot_teams", label: "Bot teams", cells };
  const comparison = compare([row], plans, new Set());
  const options = compare.missingFirst(comparison, new Set())[0].options;
  assert.deepEqual(options.map(option => option.plan), ["B Pro", "B Max", "C Pro", "D Pro", "E Conditional"]);
  assert.equal(options.at(-1).status, "conditional");
  const next = compare.nextStep(comparison, new Set());
  assert.match(next, /Compare B \(Pro, Max\) or C Pro or D Pro, and more below for documented coverage\./);
  assert.ok(!next.includes("E Conditional"));
  const markdown = compare.agentExport([row], plans, new Set(), "markdown");
  for (const option of options) assert.ok(markdown.includes("- " + option.plan + " ("));
  assert.match(markdown, /E Conditional \(included with conditions\)/);
});

test("two selected tiers from one vendor get independent evidence cards", () => {
  const cloned = [];
  const row = { cells: { a: { card: { cloneNode: () => {
    const card = {};
    cloned.push(card);
    return card;
  } } } } };
  const picked = [{ name: "A Pro", vendor: "a" }, { name: "A Ultra", vendor: "a" }];
  const cards = compare.evidenceCards(row, picked);
  assert.equal(cards.length, 2);
  assert.deepEqual(cards.map(item => item.plans), [[picked[0]], [picked[1]]]);
  assert.notEqual(cards[0].card, cards[1].card);
});

test("all unselected plans are compared even when selected coverage is confirmed or conditional", () => {
  const picked = [{ name: "A Pro", vendor: "a", selected: true }, { name: "B Pro", vendor: "b", selected: false }];
  const makeRow = (id, a, b) => ({ id, label: id, cells: {
    a: tierCell(["A Pro"], a, true), b: tierCell(["B Pro"], b, true),
  } });
  const comparison = compare([
    makeRow("local", "verified", "verified"),
    makeRow("cloud", "conditional", "verified"),
    makeRow("schedule", "not included", "verified"),
    makeRow("persistent", "not checked", "conditional"),
  ], picked, new Set());
  assert.equal(comparison.alternatives.length, 1);
  assert.deepEqual(comparison.alternatives[0].checks.map(check => check.relationship),
    ["overlap", "confirms conditional", "adds", "conditional"]);
  const verdict = compare.alternativeVerdict(comparison.alternatives[0]);
  assert.match(verdict, /Adds an explicitly missing capability: schedule/);
  assert.match(verdict, /benefit already included with conditions: cloud/);
  assert.match(verdict, /This is not a missing category/);
  assert.match(verdict, /1 compared capability is already covered in your stack/);
});

test("unknown selected coverage is never called an added or missing capability", () => {
  const sample = [{ id: "agent", label: "Agent", cells: { a: tierCell(["A Pro"], "not checked"), b: bVerified } }];
  const comparison = compare(sample, [{ name: "A Pro", vendor: "a", selected: true }, { name: "B Pro", vendor: "b", selected: false }], new Set());
  assert.equal(comparison.alternatives[0].checks[0].relationship, "confirmed alternative");
  assert.match(compare.alternativesSummary(comparison), /None fills a proven gap/);
});

test("flagged exclusions are not proof that another plan adds a missing capability", () => {
  const sample = [{ id: "model", label: "Model", cells: {
    a: { ...tierCell(["A Pro"], "not included", true), reviewDate: "2026-11-29" }, b: bVerified,
  } }];
  const picked = [{ name: "A Pro", vendor: "a", selected: true }, { name: "B Pro", vendor: "b", selected: false }];
  const comparison = compare(sample, picked, new Set());
  assert.equal(compare.planStatus(picked[0], sample[0]), "review needed");
  assert.equal(comparison.alternatives[0].checks[0].relationship, "confirmed alternative");
  assert.match(compare.summaryText(1, comparison), /0 not included/);
  assert.equal(compare.customerSnapshot(comparison, new Set())[0].state, "Open");
});

test("conditional coverage is never described as a confirmed result or missing capability", () => {
  const row = { id: "coding_agent", label: "Coding agent", cells: { a: tierCell(["A Pro"], "conditional") } };
  const picked = [{ name: "A Pro", vendor: "a", selected: true }];
  const comparison = compare([row], picked, new Set());
  assert.equal(compare.customerSnapshot(comparison, new Set())[0].state, "Included with conditions");
  assert.deepEqual(compare.missingFirst(comparison, new Set()), []);
  assert.match(compare.summaryText(1, comparison), /0 confirmed · 1 with conditions · 0 open · 0 not included/);
  const markdown = compare.agentExport([row], picked, new Set(), "markdown");
  assert.ok(markdown.indexOf("## My stack at a glance") < markdown.indexOf("## Plan facts and official evidence"));
  assert.ok(!markdown.includes("## Your task"));
  assert.ok(markdown.includes("Benefits included with conditions remain separate from confirmed access"));
  assert.ok(!markdown.includes("Conditional coverage is still unconfirmed"));
  assert.ok(!markdown.includes("None: verified or conditional coverage"));
});

test("marked uncertain plan terms inform the next action ahead of unmarked capabilities", () => {
  const rows = [
    { id: "coding_agent", label: "Coding agent", cells: { a: tierCell(["A Pro"], "not checked") } },
    { id: "usage_limits", label: "Usage limits", cells: { a: tierCell(["A Pro"], "conditional") } },
  ];
  const picked = [{ name: "A Pro", vendor: "a", selected: true }];
  const marked = new Set(["usage_limits"]);
  assert.match(compare.nextStep(compare(rows, picked, marked), marked), /^Check usage limits/);
  for (const format of ["json","markdown"]) {
    assert.doesNotThrow(()=>compare.agentExport(rows,picked,marked,format));
  }
});

test("marked model allowance is visible first without becoming a capability or gap", () => {
  const rows = [
    { id: "price_plans", label: "Price", cells: { a: tierCell(["A Pro"], "verified", true) } },
    { id: "coding_agent", label: "Local coding", cells: { a: tierCell(["A Pro"], "verified", true) } },
    { id: "top_model_access", label: "Model allowance", cells: { a: tierCell(["A Pro"], "verified", true) } },
  ];
  const plans = [{ name: "A Pro", vendor: "a", selected: true }];
  const marked = new Set(["top_model_access"]);
  const result = compare(rows, plans, marked);
  assert.equal(result.terms[0].row.id,"top_model_access");
  const snapshot = compare.customerSnapshot(result,marked);
  assert.equal(snapshot[0].rowId,"top_model_access");
  assert.equal(snapshot[0].kind,"terms");
  assert.equal(snapshot[0].state,"Terms documented");
  assert.equal(result.capabilityCount,1);
  assert.equal(result.gaps.length,0);
  assert.match(compare.summaryText(1,result),/1 confirmed/);
  rows[2].cells.a.tiers["A Pro"]="conditional";
  const uncertain = compare(rows,plans,marked);
  const term = compare.customerSnapshot(uncertain,marked)[0];
  assert.equal(term.state,"Terms need checking");
  assert.deepEqual(term.includedWithConditionsIn,[]);
  assert.deepEqual(term.conditionalFacts,[]);
  assert.deepEqual(term.checkAccessFor,["A Pro"]);
  assert.equal(uncertain.gaps.length,0);
});

test("terms rows are separate from capability overlap and gaps", () => {
  const bothVerified = {
    a: { ...tierCell(["Devin Pro"], "verified", true), vendorLabel: "Devin" },
    b: { ...tierCell(["Google AI Pro"], "verified", true), vendorLabel: "Google / Gemini" },
  };
  const capabilityRows = [
    { id: "price_plans", label: "Price & plans", cells: bothVerified },
    { id: "billing_model", label: "Billing model", cells: bothVerified },
    { id: "top_model_access", label: "Top model access", cells: {
      a: { ...tierCell(["Devin Pro"], "verified", true), vendorLabel: "Devin" },
      b: { ...tierCell(["Google AI Pro"], "not checked"), vendorLabel: "Google / Gemini" },
    } },
    { id: "coding_agent", label: "Coding agent", cells: {
      a: { ...tierCell(["Devin Pro"], "verified", true), vendorLabel: "Devin" },
      b: { ...tierCell(["Google AI Pro"], "not checked"), vendorLabel: "Google / Gemini" },
    } },
    { id: "always_on_agent", label: "Always-on agent", cells: {
      a: { ...tierCell(["Devin Pro"], "not included"), vendorLabel: "Devin" },
      b: { ...tierCell(["Google AI Pro"], "not checked"), vendorLabel: "Google / Gemini" },
    } },
  ];
  const picks = [
    { name: "Devin Pro", vendor: "a", selected: true },
    { name: "Google AI Pro", vendor: "b", selected: true },
  ];
  const result = compare(capabilityRows, picks, new Set());
  assert.equal(result.overlap, 0);
  assert.equal(result.capabilityCount, 2);
  assert.deepEqual(result.terms.map(row => row.row.id), ["price_plans", "billing_model", "top_model_access"]);
  assert.deepEqual(result.gaps.map(row => row.row.id), ["always_on_agent"]);
  assert.deepEqual(result.notIncludedGaps.map(row => row.row.id), []);
  assert.deepEqual(result.notCheckedGaps.map(row => row.row.id), ["always_on_agent"]);
  assert.equal(compare.summaryText(2, result), "2 plans picked · 1 confirmed · 0 with conditions · 1 open · 0 not included");
});

test("summary gives a capability verdict independent of the number of picked plans", () => {
  const capability = id => ({ id, label: { top_model_access: "Top model access", coding_agent: "Coding agent", always_on_agent: "Always-on agent" }[id], cells: {
    a: tierCell(["A Pro"], "verified", true),
    b: tierCell(["B Pro"], id === "top_model_access" ? "not checked" : "verified", true),
    c: tierCell(["C Pro"], id === "top_model_access" ? "not checked" : "verified", true),
  } });
  const capabilityRows = ["top_model_access", "coding_agent", "always_on_agent"].map(capability);
  const picks = ["A Pro", "B Pro", "C Pro"].map((name, index) => ({ name, vendor: "abc"[index], selected: true }));
  const result = compare(capabilityRows, picks, new Set());
  assert.equal(compare.summaryText(1, result), "1 plan picked · 2 confirmed · 0 with conditions · 0 open · 0 not included");
  assert.equal(compare.summaryText(3, result), "3 plans picked · 2 confirmed · 0 with conditions · 0 open · 0 not included");
});

test("gap titles bundle alternative plans by vendor", () => {
  const row = { id: "coding_agent", label: "Coding agent", cells: {
    claude: { vendorLabel: "Claude", tiers: { "Claude Pro": "verified", "Claude Max": "verified", "Claude Ultra": "verified" }, verified: true },
    devin: { vendorLabel: "Devin", tiers: { "Devin Pro": "conditional", "Devin Max": "conditional" }, verified: true },
    grok: { vendorLabel: "Grok / X", tiers: { "SuperGrok Lite": "not checked" }, verified: true },
  } };
  const picks = [
    { name: "SuperGrok Lite", vendor: "grok", selected: true },
    ...["Claude Pro", "Claude Max", "Claude Ultra"].map(name => ({ name, vendor: "claude", selected: false })),
    ...["Devin Pro", "Devin Max"].map(name => ({ name, vendor: "devin", selected: false })),
  ];
  const { gaps } = compare([row], picks, new Set());
  assert.equal(gaps[0].alternativeSummary, "Claude: all 3 plans · Devin: Pro, Max");
});

test("three picked plans count a verified overlap once per row", () => {
  const { owned, overlap } = compare(rows, plans, new Set());
  assert.equal(overlap, 1);
  assert.equal(owned[0].verified.length, 3);
  assert.deepEqual(owned.slice(1).map(row => row.verified.length), [0, 0, 0]);
});

test("gaps are prioritized and only unpicked plans appear as alternatives", () => {
  const unknownRows = rows.map(row => row.id === "coding" ? { ...row, cells: { ...row.cells, a: unchecked } } : row);
  const { gaps } = compare(unknownRows, plans, new Set(["coding"]));
  assert.deepEqual(gaps.map(result => result.row.id), ["coding", "model"]);
  assert.deepEqual(gaps[0].verified, []);
  assert.deepEqual(gaps[0].conditional.map(plan => plan.name), ["D Legacy"]);
  assert.deepEqual(gaps[0].evidence.map(plan => plan.name), ["D Legacy"]);
  assert.deepEqual(gaps[1].verified.map(plan => plan.name), ["C Pro"]);
});

test("conditional picks cover a row without increasing verified overlap", () => {
  const { owned, gaps, overlap } = compare(rows, plans, new Set());
  const usage = owned.find(result => result.row.id === "usage");
  assert.deepEqual(usage.conditional.map(plan => plan.name), ["A Pro", "A Ultra"]);
  assert.equal(usage.verified.length, 0);
  assert.ok(!gaps.some(result => result.row.id === "usage"));
  assert.equal(overlap, 1);
});

test("a conditional cell does not grant coverage to Grok tiers explicitly excluded by the baseline", () => {
  const names = ["The X Subscription Plus", "SuperGrok Lite", "The X Subscription Premium"];
  const alwaysOn = [{ id: "always_on_agent", cells: { grok: {
    tiers: { [names[0]]: "not included", [names[1]]: "not included", [names[2]]: "conditional" },
  } } }];
  const grokPlans = names.map(name => ({ name, vendor: "grok", selected: true }));
  const { owned } = compare(alwaysOn, grokPlans, new Set());
  assert.deepEqual(owned[0].conditional.map(plan => plan.name), ["The X Subscription Premium"]);
});

test("unverified model allowances remain terms rather than extra capability gaps", () => {
  const rows = ["top_model_access", "coding_agent"].map(id => ({
    id,
    cells: { grok: { tiers: { "SuperGrok Lite": "not checked", "The X Subscription Premium": "conditional" } } },
  }));
  const picks = [
    { name: "SuperGrok Lite", vendor: "grok", selected: true },
    { name: "The X Subscription Premium", vendor: "grok", selected: false },
  ];
  const { owned, gaps, overlap } = compare(rows, picks, new Set());
  assert.ok(owned.every(result => !result.verified.length && !result.conditional.length));
  assert.deepEqual(gaps.map(result => result.row.id), ["coding_agent"]);
  assert.ok(gaps.every(result => result.conditional[0].name === "The X Subscription Premium"));
  assert.equal(overlap, 0);
});

test("unchecked and excluded plans retain the full vendor source card and flags", () => {
  const lite = { name: "SuperGrok Lite", vendor: "grok", selected: true };
  const vendorCard = {
    source: "https://docs.x.ai/",
    flags: ["New update, check", "Source changed, check"],
  };
  for (const status of ["not checked", "not included"]) {
    const row = { id: "grok", cells: { grok: {
      ...tierCell([lite.name], status),
      card: { cloneNode: deep => {
        assert.equal(deep, true);
        return vendorCard;
      } },
    } } };
    const { owned } = compare([row], [lite], new Set());
    assert.deepEqual(compare.evidenceCards(row, owned[0].evidence), [{ card: vendorCard, plans: [lite] }]);
  }
});

test("missing-first recommendations distinguish unknowns, exclusions and eligible current offers", () => {
  const plans = [
    {name:"Existing A",vendor:"a",selected:true},
    {name:"Existing B",vendor:"b",selected:true},
    {name:"Current C",vendor:"c",selected:false},
    {name:"Current D",vendor:"d",selected:false},
    {name:"Legacy E",vendor:"e",selected:false,legacy:true},
  ];
  const row = (id,selectedStatus) => ({id,label:id,kind:"capability",cells:Object.fromEntries(plans.map(plan=>[plan.vendor,{
    tiers:{[plan.name]:plan.selected?selectedStatus:"verified"},
    status:"verified",verified:true,value:`Documented ${id} for ${plan.name}`,
    sources:["https://example.test/feature","https://example.test/eligibility"],
  }]))});
  const cloud=row("cloud_coding_agent","conditional"), bots=row("bot_teams","not checked");
  const result=compare([cloud,bots],plans,new Set());
  const needs=compare.missingFirst(result,new Set());
  assert.equal(needs[0].rowId,"bot_teams");
  assert.equal(needs[0].missing,false);
  assert.deepEqual(needs[0].options.map(option=>option.plan),["Current C","Current D"]);
  assert.ok(needs[0].options.every(option=>option.detail.startsWith("Documented bot_teams")&&option.sources.length===2));
  assert.equal(result.alternatives.find(plan=>plan.plan==="Current C").checks.find(check=>check.rowId==="bot_teams").relationship,"confirmed alternative");
  const excluded=row("event_triggered_agent","not included");
  const prioritized=compare.missingFirst(compare([cloud,bots,excluded],plans,new Set(["cloud_coding_agent"])),new Set(["cloud_coding_agent"]));
  assert.equal(prioritized[0].rowId,"event_triggered_agent");
  assert.equal(prioritized[0].missing,true);
  assert.equal(prioritized[1].rowId,"bot_teams");
  assert.equal(prioritized.length,2);
  bots.cells.c.reviewDate="2026-11-30";
  const flagged=compare.missingFirst(compare([bots],plans,new Set()),new Set());
  assert.deepEqual(flagged[0].options.map(option=>option.plan),["Current C","Current D"]);
  assert.deepEqual(flagged[0].options.map(option=>option.recheckPending),[true,false]);
  assert.match(flagged[0].options[0].coverageNote,/confirmed · source flagged 2026-11-30, recheck pending/);
  assert.match(compare.agentExport([bots],plans,new Set(),"markdown"),/- Current C \(Previously confirmed · source flagged 2026-11-30, recheck pending\)/);
  assert.doesNotMatch(compare.nextStep(compare([bots],plans,new Set()),new Set()),/Current C|recheck is pending/);
  bots.cells.d.reviewDate="2026-11-30";
  assert.match(compare.nextStep(compare([bots],plans,new Set()),new Set()),/previously documented coverage; its source recheck is pending/);
  delete bots.cells.d.reviewDate;
  const data=JSON.parse(compare.agentExport([cloud,bots],plans,new Set(),"json"));
  assert.equal(data.opportunities[0].rowId,"bot_teams");
  assert.equal(data.opportunities[0].missing,false);
  assert.match(data.prompt,/not evidence those vendors cannot do teamwork/);
});

test("agent exports every picked plan in every row with values and review flags", () => {
  const sources = ["https://docs.x.ai/grok", "https://docs.x.ai/grok/faq"];
  const checked = "2026-11-25";
  const context = {
    exportedAt: "2026-11-28",
    pageUrl: "https://helgobert8-sketch.github.io/agent-ticker/subscriptions.html",
    baselineChecked: "2026-11-25",
  };
  const makeCell = (plan, vendorLabel, status, options = {}) => ({
    tiers: { [plan]: status },
    verified: options.cellVerified ?? true,
    vendorLabel,
    value: options.value || `${plan} documented value`,
    details: options.details || {},
    note: options.note || "",
    euNote: options.euNote || "",
    reviewDate: options.reviewDate || "",
    sources,
    checked,
  });
  const rowSpecs = [
    ["price_plans", "Price & plans", "verified", "verified"],
    ["billing_model", "Billing model", "not checked", "verified"],
    ["usage_limits", "Usage limits", "not checked", "conditional"],
    ["top_model_access", "Top model access", "not included", "verified"],
    ["coding_agent", "Coding agent", "not checked", "conditional"],
    ["always_on_agent", "Always-on agent", "verified", "not checked"],
  ];
  const exportRows = rowSpecs.map(([id, label, grokStatus, claudeStatus]) => ({ id, label, cells: {
    grok: makeCell("SuperGrok Lite", "Grok / X", grokStatus, id === "always_on_agent"
      ? { cellVerified: false, reviewDate: "2026-11-27", value: "Grok routines value" }
      : id === "billing_model"
        ? { value: "Grok billing value", note: "Prepaid top-ups past the weekly pool.", euNote: "EU price not checked." }
        : id === "price_plans"
          ? { value: "Grok verified price value" }
          : {}),
    claude: makeCell("Claude Pro", "Claude", claudeStatus),
  } }));
  const picked = [
    { name: "SuperGrok Lite", vendor: "grok", selected: true },
    { name: "Claude Pro", vendor: "claude", selected: true },
  ];
  const marked = new Set(["always_on_agent"]);
  const data = JSON.parse(compare.agentExport(exportRows, picked, marked, "json", context));
  assert.equal(data.exportedAt, "2026-11-28");
  assert.deepEqual(data.source, { page: context.pageUrl, evidence: context.pageUrl, baselineChecked: "2026-11-25", cellsChecked: "2026-11-25" });
  assert.equal(data.rows.length, 6);
  for (const row of data.rows) {
    assert.deepEqual(row.plans.flatMap(group => group.plans), ["SuperGrok Lite", "Claude Pro"]);
  }
  const billing = data.rows.find(row => row.row === "Billing model");
  const grokBilling = billing.plans.find(group => group.plans.includes("SuperGrok Lite"));
  assert.equal(grokBilling.value, "Grok billing value");
  assert.equal(grokBilling.valueScope, "vendor");
  assert.equal(grokBilling.note, "Prepaid top-ups past the weekly pool.");
  assert.equal(grokBilling.euNote, "EU price not checked.");
  const alwaysOn = data.rows.find(row => row.row === "Always-on agent");
  const review = alwaysOn.plans.find(group => group.plans.includes("SuperGrok Lite"));
  assert.equal(review.status, "review needed");
  assert.equal(review.reviewSince, "2026-11-27");
  assert.deepEqual(data.gaps, []);
  assert.match(data.prompt,/at most 250 words/);
  assert.match(data.prompt,/Use what you own/);
  assert.match(data.prompt,/briefly name ALL of them/);
  assert.match(data.prompt,/Do not merely repeat my subscriptions/);
  assert.equal(data.snapshot[0].capability, "Always-on agent");
  assert.equal(data.snapshot[0].state, "Recheck pending");

  const markdown = compare.agentExport(exportRows, picked, marked, "markdown", context);
  assert.ok(markdown.includes(`Export date: 2026-11-28\nSource: [Agent-Ticker stack check](<${context.pageUrl}>) · [Subscription map](<${context.pageUrl}>) · cells checked 2026-11-25`));
  assert.ok(markdown.includes("## Terms of your plans\n### Price & plans"));
  for (const [, label] of rowSpecs) assert.ok(markdown.includes(`### ${label}`));
  assert.ok(markdown.includes("- SuperGrok Lite: review needed (checked 2026-11-25; review flagged since 2026-11-27)"));
  assert.ok(markdown.includes("Vendor-level information, not confirmed for this plan: Grok billing value"));
  assert.ok(!markdown.includes("Vendor-level information, not confirmed for this plan: Grok verified price value"));
  assert.ok(markdown.includes("Note: Prepaid top-ups past the weekly pool."));
  assert.ok(markdown.includes("EU: EU price not checked."));
  assert.ok(markdown.includes("Sources: [official source](<https://docs.x.ai/grok>), [official source 2](<https://docs.x.ai/grok/faq>)"));
  const unmarked = compare.agentExport(exportRows, picked, new Set(), "markdown", context);
  assert.ok(unmarked.includes("## My stack at a glance"));
  assert.ok(!unmarked.includes("Explain my AI subscription stack to me as a customer"));
});

test("ChatGPT Codex Cloud tier differences survive grouped Markdown and JSON exports", () => {
  const sources = ["https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan"];
  const details = {
    "ChatGPT Go": "Local Codex CLI/IDE/desktop is included. Codex Cloud is not included with Go.",
    "ChatGPT Plus": "Local Codex CLI/IDE/desktop is included. Codex Cloud is available to eligible Plus accounts, subject to rollout and workspace settings.",
    "ChatGPT Pro 500": "Local Codex CLI/IDE/desktop and Codex Cloud are included.",
  };
  const rows = [{ id: "coding_agent", label: "Coding agent", cells: { chatgpt: {
    tiers: { "ChatGPT Go": "conditional", "ChatGPT Plus": "conditional", "ChatGPT Pro 500": "verified" },
    details,
    status: "conditional",
    verified: false,
    vendorLabel: "ChatGPT",
    value: "Codex local is included on Go, Plus and Pro; Codex Cloud differs by tier.",
    sources,
    checked: "2026-11-28",
  } } }];
  const picked = Object.keys(details).map(name => ({ name, vendor: "chatgpt", selected: true }));
  const context = { exportedAt: "2026-11-28", pageUrl: "https://example.test/subscriptions.html", baselineChecked: "2026-11-25" };
  const data = JSON.parse(compare.agentExport(rows, picked, new Set(), "json", context));
  const groups = data.rows[0].plans;
  const conditional = groups.find(group => group.status === "conditional");
  assert.deepEqual(conditional.plans, ["ChatGPT Go", "ChatGPT Plus"]);
  assert.deepEqual(conditional.details, [
    { plan: "ChatGPT Go", value: details["ChatGPT Go"], scope: "tier" },
    { plan: "ChatGPT Plus", value: details["ChatGPT Plus"], scope: "tier" },
  ]);
  const verified = groups.find(group => group.status === "verified");
  assert.deepEqual(verified.plans, ["ChatGPT Pro 500"]);
  assert.equal(verified.value, details["ChatGPT Pro 500"]);
  assert.match(data.prompt,/Do not browse or ask me to research/);

  const markdown = compare.agentExport(rows, picked, new Set(), "markdown", context);
  assert.ok(markdown.includes("### Coding agent\n- ChatGPT Go, ChatGPT Plus: conditional (checked 2026-11-28)"));
  assert.ok(markdown.includes(`- ChatGPT Go: ${details["ChatGPT Go"]}`));
  assert.ok(markdown.includes(`- ChatGPT Plus: ${details["ChatGPT Plus"]}`));
  assert.ok(markdown.includes(`- ChatGPT Pro 500: verified (checked 2026-11-28)\n  ${details["ChatGPT Pro 500"]}`));
  const row = markdown.slice(markdown.indexOf("### Coding agent"), markdown.indexOf("## Gaps"));
  assert.equal(row.split("https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan").length - 1, 1);
  assert.ok(!markdown.includes("Use exactly four short sections"));
});

test("a marked not-checked gap group comes before an unmarked exclusion group", () => {
  const testRows = [
    { id: "always_on_agent", label: "Always-on agent", cells: { grok: tierCell(["SuperGrok Lite"], "not included") } },
    { id: "coding_agent", label: "Coding agent", cells: { grok: tierCell(["SuperGrok Lite"], "not checked") } },
  ];
  const picked = [{ name: "SuperGrok Lite", vendor: "grok", selected: true }];
  const marked = new Set(["coding_agent"]);
  const comparison = compare(testRows, picked, marked);
  assert.deepEqual(compare.gapGroups(comparison, marked).map(group => [group.title, group.items[0].row.id]), [
    ["Not checked for your plans", "coding_agent"],
    ["Not included in your plans", "always_on_agent"],
  ]);
  const markdown = compare.agentExport(testRows, picked, marked, "markdown");
  const gaps = markdown.slice(markdown.indexOf("## Gaps"));
  assert.ok(gaps.indexOf("- Coding agent (must-have)") < gaps.indexOf("- Always-on agent"));
});


test("markdown export keeps every marked gap before unmarked gaps across buckets", () => {
  const testRows = [
    { id: "cloud_coding_agent", label: "Cloud coding agent", cells: { grok: tierCell(["SuperGrok Lite"], "not checked") } },
    { id: "coding_agent", label: "Coding agent", cells: { grok: tierCell(["SuperGrok Lite"], "not checked") } },
    { id: "always_on_agent", label: "Always-on agent", cells: { grok: tierCell(["SuperGrok Lite"], "not included") } },
  ];
  const picked = [{ name: "SuperGrok Lite", vendor: "grok", selected: true }];
  const marked = new Set(["coding_agent", "always_on_agent"]);
  const markdown = compare.agentExport(testRows, picked, marked, "markdown");
  const gaps = markdown.slice(markdown.indexOf("## Gaps"));
  const coding = gaps.indexOf("- Coding agent (must-have)");
  const alwaysOn = gaps.indexOf("- Always-on agent (must-have)");
  const cloud = gaps.indexOf("- Cloud coding agent");
  assert.ok(coding > -1 && alwaysOn > coding && cloud > alwaysOn, gaps);
  assert.ok(gaps.includes("- Coding agent (must-have) — not checked for your plans"));
  assert.ok(gaps.includes("- Always-on agent (must-have) — not included in your plans"));
});

test("conditional vendor-level values are not presented as confirmed plan terms", () => {
  const testRows = [{ id: "billing_model", label: "Billing model", cells: { grok: {
    tiers: { SuperGrok: "conditional" },
    vendorLabel: "Grok / X",
    value: "Mixed: new X subscriptions plus prepaid top-ups.",
    sources: ["https://docs.x.ai/x-subscription/pricing"],
    checked: "2026-11-25",
  } } }];
  const picked = [{ name: "SuperGrok", vendor: "grok", selected: true }];
  const markdown = compare.agentExport(testRows, picked, new Set(), "markdown");
  assert.ok(markdown.includes("- SuperGrok: conditional (checked 2026-11-25)\n  Vendor-level information, not confirmed for this plan: Mixed: new X subscriptions plus prepaid top-ups."));
});

test("a vendor-level verified cell does not verify legacy entitlements", () => {
  const legacyOnly = [{ ...plans[4], selected: true }];
  const { verified } = compare(rows, legacyOnly, new Set()).owned[0];
  assert.deepEqual(verified, []);
});


test("scan failures and cell check ranges are exported separately", () => {
  const rows = [{ id: "billing_model", label: "Billing model", cells: {
    gemini: {
      tiers: { "Google AI Pro": "verified" }, verified: true, vendorLabel: "Google / Gemini",
      value: "Verified billing value", details: {}, note: "", euNote: "", reviewDate: "",
      sources: ["https://one.google.com/about/plans"], checked: "2026-11-28", scanError: "TimeoutError: slow",
    },
    claude: {
      tiers: { "Claude Pro": "verified" }, verified: true, vendorLabel: "Claude",
      value: "Claude billing value", details: {}, note: "", euNote: "", reviewDate: "",
      sources: ["https://claude.com/pricing"], checked: "2026-11-25", scanError: "",
    },
  } }];
  const picked = [
    { name: "Google AI Pro", vendor: "gemini", selected: true },
    { name: "Claude Pro", vendor: "claude", selected: true },
  ];
  const context = { exportedAt: "2026-11-28", pageUrl: "https://example.test/map", baselineChecked: "2026-11-25" };
  const data = JSON.parse(compare.agentExport(rows, picked, new Set(), "json", context));
  assert.equal(data.source.cellsChecked, "2026-11-25 to 2026-11-28");
  const group = data.rows[0].plans.find(entry => entry.plans.includes("Google AI Pro"));
  assert.equal(group.checked, "2026-11-28");
  assert.equal(group.scanError, "TimeoutError: slow");
  const markdown = compare.agentExport(rows, picked, new Set(), "markdown", context);
  assert.ok(markdown.includes("cells checked 2026-11-25 to 2026-11-28"));
  assert.ok(markdown.includes("- Google AI Pro: verified (checked 2026-11-28)"));
  assert.ok(markdown.includes("Source scan unavailable: TimeoutError: slow"));
});

test("coverage labels explain open and recheck pending states in plain words", () => {
  const base = { kind: "capability", confirmedIn: [], includedWithConditionsIn: [], recheckPendingIn: [], checkAccessFor: [], notIncludedIn: [] };
  const open = compare.coverageMeaning({ ...base, state: "Open", checkAccessFor: ["Claude Pro"] });
  assert.equal(open.label, "Open · not established for your plan");
  assert.match(open.explanation, /do not say your plan includes this\. That is not proof it is missing\./);
  const recheck = compare.coverageMeaning({ ...base, state: "Recheck pending", recheckPendingIn: ["Claude Pro", "Devin Max"],
    recheckFacts: [{ documentedStatus: "verified" }, { documentedStatus: "verified" }] });
  assert.equal(recheck.label, "Recheck pending · confirmed before, check again");
  assert.match(recheck.explanation, /^Confirmed at the last review; since then the official source changed or the vendor posted an update/);
  const conditional = compare.coverageMeaning({ ...base, state: "Recheck pending", recheckPendingIn: ["Claude Pro"],
    recheckFacts: [{ documentedStatus: "conditional" }] });
  assert.match(conditional.label, /included with conditions before/);
  const mixed = compare.coverageMeaning({ ...base, state: "Recheck pending", recheckPendingIn: ["Claude Pro", "Devin Max"],
    recheckFacts: [{ documentedStatus: "conditional" }, { documentedStatus: "verified" }] });
  assert.match(mixed.label, /confirmed before/);
  assert.equal(compare.coverageMeaning({ ...base, state: "Confirmed", confirmedIn: ["Claude Pro"] }).label, "Confirmed in this stack");
  assert.equal(compare.coverageMeaning({ ...base, kind: "terms", state: "Terms documented" }).explanation, "");
});

test("coverage rows summarize which selected plans each status applies to", () => {
  const item = { kind: "capability", confirmedIn: ["Devin Max", "X Premium+"], includedWithConditionsIn: [], recheckPendingIn: ["SuperGrok"],
    checkAccessFor: ["Claude Max"], notIncludedIn: ["ChatGPT Pro 100"] };
  assert.equal(compare.coveragePlans(item),
    "You have this in: Devin Max, X Premium+ · Recheck pending in: SuperGrok · Open for: Claude Max · Not included in: ChatGPT Pro 100");
  assert.equal(compare.coveragePlans({ ...item, kind: "terms", recheckPendingIn: [], checkAccessFor: [], notIncludedIn: [] }), "Documented for: Devin Max, X Premium+");
});
