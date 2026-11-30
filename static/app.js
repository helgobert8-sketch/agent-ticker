(function () {
  var state = { agents: [], cats: [] };
  var chips = document.querySelectorAll(".filters .chip");
  function list(value) {
    return value ? value.split(",").filter(Boolean) : [];
  }
  function toggle(values, value) {
    return values.indexOf(value) < 0 ? values.concat(value) : values.filter(function (v) { return v !== value; });
  }
  function apply() {
    document.querySelectorAll("#timeline .item").forEach(function (el) {
      var older = !!el.closest("[data-older]");
      var catOk = state.cats.indexOf(el.dataset.cat) >= 0 && !(older && el.dataset.cat === "feature");
      var ok = (!state.agents.length || state.agents.indexOf(el.dataset.agent) >= 0) && (!state.cats.length || catOk || (el.hasAttribute("data-admin") && state.cats.indexOf("admin") >= 0));
      el.classList.toggle("hidden", !ok);
    });
    var note = document.getElementById("stale-note");
    if (note) note.textContent = state.agents.map(function (agent) {
      var card = document.querySelector('.card[data-jump="' + agent + '"]');
      return card && card.dataset.stale ? card.dataset.stale : "";
    }).filter(Boolean).join(" ");
    var reachBack = state.cats.some(function (c) { return c !== "feature"; });
    document.querySelectorAll("#timeline .day").forEach(function (d) {
      d.classList.toggle("hidden", (!reachBack && d.hasAttribute("data-older")) || !d.querySelector(".item:not(.hidden)"));
    });
    var empty = document.getElementById("filter-empty");
    if (empty) empty.hidden = !(state.agents.length || state.cats.length) || !!document.querySelector("#timeline .day:not(.hidden) .item:not(.hidden)");
    chips.forEach(function (c) {
      var on = c.hasAttribute("data-all") ? !state.agents.length && !state.cats.length : c.dataset.agent ? state.agents.indexOf(c.dataset.agent) >= 0 : state.cats.indexOf(c.dataset.cat) >= 0;
      c.classList.toggle("on", on);
      c.setAttribute("aria-pressed", String(on));
    });
  }
  function remember() {
    var q = new URLSearchParams();
    if (state.agents.length) q.set("agent", state.agents.join(","));
    if (state.cats.length) q.set("cat", state.cats.join(","));
    var search = q.toString();
    history.replaceState(null, "", location.pathname + (search ? "?" + search.replace(/%2C/g, ",") : "") + location.hash);
  }
  chips.forEach(function (c) {
    c.setAttribute("aria-pressed", String(c.classList.contains("on")));
    c.addEventListener("click", function () {
      if (c.hasAttribute("data-all")) state = { agents: [], cats: [] };
      else if (c.dataset.agent) state.agents = toggle(state.agents, c.dataset.agent);
      else state.cats = toggle(state.cats, c.dataset.cat);
      apply();
      remember();
    });
  });
  var q = new URLSearchParams(location.search);
  if (q.get("agent") || q.get("cat")) {
    state = { agents: list(q.get("agent")), cats: list(q.get("cat")) };
    apply();
  }
  document.querySelectorAll("[data-copy]").forEach(function (b) {
    b.addEventListener("click", function () {
      var label = b.textContent;
      navigator.clipboard.writeText(b.dataset.copy).then(function () {
        b.textContent = "Copied";
        setTimeout(function () { b.textContent = label; }, 1500);
      });
    });
  });
  document.querySelectorAll("[data-jump]").forEach(function (a) {
    a.addEventListener("click", function (ev) {
      ev.preventDefault();
      state = { agents: [a.dataset.jump], cats: [] };
      apply();
      history.replaceState(null, "", "?agent=" + a.dataset.jump + "#timeline");
      var top = document.querySelector(".filters").getBoundingClientRect().top + scrollY - document.querySelector("header").offsetHeight - 12;
      scrollTo({ top: top, behavior: "smooth" });
    });
  });
  var line = document.querySelector(".sponsor-line");
  var navLink = document.querySelector("nav a");
  function split() {
    var wrap = line.querySelector(".wrap");
    var left = wrap.getBoundingClientRect().left + parseFloat(getComputedStyle(wrap).paddingLeft);
    line.style.setProperty("--split", Math.max(0, navLink.getBoundingClientRect().left - left - 14) + "px");
  }
  if (line && navLink) { split(); addEventListener("resize", split); }
  var groups = line ? Array.prototype.filter.call(line.querySelectorAll(".sl-rot"), function (g) { return g.children.length > 1; }) : [];
  if (groups.length && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var at = 0;
    line.classList.add("rotating");
    line.querySelectorAll(".sl-rot > :first-child").forEach(function (e) { e.classList.add("on"); });
    setInterval(function () {
      if (document.hidden || line.matches(":hover") || line.contains(document.activeElement)) return;
      at++;
      groups.forEach(function (g) {
        g.children[(at - 1) % g.children.length].classList.remove("on");
        g.children[at % g.children.length].classList.add("on");
      });
    }, 5000);
  }
})();
