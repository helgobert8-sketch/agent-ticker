/* Applied before styles load, so a saved theme does not flash dark blue. */
(() => {
  "use strict";
  const key = "agent-ticker-theme";
  const themes = ["navy", "light", "amber", "forest"];
  const root = document.documentElement;
  const valid = value => themes.includes(value) ? value : "navy";
  let saved;
  try { saved = localStorage.getItem(key); } catch (_) { /* Storage is optional. */ }
  root.dataset.theme = valid(saved);

  document.addEventListener("DOMContentLoaded", () => {
    const picker = document.querySelector(".theme-picker");
    if (!picker) return;
    const buttons = picker.querySelectorAll("[data-theme-choice]");
    const select = theme => {
      root.dataset.theme = valid(theme);
      buttons.forEach(button => button.setAttribute("aria-pressed",
        String(button.dataset.themeChoice === root.dataset.theme)));
    };
    select(root.dataset.theme);
    picker.hidden = false;
    picker.addEventListener("click", event => {
      const button = event.target.closest("[data-theme-choice]");
      if (!button || !picker.contains(button)) return;
      select(button.dataset.themeChoice);
      try { localStorage.setItem(key, root.dataset.theme); } catch (_) { /* Still usable. */ }
    });
    window.addEventListener("storage", event => {
      if (event.key === key || event.key === null) select(event.newValue);
    });
  });
})();
