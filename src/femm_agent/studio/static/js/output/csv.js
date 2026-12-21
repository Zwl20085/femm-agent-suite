// CSV in and out (pure: no DOM). A loaded file is DATA, never code: no cell is evaluated, a cell that is not a
// strict decimal number stays text, and the page renders it with textContent. Writing guards spreadsheet
// formula injection: a text cell that starts with = + - @ TAB or CR gets a leading apostrophe.

export const MAX_BYTES = 8 * 1024 * 1024;     // a larger file is refused (the page reads it into memory)
export const MAX_ROWS = 200000;
export const MAX_COLS = 256;
const DELIMS = [",", ";", "\t", "|"];
const NUM = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
const NUM_COMMA = /^[+-]?(\d+(,\d*)?|,\d+)([eE][+-]?\d+)?$/;
const MISSING = new Set(["", "nan", "NaN", "NA", "n/a", "-"]);

export class CsvError extends Error {}

/** Split text into records of fields (RFC 4180: "" escapes a quote, quoted fields may hold the delimiter and
 *  line breaks; CRLF, LF or CR end a record). */
export function splitRecords(text, delim) {
  const out = [];
  let row = [], cell = "", i = 0, quoted = false, wasQuoted = false;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') { cell += '"'; i += 2; continue; }
        quoted = false; i++; continue;
      }
      cell += ch; i++; continue;
    }
    if (ch === '"' && cell === "" && !wasQuoted) { quoted = true; wasQuoted = true; i++; continue; }
    if (ch === delim) { row.push(cell); cell = ""; wasQuoted = false; i++; continue; }
    if (ch === "\r" || ch === "\n") {
      row.push(cell); out.push(row); row = []; cell = ""; wasQuoted = false;
      i += ch === "\r" && text[i + 1] === "\n" ? 2 : 1;
      if (out.length > MAX_ROWS + 1) throw new CsvError(`more than ${MAX_ROWS} rows`);
      continue;
    }
    cell += ch; i++;
  }
  if (quoted) throw new CsvError("a quoted field is not closed (unbalanced \")");
  if (cell !== "" || row.length) { row.push(cell); out.push(row); }
  return out.filter((r) => !(r.length === 1 && r[0].trim() === ""));
}

/** The delimiter: the candidate with the same non-zero field count on the most of the first records. */
export function detectDelimiter(text) {
  const sample = text.slice(0, 64 * 1024);
  let best = ",", bestScore = -1;
  for (const d of DELIMS) {
    let recs;
    try { recs = splitRecords(sample, d).slice(0, 30); } catch (e) { continue; }
    if (recs.length > 1 && recs[recs.length - 1].length < recs[0].length) recs = recs.slice(0, -1);   // cut-off record
    const counts = recs.map((r) => r.length);
    if (!counts.length || Math.max(...counts) < 2) continue;
    const mode = counts.sort((a, b) => counts.filter((x) => x === b).length - counts.filter((x) => x === a).length)[0];
    const score = counts.filter((x) => x === mode).length * 1000 + mode;
    if (score > bestScore) { best = d; bestScore = score; }
  }
  return best;
}

/** The decimal mark: "," only when the delimiter is not "," and comma decimals occur with no point decimals. */
export function detectDecimal(records, delim) {
  if (delim === ",") return ".";
  let comma = 0, point = 0;
  for (const r of records.slice(0, 200)) {
    for (const c of r) {
      const t = c.trim();
      if (NUM_COMMA.test(t) && t.includes(",")) comma++;
      else if (NUM.test(t) && t.includes(".")) point++;
    }
  }
  return comma > 0 && point === 0 ? "," : ".";
}

/** A cell as a number (strict decimal, the given mark), NaN when missing, null when it is text. */
export function cellNumber(s, decimal) {
  const t = String(s).trim();
  if (MISSING.has(t)) return NaN;
  if (decimal === ",") return NUM_COMMA.test(t) ? Number(t.replace(",", ".")) : null;
  return NUM.test(t) ? Number(t) : null;
}

/** "torque [N*m]" or "torque (N*m)" -> {name: "torque", unit: "N*m"}; otherwise no unit. */
export function headerUnit(h) {
  const m = /^(.*?)\s*[[(]([^\]()[]{1,24})[\])]\s*$/.exec(String(h).trim());
  return m && m[1] ? { name: m[1], unit: m[2].trim() } : { name: String(h).trim(), unit: "" };
}

/**
 * Parse CSV text. Returns {delimiter, decimal, header, columns: [{name, unit, numeric}], cells (strings, rows x
 * cols), values: [Float64Array per column] (NaN where the cell is missing or text), rows}. A column is numeric when
 * every non-missing cell is a number. Throws CsvError for a file over the limits or an unclosed quote.
 */
export function parseCsv(text, opts) {
  const o = opts || {};
  if (typeof text !== "string") throw new CsvError("not text");
  if (text.length > (o.maxBytes || MAX_BYTES)) throw new CsvError(`file larger than ${Math.round((o.maxBytes || MAX_BYTES) / 1048576)} MB`);
  const body = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  const delimiter = o.delimiter || detectDelimiter(body);
  const recs = splitRecords(body, delimiter);
  if (!recs.length) throw new CsvError("no rows");
  const decimal = o.decimal || detectDecimal(recs, delimiter);
  const width = recs.reduce((w, r) => Math.max(w, r.length), 0);
  if (width > MAX_COLS) throw new CsvError(`more than ${MAX_COLS} columns`);
  const isNum = (c) => { const v = cellNumber(c, decimal); return v !== null && !Number.isNaN(v); };
  const first = recs[0];
  // a header row: the first record has a text cell where the next record has a number
  const header = recs.length > 1 && first.some((c, j) => !isNum(c) && cellNumber(c, decimal) === null && isNum((recs[1] || [])[j] || ""));
  const names = header ? first.map((h) => headerUnit(h)) : [];
  const data = header ? recs.slice(1) : recs;
  if (data.length > MAX_ROWS) throw new CsvError(`more than ${MAX_ROWS} rows`);
  const cells = data.map((r) => Array.from({ length: width }, (_, j) => (r[j] === undefined ? "" : r[j])));
  const columns = [], values = [];
  for (let j = 0; j < width; j++) {
    const arr = new Float64Array(cells.length);
    let text = 0, nums = 0;
    for (let i = 0; i < cells.length; i++) {
      const v = cellNumber(cells[i][j], decimal);
      if (v === null) { text++; arr[i] = NaN; } else { arr[i] = v; if (!Number.isNaN(v)) nums++; }
    }
    const nm = names[j] || { name: `column ${j + 1}`, unit: "" };
    columns.push({ name: nm.name || `column ${j + 1}`, unit: nm.unit, numeric: nums > 0 && text === 0 });
    values.push(arr);
  }
  return { delimiter, decimal, header, columns, cells, values, rows: cells.length };
}

const INJECT = /^[=+\-@\t\r]/;

/** One field for writing: numbers in full precision (shortest round-trip form), text quoted when needed and
 *  guarded against formula injection. */
export function csvField(v, delim) {
  const d = delim || ",";
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "";
  if (typeof v === "boolean") return v ? "true" : "false";
  let s = String(v);
  if (INJECT.test(s) && cellNumber(s, ".") === null) s = "'" + s;
  return /["\r\n]/.test(s) || s.includes(d) || /^\s|\s$/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/** Rows (arrays of numbers / text) as CSV text with CRLF line ends. */
export function toCsv(rows, delim) {
  return rows.map((r) => r.map((v) => csvField(v, delim)).join(delim || ",")).join("\r\n") + "\r\n";
}
