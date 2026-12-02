// Top bar: product name and version, the template / model in the form, the backend pill (label from
// /api/backend; a synthetic backend reads SYNTHETIC), the theme toggle and the doctor banner.

import { $, el, fill, badge } from "../dom.js";

export function mountTopbar(ctx) {
  const { store } = ctx;
  const pill = $("#backend");
  const theme = $("#theme");

  function themeLabel() {
    const c = window.femmTheme ? window.femmTheme.choice() : "system";
    const t = window.femmTheme ? window.femmTheme.theme() : "light";
    theme.textContent = "theme: " + c + (c === "system" ? ` (${t})` : "");
    store.set({ theme: t });
  }
  theme.addEventListener("click", () => {
    if (!window.femmTheme) return;
    const c = window.femmTheme.choice();
    window.femmTheme.set(c === "system" ? "light" : c === "light" ? "dark" : "system");
  });
  document.addEventListener("femm-theme", themeLabel);
  themeLabel();

  function render(st) {
    $("#version").textContent = st.status ? "v" + st.status.version : "";
    const b = st.backend || (st.status && st.status.backend) || null;
    if (!st.status) {
      pill.textContent = st.token ? "checking backend…" : "no token: open the address femm-studio printed";
      pill.className = "pill" + (st.token ? "" : " bad");
    } else {
      const label = b ? b.label : "backend";
      pill.textContent = `${label}${st.status.available ? "" : " · not available"}`;
      pill.className = "pill " + (st.status.available ? "ok" : "bad") + (b && b.synthetic ? " synthetic" : "");
      pill.title = b && b.synthetic ? "SYNTHETIC backend: every number is made up for UI work, not a finite-element solution"
        : `solver backend ${b ? b.name : ""}`;
      if (b && b.synthetic) pill.append(el("span", { class: "synth-tag", text: "SYNTHETIC" }));
    }
    const title = st.schema ? st.schema.title || st.template : st.template || "";
    $("#model-name").textContent = title || "no model";
    $("#model-name").title = st.template ? `template ${st.template}` : "";
    renderDoctor(st);
  }

  function renderDoctor(st) {
    const box = $("#doctor");
    const doc = st.status && !st.status.available ? st.status.doctor : null;
    if (!doc) { box.hidden = true; return; }
    const label = (st.backend && st.backend.label) || "The solver";
    const rows = (doc.checks || []).filter((c) => c.status !== "PASS").map((c) => el("tr", {},
      el("td", {}, badge(c.status === "FAIL" ? "FAIL" : "CHECK")), el("td", { class: "mono", text: c.name }),
      el("td", { text: c.detail }), el("td", { class: "muted", text: c.fix ? "fix: " + c.fix : "" })));
    fill(box, el("h2", { text: `${label} is not available: the forms work, preview and run need it` }), el("table", {}, ...rows));
    box.hidden = false;
  }

  store.subscribe(["status", "backend", "schema", "template", "token"], render);
  render(store.get());
}
