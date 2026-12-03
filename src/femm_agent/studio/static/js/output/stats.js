// Column statistics and table helpers (pure). A table is a decoded table bundle: data = Float64Array row-major
// [rows, cols]; NaN cells held no number and are left out of the statistics.

/** One column as a new Float64Array. */
export function column(data, rows, cols, j) {
  const out = new Float64Array(rows);
  for (let i = 0; i < rows; i++) out[i] = data[i * cols + j];
  return out;
}

/** {n, nan, min, max, mean, rms, p2p} of the finite values (nulls when there are none). */
export function stats(values) {
  let n = 0, nan = 0, min = Infinity, max = -Infinity, sum = 0, sq = 0;
  for (const v of values) {
    if (!Number.isFinite(v)) { nan++; continue; }
    n++;
    if (v < min) min = v;
    if (v > max) max = v;
    sum += v;
    sq += v * v;
  }
  if (!n) return { n: 0, nan, min: null, max: null, mean: null, rms: null, p2p: null };
  return { n, nan, min, max, mean: sum / n, rms: Math.sqrt(sq / n), p2p: max - min };
}

/** Row order sorted by column j (ascending, or descending with dir < 0); NaN cells always last; stable. */
export function sortOrder(data, rows, cols, j, dir) {
  const idx = Array.from({ length: rows }, (_, i) => i);
  if (j === null || j === undefined || j < 0) return idx;
  const s = dir < 0 ? -1 : 1;
  idx.sort((a, b) => {
    const x = data[a * cols + j], y = data[b * cols + j];
    const fx = Number.isFinite(x), fy = Number.isFinite(y);
    if (!fx || !fy) return fx === fy ? a - b : fx ? -1 : 1;
    return x === y ? a - b : (x < y ? -s : s);
  });
  return idx;
}

/** The visible slice of a virtualised list: rows of `rowH` px, viewport `height` px scrolled by `scrollTop`. */
export function visibleRange(total, rowH, scrollTop, height, overscan) {
  const o = overscan === undefined ? 8 : overscan;
  const first = Math.max(0, Math.floor(scrollTop / rowH) - o);
  const last = Math.min(total, Math.ceil((scrollTop + height) / rowH) + o);
  return { first, last, offset: first * rowH, total: total * rowH };
}

/** A table bundle as CSV rows (header with units, then every row; a text cell (t.text, schema 1.2) as its text,
 *  any other non-number as an empty cell). */
export function tableCsvRows(t) {
  const cols = t.columns.length;
  const head = t.columns.map((c) => (c.unit ? `${c.name} [${c.unit}]` : c.name));
  const out = [head];
  const text = t.text || {};
  for (let i = 0; i < t.rows; i++) {
    const r = new Array(cols);
    for (let j = 0; j < cols; j++) {
      const v = t.data[i * cols + j];
      r[j] = Number.isFinite(v) ? v : (text[j] && text[j][i] !== null ? text[j][i] : "");
    }
    out.push(r);
  }
  return out;
}

/** Rows of a table to draw as a map: every row, or (rule {column, value}) only the rows whose text in that column
 *  is `value`. {keep: Uint8Array per row, left: {text: count} of the rows left out}; null when the table has no such
 *  text column (then no row is left out silently: the caller says so). */
export function rowsWhere(t, rule) {
  const keep = new Uint8Array(t.rows).fill(1);
  if (!rule) return { keep, left: {} };
  const j = t.columns.findIndex((c) => c.name === rule.column);
  const txt = j >= 0 && t.text ? t.text[j] : null;
  if (!txt) return null;
  const left = {};
  for (let i = 0; i < t.rows; i++) {
    if (txt[i] === rule.value) continue;
    keep[i] = 0;
    const k = txt[i] === null ? "(no text)" : txt[i];
    left[k] = (left[k] || 0) + 1;
  }
  return { keep, left };
}
