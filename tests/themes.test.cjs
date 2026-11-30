const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../static/themes.js"), "utf8");

function browser(saved, blocked = false) {
  const events = {};
  const buttons = ["navy", "light", "amber", "forest"].map(theme => ({
    dataset: { themeChoice: theme },
    setAttribute(key, value) { this[key] = value; },
    closest() { return this; },
  }));
  const picker = {
    hidden: true,
    querySelectorAll: () => buttons,
    contains: button => buttons.includes(button),
    addEventListener: (name, callback) => { events[name] = callback; },
  };
  const document = {
    documentElement: { dataset: {} },
    querySelector: () => picker,
    addEventListener: (name, callback) => { events[name] = callback; },
  };
  const writes = [];
  vm.runInNewContext(source, {
    document,
    window: { addEventListener: (name, callback) => { events[name] = callback; } },
    localStorage: {
      getItem() { if (blocked) throw new Error("blocked"); return saved; },
      setItem(key, value) { if (blocked) throw new Error("blocked"); writes.push([key, value]); },
    },
  });
  return { document, picker, buttons, events, writes };
}

test("navy is the default and only known saved themes apply before DOM ready", () => {
  for (const [saved, expected] of [[null, "navy"], ["untrusted", "navy"], ["light", "light"], ["amber", "amber"], ["forest", "forest"]]) {
    const b = browser(saved);
    assert.equal(b.document.documentElement.dataset.theme, expected);
    assert.equal(b.picker.hidden, true);
    b.events.DOMContentLoaded();
    assert.equal(b.picker.hidden, false);
    assert.equal(b.buttons.filter(button => button["aria-pressed"] === "true").length, 1);
    assert.equal(b.buttons.find(button => button["aria-pressed"] === "true").dataset.themeChoice, expected);
    assert.deepEqual(b.writes, []);
  }
});

test("selecting a theme saves only the local preference and updates pressed state", () => {
  const b = browser("navy");
  b.events.DOMContentLoaded();
  b.events.click({ target: b.buttons[3] });
  assert.equal(b.document.documentElement.dataset.theme, "forest");
  assert.equal(b.buttons[3]["aria-pressed"], "true");
  assert.equal(b.buttons[0]["aria-pressed"], "false");
  assert.deepEqual(b.writes, [["agent-ticker-theme", "forest"]]);
});

test("blocked storage does not break switching", () => {
  const b = browser("light", true);
  assert.equal(b.document.documentElement.dataset.theme, "navy");
  b.events.DOMContentLoaded();
  assert.doesNotThrow(() => b.events.click({ target: b.buttons[2] }));
  assert.equal(b.document.documentElement.dataset.theme, "amber");
});

test("another tab can update or clear the theme without writing it again", () => {
  const b = browser("forest");
  b.events.DOMContentLoaded();
  b.events.storage({ key: "agent-ticker-theme", newValue: "light" });
  assert.equal(b.document.documentElement.dataset.theme, "light");
  b.events.storage({ key: null, newValue: null });
  assert.equal(b.document.documentElement.dataset.theme, "navy");
  assert.deepEqual(b.writes, []);
});
