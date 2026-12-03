// Calculation tables of finished jobs, from their table bundles (every row, not the decimated JSON copy), and
// the page's CSV export / download helpers. A finished job's bundles never change, so they are cached per job.

import { api, fetchBundle } from "../api.js";
import { tableText } from "../bundle.js";
import { column } from "./stats.js";
import { toCsv } from "./csv.js";

const cache = new Map();          // "job/calc" -> Promise<table>
const MAX_CACHED = 48;

/** {name, title, columns [{name, unit, quantity}], rows, cols, data (Float64Array row-major), text ({column index:
 *  [text or null per row]}, schema 1.2), synthetic, source} */
export function loadTable(jobId, calc) {
  const k = `${jobId}/${calc}`;
  if (!cache.has(k)) {
    const p = fetchBundle(jobId, "table", calc).then((b) => {
      const arr = b.arrays.data;
      const [rows, cols] = arr.shape;
      return { name: b.meta.name, title: b.meta.title || calc, columns: b.meta.columns || [], rows, cols, data: arr.data,
        text: tableText(b), synthetic: !!b.meta.synthetic, source: b.meta.source || "", job: jobId, calc };
    });
    p.catch(() => cache.delete(k));
    cache.set(k, p);
    if (cache.size > MAX_CACHED) cache.delete(cache.keys().next().value);
  }
  return cache.get(k);
}

const lists = new Map();         // job -> Promise<{calc: {rows, cols, title, columns}}>

/** The tables a finished job has (GET /api/jobs/<id>/tables), cached; {} when it has none or the call fails. */
export function tablesOf(jobId) {
  if (!lists.has(jobId)) {
    const p = api(`/api/jobs/${jobId}/tables`).then((r) => (r.ok ? r.result : {}));
    lists.set(jobId, p);
    if (lists.size > MAX_CACHED) lists.delete(lists.keys().next().value);
  }
  return lists.get(jobId);
}

/** An external (loaded CSV) data set in the same shape as a table (numeric columns only for plotting). */
export function externalTable(ext) {
  const cols = ext.parsed.columns.length;
  const rows = ext.parsed.rows;
  const data = new Float64Array(rows * cols);
  for (let j = 0; j < cols; j++) for (let i = 0; i < rows; i++) data[i * cols + j] = ext.parsed.values[j][i];
  return { name: ext.name, title: `${ext.name} (external CSV)`, columns: ext.parsed.columns.map((c) => ({ name: c.name,
    unit: c.unit, quantity: "", numeric: c.numeric })), rows, cols, data, external: true, cells: ext.parsed.cells };
}

/** Column j of a table as a Float64Array. */
export function tableColumn(t, j) {
  return column(t.data, t.rows, t.cols, j);
}

/** Axis label of a column: "quantity: name (unit)" (the quantity alone can be ambiguous: i_d and i_q are both
 *  "current"), the name when the quantity is unknown, no unit when none. */
export function columnLabel(c) {
  if (!c) return "";
  const q = c.quantity && c.quantity !== c.name ? `${c.quantity}: ${c.name}` : c.name || "";
  return c.unit ? `${q} (${c.unit})` : q;
}

/** Offer `rows` as a CSV download named `filename` (a Blob URL; nothing leaves the machine). */
export function downloadCsv(filename, rows) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.replace(/[^A-Za-z0-9_.-]+/g, "_");
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
