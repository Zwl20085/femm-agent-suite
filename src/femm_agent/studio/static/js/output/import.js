// Load a CSV file from disk (DOM): read in the browser only (never uploaded), parsed by csv.js, kept in the store
// key `external` as EXTERNAL data: shown as a table here and plottable in Graphs, never part of a verdict.

import { el, fill } from "../dom.js";
import { parseCsv, MAX_BYTES } from "./csv.js";

let seq = 0;

export function mountImport(root, store) {
  const input = el("input", { type: "file", accept: ".csv,.txt,.tsv,text/csv,text/plain", class: "sr", id: "csv-file" });
  const pick = el("label", { for: "csv-file", class: "btn small", text: "Load CSV…", title: "Measured data or another tool's export: read in this browser only" });
  const msg = el("span", { class: "small", role: "status" });
  const list = el("ul", { class: "ext-list" });
  root.append(el("div", { class: "ext-head" }, pick, input, msg), list);

  input.addEventListener("change", async () => {
    const f = input.files && input.files[0];
    input.value = "";
    if (!f) return;
    msg.className = "small";
    if (f.size > MAX_BYTES) { fail(`${f.name}: ${(f.size / 1048576).toFixed(1)} MB is above the ${MAX_BYTES / 1048576} MB limit`); return; }
    try {
      const parsed = parseCsv(await f.text());
      const numeric = parsed.columns.filter((c) => c.numeric).length;
      if (!numeric) { fail(`${f.name}: no numeric column`); return; }
      const ext = { id: `ext${++seq}`, name: f.name.replace(/\.[^.]*$/, "").slice(0, 60) || "external", file: f.name, size: f.size, parsed };
      store.set({ external: [...store.get().external, ext] });
      msg.textContent = `${f.name}: ${parsed.rows} rows, ${parsed.columns.length} columns (${numeric} numeric); delimiter ` +
        `${JSON.stringify(parsed.delimiter)}, decimal "${parsed.decimal}", ${parsed.header ? "header row" : "no header row"}`;
    } catch (e) {
      fail(`${f.name}: ${e.message}`);
    }
  });

  function fail(text) {
    msg.className = "small fail-text";
    msg.textContent = text;
  }

  function render(st) {
    fill(list, st.external.map((x) => {
      const rm = el("button", { type: "button", class: "btn small ghost", text: "Remove", "aria-label": `Remove ${x.file}` });
      rm.addEventListener("click", () => store.set({ external: store.get().external.filter((y) => y.id !== x.id) }));
      return el("li", {}, el("span", { class: "badge ext", text: "EXTERNAL", title: "loaded from a file: not computed by the backend, never checked" }),
        el("span", { text: ` ${x.file} ` }), el("span", { class: "muted small", text: `${x.parsed.rows} × ${x.parsed.columns.length}` }), rm);
    }));
  }
  const off = store.subscribe(["external"], render);
  render(store.get());
  return off;
}
