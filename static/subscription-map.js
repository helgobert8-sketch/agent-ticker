(function () {
  const categories = [...document.querySelectorAll("details.map-category")];
  const controls = document.querySelector(".map-category-controls");
  if (controls) {
    controls.hidden = false;
    controls.addEventListener("click", event => {
      const button = event.target.closest("[data-map-open]");
      if (!button || !controls.contains(button)) return;
      categories.forEach(category => { category.open = button.dataset.mapOpen === "true"; });
    });
  }

  function revealHash() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); }
    catch (_) { return; }
    const target = document.getElementById(id);
    if (!target) return;
    let opened = false;
    for (let element = target; element; element = element.parentElement) {
      if (element.tagName === "DETAILS") {
        element.open = true;
        opened = true;
      }
    }
    if (opened) target.scrollIntoView({ block: "start" });
  }

  revealHash();
  addEventListener("hashchange", revealHash);
  // Re-clicking a category whose hash is already active emits no hashchange.
  document.querySelectorAll('a[href^="#"]').forEach(link => {
    link.addEventListener("click", event => {
      if (!event.defaultPrevented && !event.button && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && link.hash === location.hash) revealHash();
    });
  });
})();
