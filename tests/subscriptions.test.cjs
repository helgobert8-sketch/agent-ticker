const assert = require("node:assert/strict");
const test = require("node:test");
const compare = require("../static/subscriptions.js");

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
  assert.equal(result.capabilityCount, 3);
  assert.deepEqual(result.terms.map(row => row.row.id), ["price_plans", "billing_model"]);
  assert.deepEqual(result.gaps.map(row => row.row.id), ["always_on_agent"]);
  assert.deepEqual(result.notIncludedGaps.map(row => row.row.id), ["always_on_agent"]);
  assert.equal(compare.summaryText(2, result), "2 plans picked · Verified in two or more of them: none yet (0 of 3 capabilities)");
});

test("summary names overlapping capabilities and explains a single pick", () => {
  const capability = id => ({ id, label: { top_model_access: "Top model access", coding_agent: "Coding agent", always_on_agent: "Always-on agent" }[id], cells: {
    a: tierCell(["A Pro"], "verified", true),
    b: tierCell(["B Pro"], id === "top_model_access" ? "not checked" : "verified", true),
    c: tierCell(["C Pro"], id === "top_model_access" ? "not checked" : "verified", true),
  } });
  const capabilityRows = ["top_model_access", "coding_agent", "always_on_agent"].map(capability);
  const picks = ["A Pro", "B Pro", "C Pro"].map((name, index) => ({ name, vendor: "abc"[index], selected: true }));
  const result = compare(capabilityRows, picks, new Set());
  assert.equal(compare.summaryText(1, result), "1 plan picked. Pick a second one to see where they overlap.");
  assert.equal(compare.summaryText(3, result), "3 plans picked · Verified in two or more of them: Coding agent, Always-on agent (2 of 3 capabilities)");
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
  const { gaps } = compare(rows, plans, new Set(["coding"]));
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

test("picking only SuperGrok Lite leaves top model access and coding agent gaps", () => {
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
  assert.deepEqual(gaps.map(result => result.row.id), ["top_model_access", "coding_agent"]);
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

test("agent exports include coverage, must-haves and unchecked gaps with cited evidence", () => {
  const picked = [{ name: "SuperGrok Lite", vendor: "grok", selected: true }];
  const sources = ["https://docs.x.ai/grok", "https://docs.x.ai/grok/faq"];
  const checked = "2026-11-25";
  const proof = status => ({ ...tierCell(["SuperGrok Lite"], status), sources, checked });
  const rows = [
    { id: "usage", label: "Usage limits", cells: { grok: proof("conditional") } },
    { id: "price_plans", label: "Price & plans", cells: { grok: proof("not checked") } },
    { id: "coding", label: "Coding agent", cells: { grok: proof("not checked") } },
  ];
  const marked = new Set(["coding"]);
  const data = JSON.parse(compare.agentExport(rows, picked, marked, "json"));
  assert.deepEqual(data.pickedPlans, ["SuperGrok Lite"]);
  assert.deepEqual(data.mustHaves, ["Coding agent"]);
  assert.deepEqual(data.coverage, [{ row: "Usage limits", plans: [
    { plan: "SuperGrok Lite", status: "conditional", sources, checked },
  ] }]);
  assert.deepEqual(data.gaps, [
    { row: "Price & plans", mustHave: false, picked: [
      { plan: "SuperGrok Lite", status: "not checked", sources, checked },
    ], alternatives: [] },
    { row: "Coding agent", mustHave: true, picked: [
      { plan: "SuperGrok Lite", status: "not checked", sources, checked },
    ], alternatives: [] },
  ]);
  const markdown = compare.agentExport(rows, picked, marked, "markdown");
  assert.ok(markdown.includes("## Coverage\n- Usage limits: SuperGrok Lite — conditional"));
  assert.ok(markdown.includes("## Gaps\n- Price & plans"));
  assert.ok(markdown.includes("- Coding agent (must-have)"));
  assert.ok(markdown.includes("not checked, [official source](<https://docs.x.ai/grok>), [official source 2](<https://docs.x.ai/grok/faq>), checked 2026-11-25"));
  assert.ok(markdown.includes("Check my marked gaps first, then the others. Cite current original sources and distinguish documented product feature, plan entitlement and unknown usage."));
  const unmarked = compare.agentExport(rows, picked, new Set(), "markdown");
  assert.ok(unmarked.includes("Check the gaps listed. Cite current original sources"));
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
});

test("a vendor-level verified cell does not verify legacy entitlements", () => {
  const legacyOnly = [{ ...plans[4], selected: true }];
  const { verified } = compare(rows, legacyOnly, new Set()).owned[0];
  assert.deepEqual(verified, []);
});
