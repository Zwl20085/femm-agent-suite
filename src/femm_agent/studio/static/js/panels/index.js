// The left pane shows the active tab's inputs: a setup tab's panel, or the job history on a result tab.
// A panel is rebuilt when the tab or the template's schema changes (its rows are per template).

import { clear } from "../dom.js";
import { tabById } from "../tabs.js";
import { geometryPanel, materialsPanel, windingPanel, operationPanel } from "./model.js";
import { calculationPanel } from "./calculation.js";
import { historyPanel } from "./history.js";

const PANELS = { geometry: geometryPanel, materials: materialsPanel, winding: windingPanel, operation: operationPanel,
  calculation: calculationPanel };

export function mountLeft(root, ctx) {
  const { store } = ctx;
  let current = { key: null, destroy: null };

  function render(st) {
    const t = tabById(st.activeTab);
    const results = t && t.group === "results";
    const key = results ? "history" : `${st.activeTab}:${st.template}:${st.schema ? "s" : "-"}`;
    if (key === current.key) return;
    if (current.destroy) current.destroy();
    clear(root);
    const make = results ? historyPanel : PANELS[st.activeTab] || geometryPanel;
    current = { key, destroy: make(root, ctx) };
    root.scrollTop = 0;
  }

  store.subscribe(["activeTab", "template", "schema"], render);
  render(store.get());
}
