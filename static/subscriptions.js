(function () {
  "use strict";

  const CAPABILITY_ROWS = new Set(["top_model_access", "coding_agent", "always_on_agent"]);
  const TERM_ROWS = new Set(["price_plans", "billing_model", "usage_limits"]);

  function rowKind(row) {
    if (row.kind) return row.kind;
    if (TERM_ROWS.has(row.id)) return "terms";
    if (CAPABILITY_ROWS.has(row.id)) return "capability";
    return "capability";
  }

  function planStatus(plan, row) {
    const cell = row.cells[plan.vendor];
    const status = cell?.tiers[plan.name] ?? "not checked";
    return status === "verified" && !cell.verified ? "review needed" : status;
  }

  function coverage(row, plans) {
    return {
      row,
      verified: plans.filter(plan => planStatus(plan, row) === "verified"),
      conditional: plans.filter(plan => planStatus(plan, row) === "conditional"),
    };
  }

  function vendorLabel(plan, row) {
    return row.cells[plan.vendor]?.vendorLabel || plan.vendorLabel || plan.vendor;
  }

  function shortPlanName(plan, row) {
    const label = vendorLabel(plan, row);
    return plan.name.startsWith(label + " ") ? plan.name.slice(label.length + 1) : plan.name;
  }

  function alternativeSummary(row, evidence) {
    const grouped = new Map();
    for (const plan of evidence) {
      if (!grouped.has(plan.vendor)) grouped.set(plan.vendor, []);
      grouped.get(plan.vendor).push(plan);
    }
    return Array.from(grouped, ([vendor, plans]) => {
      const cell = row.cells[vendor] || {};
      const total = Object.keys(cell.tiers || {}).length;
      const names = plans.map(plan => shortPlanName(plan, row));
      const scope = total > 2 && plans.length === total ? `all ${total} plans` : names.join(", ");
      return `${vendorLabel(plans[0], row)}: ${scope}`;
    }).join(" · ");
  }

  function compare(rows, plans, priorities) {
    const selected = plans.filter(plan => plan.selected);
    const others = plans.filter(plan => !plan.selected);
    const owned = rows.map(row => ({ ...coverage(row, selected), evidence: selected }));
    const capabilities = owned.filter(result => rowKind(result.row) === "capability");
    const terms = owned.filter(result => rowKind(result.row) === "terms");
    const gaps = capabilities.filter(result => !result.verified.length && !result.conditional.length).map(({ row }) => {
      const result = coverage(row, others);
      const evidence = [...result.verified, ...result.conditional];
      const pickedStatuses = selected.map(plan => planStatus(plan, row));
      return {
        ...result,
        evidence,
        pickedEvidence: selected,
        bucket: pickedStatuses.includes("not included") ? "notIncluded" : "notChecked",
        alternativeSummary: alternativeSummary(row, evidence),
      };
    });
    gaps.sort((a, b) => Number(priorities.has(b.row.id)) - Number(priorities.has(a.row.id)));
    const overlapping = capabilities.filter(result => result.verified.length >= 2);
    return {
      owned,
      capabilities,
      terms,
      gaps,
      notIncludedGaps: gaps.filter(result => result.bucket === "notIncluded"),
      notCheckedGaps: gaps.filter(result => result.bucket === "notChecked"),
      overlap: overlapping.length,
      overlapRows: overlapping.map(result => result.row.label),
      capabilityCount: capabilities.length,
    };
  }

  function evidenceCards(row, evidence) {
    const grouped = new Map();
    for (const plan of evidence) {
      if (!grouped.has(plan.vendor)) grouped.set(plan.vendor, []);
      grouped.get(plan.vendor).push(plan);
    }
    return Array.from(grouped, ([vendor, plans]) => ({
      card: row.cells[vendor].card.cloneNode(true),
      plans,
    }));
  }

  function summaryText(count, comparison) {
    if (count === 1) return "1 plan picked. Pick a second one to see where they overlap.";
    const names = comparison.overlapRows.join(", ") || "none yet";
    return `${count} plans picked · Verified in two or more of them: ${names} (${comparison.overlap} of ${comparison.capabilityCount} capabilities)`;
  }

  function agentExport(rows, plans, marked, format) {
    const { owned } = compare(rows, plans, marked);
    const others = plans.filter(plan => !plan.selected);
    const exportGaps = owned.filter(result => !result.verified.length && !result.conditional.length).map(({ row }) => {
      const result = coverage(row, others);
      return { row, evidence: [...result.verified, ...result.conditional] };
    });
    exportGaps.sort((a, b) => Number(marked.has(b.row.id)) - Number(marked.has(a.row.id)));
    const entries = (row, evidence) => evidence.map(plan => {
      const { sources, checked } = row.cells[plan.vendor];
      return { plan: plan.name, status: planStatus(plan, row), sources, checked };
    });
    const data = {
      pickedPlans: plans.filter(plan => plan.selected).map(plan => plan.name),
      mustHaves: rows.filter(row => marked.has(row.id)).map(row => row.label),
      coverage: owned.filter(result => result.verified.length || result.conditional.length).map(result => ({
        row: result.row.label,
        plans: entries(result.row, [...result.verified, ...result.conditional]),
      })),
      gaps: exportGaps.map(({ row, evidence }) => ({
        row: row.label,
        mustHave: marked.has(row.id),
        picked: entries(row, plans.filter(plan => plan.selected)),
        alternatives: entries(row, evidence),
      })),
    };
    if (format === "json") return JSON.stringify(data, null, 2);
    const reference = entry => {
      const links = entry.sources.map((url, index) => `[official source${index ? " " + (index + 1) : ""}](<${url}>)`);
      return `${entry.plan} — ${entry.status}, ${links.join(", ")}, checked ${entry.checked}`;
    };
    const coverageLines = data.coverage.map(item =>
      `- ${item.row}: ${item.plans.map(reference).join("; ")}`);
    const missing = data.gaps.flatMap(item => [
      `- ${item.row}${item.mustHave ? " (must-have)" : ""}`,
      ...item.picked.map(entry => `  - Picked: ${reference(entry)}`),
      ...item.alternatives.map(entry => `  - Other plan: ${reference(entry)}`),
    ]);
    return [
      "# Agent-Ticker stack check",
      "",
      `**Picked plans:** ${data.pickedPlans.join(", ")}`,
      `**Must-haves:** ${data.mustHaves.join(", ") || "None marked"}`,
      "",
      "## Coverage",
      ...(coverageLines.length ? coverageLines : ["- None documented for these plans."]),
      "",
      "## Gaps",
      ...(missing.length ? missing : ["- None: verified or conditional coverage in every row."]),
      "",
      `**Suggested prompt:** ${marked.size ? "Check my marked gaps first, then the others" : "Check the gaps listed"}. Cite current original sources and distinguish documented product feature, plan entitlement and unknown usage.`,
    ].join("\n");
  }

  if (typeof module !== "undefined") {
    module.exports = compare;
    module.exports.evidenceCards = evidenceCards;
    module.exports.agentExport = agentExport;
    module.exports.planStatus = planStatus;
    module.exports.alternativeSummary = alternativeSummary;
    module.exports.summaryText = summaryText;
    module.exports.gapGroups = gapGroups;
    return;
  }

  const controls = document.querySelector("#stack-controls");
  const plans = [...controls.querySelectorAll("[data-plan]")];
  const priorities = [...controls.querySelectorAll("[data-priority]")];
  const results = document.querySelector("#stack-results");
  const summary = document.querySelector("#stack-summary");
  const copy = document.querySelector("#stack-copy");
  const format = document.querySelector("#stack-format");
  const copyStatus = document.querySelector("#stack-copy-status");
  const output = document.querySelector("#stack-copy-output");
  const preview = document.querySelector("#stack-copy-preview");
  const rows = [...document.querySelectorAll(".map-row")].map(el => ({
    id: el.id,
    label: el.dataset.label,
    kind: el.dataset.kind,
    cells: Object.fromEntries([...el.querySelectorAll(".map-cell")].map(card => [card.dataset.vendor, {
      card,
      tiers: JSON.parse(card.dataset.tierEvidence),
      verified: card.dataset.verified === "true",
      vendorLabel: card.querySelector("h3")?.textContent || card.dataset.vendor,
      sources: [...card.querySelectorAll("[data-map-source]")].map(link => link.getAttribute("href")),
      checked: card.querySelector("[data-map-checked]").textContent,
    }])),
  }));

  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function rowDetails(result, marked) {
    const { row, verified, conditional, evidence } = result;
    const statusEvidence = result.pickedEvidence || evidence;
    const labels = [
      verified.length && `verified: ${verified.map(plan => plan.name).join(", ")}`,
      conditional.length && `conditional: ${conditional.map(plan => plan.name).join(", ")}`,
      ...["not checked", "not included", "review needed"].map(status => {
        const names = statusEvidence.filter(plan => planStatus(plan, row) === status).map(plan => plan.name);
        return names.length && `${status}: ${names.join(", ")}`;
      }),
    ].filter(Boolean);
    const status = " — " + (labels.join(" · ") || "no verified or conditional coverage");
    const alternatives = result.alternativeSummary ? ` · Alternatives: ${result.alternativeSummary}` : "";
    const details = node("details", null, "stack-row");
    details.append(node("summary", row.label + status + alternatives + (marked ? " · Matters to me" : "")));
    const cards = node("div", null, "stack-evidence");
    for (const { card, plans } of evidenceCards(row, evidence)) {
      card.querySelector("h3").after(node("p", plans.map(plan => plan.name).join(", "), "stack-plan-label"));
      if (plans.some(plan => planStatus(plan, row) !== "verified")) {
        card.append(node("small", "Vendor-level source and notes; see the status for your tier above."));
      }
      cards.append(card);
    }
    if (!evidence.length) cards.append(node("p", "No other plan has an offer documented here."));
    details.append(cards);
    return details;
  }

  function inputs() {
    const marked = new Set(priorities.filter(box => box.checked).map(box => box.dataset.priority));
    const picked = plans.map(box => ({
      name: box.value, vendor: box.dataset.vendor, selected: box.checked,
    }));
    return { marked, picked };
  }

  function resetExport() {
    preview.hidden = true;
    output.value = "";
    copyStatus.textContent = "";
  }

  function gapGroups(comparison, marked) {
    return [
      { title: "Not included in your plans", items: comparison.notIncludedGaps },
      { title: "Not checked for your plans", items: comparison.notCheckedGaps },
    ].filter(group => group.items.length).sort((a, b) =>
      Number(b.items.some(result => marked.has(result.row.id))) -
      Number(a.items.some(result => marked.has(result.row.id))));
  }

  function gapGroup(title, items, marked) {
    const section = node("section", null, "stack-gap-group");
    section.append(node("h4", title));
    section.append(...items.map(result => rowDetails(result, marked.has(result.row.id))));
    return section;
  }

  function render() {
    const { marked, picked } = inputs();
    priorities.forEach(box => { box.disabled = !box.checked && marked.size >= 3; });
    document.querySelector("#priority-count").textContent = `${marked.size} of 3`;
    const count = picked.filter(plan => plan.selected).length;
    results.hidden = !count;
    copy.disabled = !count;
    resetExport();
    if (!count) {
      summary.textContent = "Pick at least one plan to see your stack.";
      return;
    }
    const comparison = compare(rows, picked, marked);
    summary.textContent = summaryText(count, comparison);
    document.querySelector("#stack-terms").replaceChildren(...(comparison.terms.length
      ? comparison.terms.map(result => rowDetails(result, false))
      : [node("p", "No terms rows are available in this build.")]));
    document.querySelector("#stack-owned").replaceChildren(...comparison.capabilities.map(result => rowDetails(result, false)));
    const gapNodes = comparison.gaps.length
      ? gapGroups(comparison, marked).map(group => gapGroup(group.title, group.items, marked))
      : [node("p", "Your picked plans have verified or conditional coverage in every agent capability.")];
    document.querySelector("#stack-gaps").replaceChildren(...gapNodes);
  }

  copy.addEventListener("click", async () => {
    const { picked, marked } = inputs();
    const text = agentExport(rows, picked, marked, format.value);
    output.value = text;
    preview.hidden = false;
    try {
      await navigator.clipboard.writeText(text);
      if (output.value === text) copyStatus.textContent = "Copied.";
    } catch {
      if (output.value !== text) return;
      copyStatus.textContent = "Clipboard unavailable. Copy the selected text below.";
      output.focus();
      output.select();
    }
  });
  controls.addEventListener("change", render);
  controls.hidden = false;
  render();
})();
