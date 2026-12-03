// The workflow ribbon under the top bar: Setup tabs then Results tabs (ARIA tabs, roving tabindex, arrow
// keys / Home / End). A result tab the selected job cannot fill is dimmed (aria-disabled) with the reason
// as its tooltip; with a result it carries a badge (verdict or count). Setup tabs badge their changed and
// to-fix parameter counts.

import { el } from "../dom.js";
import { TABS, tabById, resultAvailability, setupCounts, nextTabIndex } from "../tabs.js";

export function mountRibbon(root, ctx) {
  const { store } = ctx;
  const list = el("div", { class: "ribbon-tabs", role: "tablist", "aria-label": "Workflow" });
  const buttons = [];
  let group = null;
  for (const t of TABS) {
    if (t.group !== group) {
      if (group) list.append(el("span", { class: "ribbon-sep", "aria-hidden": "true" }));
      list.append(el("span", { class: "ribbon-group", "aria-hidden": "true", text: t.group === "setup" ? "Setup" : "Results" }));
      group = t.group;
    }
    const b = el("button", { type: "button", role: "tab", id: "tab-" + t.id, class: "rtab " + t.group, "data-tab": t.id,
      "aria-selected": "false", "aria-controls": "centre pane-left", tabindex: "-1" },
    el("span", { class: "rtab-title", text: t.title }), el("span", { class: "rbadge", hidden: true }));
    b.addEventListener("click", () => activate(t.id, true));
    b.addEventListener("keydown", (e) => {
      const i = buttons.indexOf(b);
      const j = nextTabIndex(e.key, i, buttons.length);
      if (j === null) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); activate(t.id, true); }
        return;
      }
      e.preventDefault();
      buttons[j].focus();
      activate(buttons[j].dataset.tab, false);
    });
    buttons.push(b);
    list.append(b);
  }
  root.append(list);

  /** Switch tab. A dimmed result tab is not switched to by a click, nor when arrowed onto. */
  function activate(id, fromClick) {
    const b = buttons.find((x) => x.dataset.tab === id);
    if (!b || b.getAttribute("aria-disabled") === "true") {
      if (fromClick && b) b.focus();
      return;
    }
    store.set({ activeTab: id, colourMode: tabById(id).mode || store.get().colourMode });
  }

  function render(st) {
    const avail = resultAvailability(st.result, st.selectedId ? st.live[st.selectedId] : null);
    const counts = setupCounts(st.schema, st.values, st.errors);
    for (const b of buttons) {
      const id = b.dataset.tab;
      const t = tabById(id);
      const on = id === st.activeTab;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
      const badgeEl = b.querySelector(".rbadge");
      if (t.group === "results") {
        const a = avail[id];
        b.setAttribute("aria-disabled", a.ok || on ? "false" : "true");
        b.title = a.ok ? `${t.title}${a.badge ? ` (${a.badge})` : ""}` : a.reason;
        badgeEl.hidden = !(a.ok && a.badge);
        badgeEl.textContent = a.badge || "";
        badgeEl.className = "rbadge" + (a.verdict ? " v-" + a.verdict : "");
      } else {
        const c = counts[id];
        badgeEl.hidden = !(c.invalid || c.changed);
        badgeEl.textContent = c.invalid ? `${c.invalid} to fix` : String(c.changed);
        badgeEl.className = "rbadge" + (c.invalid ? " v-FAIL" : " changed");
        b.title = c.invalid ? `${t.title}: ${c.invalid} field${c.invalid > 1 ? "s" : ""} to fix`
          : c.changed ? `${t.title}: ${c.changed} changed from default` : t.title;
      }
    }
    const centre = document.getElementById("centre");
    if (centre) centre.setAttribute("aria-labelledby", "tab-" + st.activeTab);
  }

  store.subscribe(["activeTab", "result", "live", "selectedId", "schema", "values", "errors"], render);
  render(store.get());
  return { activate };
}
