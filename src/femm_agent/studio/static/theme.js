/* FEMM Studio theme, loaded synchronously in <head> so it runs before the first paint: resolves the
   chosen theme (light | dark | system) to data-theme="light" | "dark" on <html>, so base.css needs
   one dark token block and the page never flashes the wrong theme. "system" follows the OS setting
   live. The choice is remembered in localStorage when the browser allows it (else for this page
   only). js/shell/topbar.js drives it through window.femmTheme and listens for the "femm-theme" event. */
"use strict";
(function () {
  var KEY = "femmStudioTheme";
  var root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var cur = "system";
  try {
    var saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") cur = saved;
  } catch (e) { /* storage blocked: system until the user picks one */ }

  function resolved() { return cur === "light" || cur === "dark" ? cur : (mq && mq.matches ? "dark" : "light"); }
  function apply() {
    root.setAttribute("data-theme", resolved());
    root.setAttribute("data-theme-choice", cur);
    try { document.dispatchEvent(new CustomEvent("femm-theme", { detail: { choice: cur, theme: resolved() } })); } catch (e) { /* old browser */ }
  }
  function set(choice) {
    cur = choice === "light" || choice === "dark" ? choice : "system";
    try { if (cur === "system") localStorage.removeItem(KEY); else localStorage.setItem(KEY, cur); } catch (e) { /* not remembered */ }
    apply();
  }
  apply();
  if (mq) {
    var onChange = function () { if (cur === "system") apply(); };
    if (mq.addEventListener) mq.addEventListener("change", onChange);
    else if (mq.addListener) mq.addListener(onChange);
  }
  window.femmTheme = { choice: function () { return cur; }, theme: resolved, set: set };
})();
