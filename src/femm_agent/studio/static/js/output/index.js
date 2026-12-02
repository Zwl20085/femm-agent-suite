// Output Data view: the one-view performance sheet of the selected job, its full calculation tables, and
// CSV in and out.
//   mount(root, ctx) -> { setJob(result), destroy() }      ctx: { store }
// Reads `output`, `compareId`, `compare`, `external` from the store; writes `external` (loaded CSVs) and, from an
// empty group's "Run ..." link, `offerSel` + `activeTab` (pre-selects that calculation on the Calculation tab).

import { el, fill, badge, copyText } from "../dom.js";
import { api } from "../api.js";
import { withKey } from "../store.js";
import { eng, fullText } from "./numfmt.js";
import { sheetCsvRows } from "./sheet.js";
import { toCsv } from "./csv.js";
import { downloadCsv } from "./tabledata.js";
import { mountSheet } from "./sheet-view.js";
import { mountTables } from "./tables-view.js";
import { mountImport } from "./import.js";
import { renderCompare } from "./compare.js";

export function mount(root, ctx) {
  const { store } = ctx;
  let res = null, cmpOd = null, cmpFor = null, shown = { groups: [], cmp: null };
  const empty = el("div", { class: "empty", text: "Output Data appears here when the selected job has finished." });
  const head = el("div", { class: "out-head" });
  const filter = el("input", { type: "search", class: "out-filter", placeholder: "Filter: label, key or unit (e.g. torque, mH, phase A)",
    "aria-label": "Filter the sheet" });
  const tools = el("div", { class: "out-tools" });
  const keys = el("div", { class: "key-strip", "aria-label": "Key results" });
  const cmpBar = el("div", { class: "cmp-bar small", role: "status" });
  const sheetBox = el("div", { class: "sheet-wrap" });
  const cmpDetails = el("details", { class: "out-block compare" }, el("summary", { class: "h2", text: "Job comparison details (parameters, curves, doubts)" }));
  const cmpBody = el("div");
  cmpDetails.append(cmpBody);
  const tablesBox = el("section", { class: "out-block", id: "out-tables" }, el("div", { class: "h2", text: "Tables" }));
  const importBox = el("section", { class: "out-block", id: "out-external" }, el("div", { class: "h2" }, "External data ",
    el("span", { class: "muted small", text: "(CSV from disk: measurements or another tool's export; plotted in Graphs, never in a verdict)" })));
  root.append(empty, head, el("div", { class: "out-bar" }, filter, tools), keys, cmpBar, sheetBox, cmpDetails, tablesBox, importBox);

  const sheet = mountSheet(sheetBox, { onRunCalc });
  const tables = mountTables(tablesBox, store);
  const offImport = mountImport(importBox, store);

  function onRunCalc(calcId) {
    const st = store.get();
    const tpl = (res && res.template) || st.template;
    store.set({ offerSel: withKey(st.offerSel, `${tpl}:${calcId}`, true), activeTab: "calculation" });
  }

  const bLabel = () => (store.get().compareId ? `job B ${store.get().compareId.slice(-6)}` : "B");
  const btn = (text, title, fn) => { const b = el("button", { type: "button", class: "btn small", text, title }); b.addEventListener("click", () => fn(b)); return b; };
  fill(tools,
    btn("Collapse all", "Collapse every group", () => sheet.collapseAll(true, (store.get().output || { groups: [] }).groups.map((g) => g.id))),
    btn("Expand all", "Expand every group", () => sheet.collapseAll(false, (store.get().output || { groups: [] }).groups.map((g) => g.id))),
    btn("Copy sheet", "Copy the rows shown, tab separated, full precision", (b) => copyText(sheetCsvRows(shown.groups, shown.cmp, bLabel())
      .map((r) => r.map((v) => (v === null || v === undefined ? "" : String(v))).join("\t")).join("\n"), b)),
    btn("Export CSV", "The rows shown (filter applied), full precision, with the comparison columns when a job B is chosen", () => {
      downloadCsv(`output_${res ? res.job : "job"}.csv`, sheetCsvRows(shown.groups, shown.cmp, bLabel()));
    }));
  filter.addEventListener("input", () => renderSheet());

  function renderKeys() {
    const h = [...((res && res.headline) || [])];
    fill(keys, h.slice(0, 14).map((x) => el("div", { class: "kcard", title: `${x.source}: ${fullText(x.value)} ${x.unit || ""}` },
      el("span", { class: "k", text: x.label }), el("span", { class: "v" }, el("strong", { text: eng(x.value) }), " ", x.unit && x.unit !== "1" ? x.unit : ""),
      x.verdict ? badge(x.verdict) : null)));
    keys.hidden = !h.length;
  }

  function renderSheet() {
    const st = store.get();
    shown = sheet.render(st.output, st.compareId && cmpOd && cmpFor === st.compareId ? cmpOd : null, filter.value, bLabel());
  }

  async function loadCompare(id) {
    cmpOd = null; cmpFor = null;
    if (!id) return;
    const r = await api(`/api/jobs/${id}/output`);
    if (store.get().compareId !== id) return;
    cmpOd = r.ok ? r.result : null;
    cmpFor = id;
    render();
  }

  function renderCmp(st) {
    if (!st.compareId) { cmpBar.hidden = true; cmpDetails.hidden = true; return; }
    cmpBar.hidden = false;
    const n = shown.cmp ? shown.cmp.changedCount : 0;
    fill(cmpBar, el("strong", { text: `Compared with ${bLabel()} (${st.compareId})` }),
      cmpOd ? ` · columns B, B − A and % on every row; ${n} value${n === 1 ? "" : "s"} differ, highlighted` : " · loading its Output Data…");
    cmpDetails.hidden = false;
    fill(cmpBody);
    if (!st.compare) cmpBody.append(el("p", { class: "muted small", text: "comparing…" }));
    else if (st.compare.error) cmpBody.append(el("p", { class: "small fail-text", text: st.compare.error.message }));
    else renderCompare(cmpBody, st.compare);
  }

  function render() {
    const st = store.get();
    empty.hidden = !!res;
    for (const n of [head, keys, sheetBox, tablesBox, filter.parentNode]) n.hidden = !res;
    if (!res) { cmpBar.hidden = true; cmpDetails.hidden = true; return; }
    const od = st.output;
    fill(head, badge(res.verdict), el("strong", { text: ` ${res.template} · job ${res.job}` }),
      od ? el("span", { class: "muted small", text: ` · ${od.groups.reduce((a, g) => a + g.rows.length, 0)} values in ${od.groups.length} groups` }) : null,
      res.synthetic ? el("span", { class: "badge CHECK synth", text: "SYNTHETIC", title: "mock backend: every number is made up" }) : null);
    renderKeys();
    if (!od) fill(sheetBox.lastChild, el("p", { class: "muted small", text: res.output_data ? "Loading the Output Data…" : "This job has no Output Data file." }));
    else renderSheet();
    renderCmp(st);
  }

  const offs = [store.subscribe(["output", "compare", "theme"], render),
    store.subscribe(["compareId"], (st) => { loadCompare(st.compareId); render(); }), offImport];
  render();
  return {
    setJob(r) { res = r; tables.setJob(r); if (store.get().compareId) loadCompare(store.get().compareId); render(); },
    destroy() { offs.forEach((o) => o()); tables.destroy(); root.textContent = ""; },
  };
}
