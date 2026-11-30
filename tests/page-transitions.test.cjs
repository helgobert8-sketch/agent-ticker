const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");
const source = fs.readFileSync(require.resolve("../static/page-transitions.js"), "utf8");
// Passed from the generated page: navigation order has a single source of truth.
const tabs = process.argv[2];
const base = "https://example.com/agent-ticker/";

function browser({ supported = true, reduced = false, navigation = true } = {}) {
  const listeners = {};
  const root = { dataset: {} };
  const window = supported ? { onpageswap: null, onpagereveal: null } : {};
  if (navigation) window.navigation = {};
  vm.runInNewContext(source, {
    window, URL, location: new URL(base),
    document: { documentElement: root, currentScript: { dataset: { tabs } } },
    matchMedia: () => ({ matches: reduced }),
    addEventListener: (name, fn) => { listeners[name] = fn; },
  });
  function reveal(from, to) {
    const activation = from ? { from: { url: new URL(from, base).href }, entry: { url: new URL(to, base).href } } : null;
    window.navigation.activation = activation;
    return send("pagereveal", activation);
  }
  function send(type, activation) {
    let finish;
    const transition = { skipped: false, finished: new Promise(resolve => { finish = resolve; }), skipTransition() { this.skipped = true; } };
    listeners[type]({ viewTransition: transition, activation });
    return { transition, finish };
  }
  return { root, listeners, reveal, send, reduce: () => { reduced = true; } };
}

test("incoming content follows tab order, including jumps, queries and directory home", () => {
  const b = browser();
  for (const [from, to, expected] of [
    ["index.html", "stack-check.html", "right"],
    ["stack-check.html", "subscriptions.html", "right"],
    ["index.html?agent=devin#timeline", "sponsor.html", "right"],
    ["sponsor.html", "stack-check.html", "left"],
    ["subscriptions.html", "./", "left"],
  ]) {
    assert.equal(b.reveal(from, to).transition.skipped, false);
    assert.equal(b.root.dataset.pageDirection, expected);
    assert.equal(b.root.dataset.pagePhase, "incoming");
  }
});

test("outgoing snapshots and back/forward reveals use actual navigation entries", async () => {
  const b = browser();
  const outgoing = b.send("pageswap", { from: { url: base + "index.html" }, entry: { url: base + "stack-check.html" } });
  assert.equal(b.root.dataset.pageDirection, "right");
  assert.equal(b.root.dataset.pagePhase, "outgoing");
  outgoing.finish();
  await Promise.resolve();
  assert.equal(b.root.dataset.pageDirection, undefined);
  assert.equal(b.root.dataset.pagePhase, undefined);
  b.reveal("stack-check.html", "index.html");
  assert.equal(b.root.dataset.pageDirection, "left");
  assert.equal(b.root.dataset.pagePhase, "incoming");
  b.reveal("index.html", "stack-check.html");
  assert.equal(b.root.dataset.pageDirection, "right");
  b.listeners.pagereveal({ viewTransition: null });
  assert.equal(b.root.dataset.pageDirection, undefined);
});

test("direct loads, same tab, daily articles and external origins do not animate", () => {
  const b = browser();
  for (const [from, to] of [[null, "index.html"], ["index.html", "index.html?cat=fix#timeline"],
    ["archive.html", "day-2026-11-30.html"], ["legal.html", "index.html"],
    ["https://elsewhere.example/index.html", "stack-check.html"]]) {
    assert.equal(b.reveal(from, to).transition.skipped, true);
    assert.equal(b.root.dataset.pageDirection, undefined);
  }
});

test("reduced motion is checked on every navigation, not only at startup", () => {
  const b = browser();
  b.reveal("index.html", "stack-check.html");
  b.reduce();
  assert.equal(b.reveal("stack-check.html", "subscriptions.html").transition.skipped, true);
  assert.equal(b.root.dataset.pageDirection, undefined);
  assert.equal(browser({ reduced: true }).reveal("index.html", "stack-check.html").transition.skipped, true);
});

test("unsupported events or Navigation API leave ordinary links untouched", () => {
  assert.deepEqual(browser({ supported: false }).listeners, {});
  assert.deepEqual(browser({ navigation: false }).listeners, {});
});
