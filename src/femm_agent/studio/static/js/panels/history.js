// Left panel of the result tabs: the job history (pick the job the result tabs show), the job to compare
// it with (the comparison shows on Output Data), and a line on what the active tab shows.

import { el, fill, refill, onChange, badge } from "../dom.js";
import { isTerminal } from "../live.js";
import { tabById } from "../tabs.js";

const TAB_NOTES = {
  field: "The selected job's field, drawn over the model: hover, click and right click the view to read it.",
  output: "The performance sheet of the selected job, its full tables and CSV in / out; a compare job adds B, B − A and % columns.",
  graphs: "Charts from the selected job's full tables: curves, spectra, maps, with the compare job and loaded CSV overlaid; live while it runs.",
  animation: "The rotor rotation of the selected job, when it ran the rotation animation.",
  report: "Parameters used, errors, the full health table, downloads and the reproduction script.",
};

function when(j) {
  const t = j.finished || j.started || j.created;
  return t ? new Date(t * 1000).toLocaleTimeString() : "";
}

export function historyPanel(root, ctx) {
  const { store, jobs } = ctx;
  const note = el("p", { class: "muted small panel-intro" });
  const list = el("ul", { class: "history", role: "listbox", "aria-label": "Jobs" });
  const cmpSel = el("select", { id: "compare-with" });
  const cmpGo = el("button", { type: "button", class: "btn small", text: "Compare" });
  const cmpClear = el("button", { type: "button", class: "btn small ghost", text: "Clear" });
  root.append(el("div", { class: "panel-head" }, el("div", { class: "h", text: "Jobs" }), note),
    list, el("section", { class: "block" }, el("label", { for: "compare-with", class: "h sub", text: "Compare with" }),
      el("div", { class: "compare-row" }, cmpSel, cmpGo, cmpClear),
      el("p", { class: "muted small", text: "The comparison (parameters, headline deltas, curves) shows on the Output Data tab." })));
  cmpGo.addEventListener("click", () => { if (cmpSel.value) { jobs.compareWith(cmpSel.value); store.set({ activeTab: "output", colourMode: store.get().colourMode }); } });
  cmpClear.addEventListener("click", () => jobs.compareWith(null));

  const verdictOf = (st, j) => (j.id === st.selectedId && st.result ? st.result.verdict : st.live[j.id] && st.live[j.id].verdict) || null;
  const drawList = onChange((st) => {
    refill(list, st.jobs.length ? st.jobs.map((j) => {
      const verdict = verdictOf(st, j);
      const b = el("button", { type: "button", role: "option", "data-focus": j.id, "aria-selected": j.id === st.selectedId ? "true" : "false",
        class: "hjob" + (j.id === st.selectedId ? " current" : "") },
      el("span", { class: "hjob-top" }, el("strong", { text: j.template }), " ", verdict ? badge(verdict) : el("span", { class: "muted small", text: j.state })),
      el("span", { class: "small", text: j.experiments.join(", ") || "solve + checks" }),
      el("span", { class: "jid", text: `${when(j)} · ${j.id.slice(-6)}${isTerminal(j.state) ? "" : " · " + j.state}` }));
      b.addEventListener("click", () => jobs.select(j.id));
      return el("li", { role: "presentation" }, b);
    }) : [el("li", { class: "muted small", text: "No jobs yet: set up the model and press Run on the Calculation tab." })]);
  });
  const others = (st) => st.jobs.filter((j) => j.state === "done" && j.id !== st.selectedId);
  const drawCompare = onChange((st) => {
    const cur = cmpSel.value || st.compareId || "";
    fill(cmpSel);
    const list2 = others(st);
    if (!list2.length) cmpSel.append(el("option", { value: "", text: "no other finished job yet" }));
    for (const j of list2) cmpSel.append(el("option", { value: j.id, text: `${j.template}: ${j.experiments.join(", ") || "solve + checks"} · ${when(j)} · ${j.id.slice(-6)}` }));
    if (list2.some((j) => j.id === cur)) cmpSel.value = cur;
    cmpSel.disabled = !list2.length;
  });

  // "live" changes with every progress event: only what is shown decides whether a part is rebuilt
  function render(st) {
    const t = tabById(st.activeTab);
    note.textContent = TAB_NOTES[st.activeTab] || (t ? t.title : "");
    drawList([st.selectedId, st.jobs.map((j) => [j.id, j.template, j.experiments, j.state, when(j), verdictOf(st, j)])], st);
    drawCompare([st.compareId, others(st).map((j) => j.id)], st);
    cmpGo.disabled = !others(st).length || !st.selectedId || !st.result;
    cmpClear.hidden = !st.compareId;
  }

  const off = store.subscribe(["jobs", "selectedId", "result", "live", "compareId", "activeTab"], render);
  render(store.get());
  return off;
}
