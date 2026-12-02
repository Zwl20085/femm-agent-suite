// The Tables section (DOM): pick a calculation of the selected job (or a loaded CSV) and see its full table from
// the table bundle in the virtualised grid.

import { el, fill } from "../dom.js";
import { mountGrid } from "./table-grid.js";
import { loadTable, externalTable } from "./tabledata.js";

export function mountTables(root, store) {
  const pick = el("select", { "aria-label": "Table to show" });
  const note = el("span", { class: "small muted" });
  const gridBox = el("div", { class: "grid-box" });
  root.append(el("div", { class: "tables-head" }, el("label", { class: "small", text: "Table " }, pick), note), gridBox);
  const grid = mountGrid(gridBox);
  let res = null, current = "", token = 0;

  function options(st) {
    const out = [];
    for (const [calc, t] of Object.entries((res && res.tables) || {})) out.push({ v: `calc:${calc}`, text: `${t.title || calc} (${t.rows} rows)` });
    for (const x of st.external) out.push({ v: `ext:${x.id}`, text: `${x.file} (external CSV)` });
    return out;
  }

  async function show(v) {
    current = v;
    const my = ++token;
    if (!v) { grid.show(null); note.textContent = res ? "This job has no calculation table." : ""; return; }
    if (v.startsWith("ext:")) {
      const x = store.get().external.find((e) => `ext:${e.id}` === v);
      if (!x) return;
      note.textContent = "External data loaded from a file: not computed or checked by the backend.";
      grid.show(externalTable(x), { file: x.name, note: "external" });
      return;
    }
    const calc = v.slice(5);
    note.textContent = "loading the table bundle…";
    try {
      const t = await loadTable(res.job, calc);
      if (my !== token) return;
      note.textContent = `${t.synthetic ? "SYNTHETIC · " : ""}every row from the table bundle (the JSON result keeps at most 400)`;
      grid.show(t, { file: `${res.job}_${calc}` });
    } catch (e) {
      if (my === token) { note.textContent = `could not load the table: ${e.message}`; grid.show(null); }
    }
  }

  function render(st) {
    const opts = options(st);
    fill(pick, ...opts.map((o) => el("option", { value: o.v, text: o.text })));
    const keep = opts.some((o) => o.v === current) ? current : (opts[0] ? opts[0].v : "");
    pick.value = keep;
    if (keep !== current || !keep) show(keep);
  }

  pick.addEventListener("change", () => show(pick.value));
  const off = store.subscribe(["external"], render);
  return {
    setJob(r) { res = r; current = "__"; render(store.get()); },
    destroy: off,
  };
}
