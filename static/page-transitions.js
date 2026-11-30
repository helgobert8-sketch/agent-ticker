(function () {
  // Keep real document navigation, including history, links and page scripts.
  // Register in the head so pagereveal can customize the first rendered frame.
  if (!("onpageswap" in window) || !("onpagereveal" in window) || !window.navigation) return;
  var root = document.documentElement;
  var tabs = document.currentScript.dataset.tabs.split(",").map(function (path) {
    return new URL(path, location.href).pathname;
  });

  function tabIndex(href) {
    var url = new URL(href);
    if (url.origin !== location.origin) return -1;
    return tabs.indexOf(url.pathname.replace(/\/$/, "/index.html"));
  }

  function clear() {
    delete root.dataset.pageDirection;
    delete root.dataset.pagePhase;
  }

  function prepare(transition, activation, phase) {
    clear();
    if (!transition) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || !activation || !activation.from || !activation.entry) {
      transition.skipTransition();
      return;
    }
    var from = tabIndex(activation.from.url);
    var to = tabIndex(activation.entry.url);
    // Direct loads, daily articles, anchors and non-tab pages switch normally.
    if (from < 0 || to < 0 || from === to) {
      transition.skipTransition();
      return;
    }
    root.dataset.pageDirection = to > from ? "right" : "left";
    root.dataset.pagePhase = phase;
    // Do not leave direction state behind in the back/forward cache.
    transition.finished.then(clear, clear);
  }

  addEventListener("pageswap", function (event) {
    prepare(event.viewTransition, event.activation, "outgoing");
  });
  addEventListener("pagereveal", function (event) {
    prepare(event.viewTransition, window.navigation.activation, "incoming");
  });
})();
