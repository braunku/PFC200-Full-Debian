"use strict";
// Runs before the page is drawn, so that it does not flash in the wrong colours.
const Theme = {
  get() { try { return localStorage.getItem("theme") || "system"; } catch { return "system"; } },
  set(t) { try { localStorage.setItem("theme", t); } catch { } this.apply(); },
  apply() { const t = this.get(); document.documentElement.dataset.theme = t === "system" ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : t; },
};
Theme.apply(); matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => Theme.apply());
