// The Output Data sheet as data (pure): filtering, the comparison with a second job's sheet, and the CSV rows.
// OutputData shape: docs/dev/studio-protocol.md section 3 (schema 1.1: rows carry note and formula; empty_groups).

/** Does a row match the filter text? Every whitespace-separated word must occur in the label, key, unit, source,
 *  note or group title (case-insensitive). */
export function rowMatches(row, query, groupTitle) {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = [row.label, row.key, row.unit, row.source, row.note, groupTitle].map((s) => String(s || "").toLowerCase()).join(" \u0000 ");
  return words.every((w) => hay.includes(w));
}

/** Groups with only the matching rows (a group whose title matches keeps all its rows); empty groups dropped. */
export function filterGroups(groups, query) {
  const q = String(query || "").trim();
  if (!q) return groups || [];
  const out = [];
  for (const g of groups || []) {
    const titleHit = rowMatches({}, q, g.title);
    const rows = titleHit ? g.rows : g.rows.filter((r) => rowMatches(r, q, ""));
    if (rows.length) out.push({ ...g, rows });
  }
  return out;
}

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/**
 * Row by row against a second sheet (B): {key: {b, delta, pct, changed, unitDiffers}} for every key of this
 * sheet (A). delta = B - A and pct = 100 delta / |A| for numbers with the same unit (pct null when A = 0);
 * changed: the values differ (numbers: |delta| > rtol x max(|A|, |B|), text: not equal). Keys only in B are
 * returned in `onlyB` [{group, row}].
 */
export function compareSheets(a, b, rtol) {
  const tol = rtol === undefined ? 1e-9 : rtol;
  const bRows = new Map();
  for (const g of (b && b.groups) || []) for (const r of g.rows) bRows.set(r.key, { group: g, row: r });
  const byKey = {};
  const seen = new Set();
  for (const g of (a && a.groups) || []) {
    for (const r of g.rows) {
      seen.add(r.key);
      const hit = bRows.get(r.key);
      if (!hit) { byKey[r.key] = { b: undefined, delta: null, pct: null, changed: null, unitDiffers: false }; continue; }
      const rb = hit.row;
      const unitDiffers = (rb.unit || "") !== (r.unit || "");
      if (isNum(r.value) && isNum(rb.value) && !unitDiffers) {
        const delta = rb.value - r.value;
        const scale = Math.max(Math.abs(r.value), Math.abs(rb.value));
        byKey[r.key] = { b: rb.value, delta, pct: r.value !== 0 ? (100 * delta) / Math.abs(r.value) : null,
          changed: Math.abs(delta) > tol * scale, unitDiffers };
      } else {
        byKey[r.key] = { b: rb.value, delta: null, pct: null, changed: String(rb.value) !== String(r.value) || unitDiffers, unitDiffers };
      }
    }
  }
  const onlyB = [];
  for (const [k, v] of bRows) if (!seen.has(k)) onlyB.push({ group: v.group.id, row: v.row });
  return { byKey, onlyB, changedCount: Object.values(byKey).filter((x) => x.changed).length };
}

export const SHEET_CSV_HEAD = ["group", "variable", "key", "value", "unit", "source", "check", "note", "formula"];

/** The sheet (optionally filtered groups and a comparison) as CSV rows, header first. Values in full precision. */
export function sheetCsvRows(groups, cmp, bLabel) {
  const head = cmp ? [...SHEET_CSV_HEAD, `value ${bLabel || "B"}`, "B - A", "B - A (%)"] : [...SHEET_CSV_HEAD];
  const rows = [head];
  for (const g of groups || []) {
    for (const r of g.rows) {
      const base = [g.title, r.label, r.key, r.value, r.unit || "", r.source || "", r.verdict || "", r.note || "", r.formula || ""];
      if (cmp) {
        const c = cmp.byKey[r.key] || {};
        base.push(c.b === undefined ? "" : c.b, c.delta === null || c.delta === undefined ? "" : c.delta,
          c.pct === null || c.pct === undefined ? "" : c.pct);
      }
      rows.push(base);
    }
  }
  return rows;
}

/** One row as tab-separated text for the clipboard (full precision). */
export function rowCopyText(r) {
  return [r.label, String(r.value), r.unit || "", r.source || ""].join("\t");
}
