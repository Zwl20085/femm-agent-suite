// Cross-language contract: the JS decoder (src/femm_agent/studio/static/js/bundle.js) reads the golden bundles
// that Python wrote (tests/tools/regenerate_goldens.py) to the values Python states in expect.json, and
// refuses the same malformed inputs the Python reader refuses.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { decodeBundle, tableText, BundleError } from "../../src/femm_agent/studio/static/js/bundle.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const GOLD = join(ROOT, "tests", "goldens");
const expect = JSON.parse(readFileSync(join(GOLD, "expect.json"), "utf8"));

function load(name) {
  const b = readFileSync(join(GOLD, name));
  // a fresh, exactly-sized ArrayBuffer, as fetch().arrayBuffer() gives
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
}

for (const name of ["field_small.hpb", "table_small.hpb"]) {
  test(`${name}: header, meta and every value match what Python wrote`, () => {
    const buf = load(name);
    const d = decodeBundle(buf);
    const e = expect[name];
    assert.equal(d.kind, e.kind);
    assert.equal(d.schemaVersion, e.schema_version);
    assert.equal(d.dataStart, e.data_start);
    assert.deepEqual(d.meta, e.meta);
    assert.deepEqual(Object.keys(d.arrays).sort(), Object.keys(e.arrays).sort());
    for (const [k, ex] of Object.entries(e.arrays)) {
      const a = d.arrays[k];
      assert.equal(a.dtype, ex.dtype, k);
      assert.deepEqual(a.shape, ex.shape, k);
      assert.equal(a.unit, ex.unit, k);
      assert.equal(a.quantity, ex.quantity, k);
      assert.equal(a.data.buffer, buf, `${k} is a view on the fetched buffer, not a copy`);
      assert.equal(a.data.length, ex.values.length, k);
      for (let i = 0; i < ex.values.length; i++) {
        if (ex.values[i] === null) assert.ok(Number.isNaN(a.data[i]), `${k}[${i}] is NaN`);
        else assert.equal(a.data[i], ex.values[i], `${k}[${i}]`);
      }
    }
  });
}

test("field_small: B is the curl of the linear interpolant of A (computed here, independently)", () => {
  const d = decodeBundle(load("field_small.hpb"));
  const P = d.arrays.nodes.data, T = d.arrays.triangles.data, A = d.arrays.A.data, B = d.arrays.B.data;
  const m = d.arrays.triangles.shape[0];
  for (let t = 0; t < m; t++) {
    const [i0, i1, i2] = [T[3 * t], T[3 * t + 1], T[3 * t + 2]];
    const x0 = P[2 * i0] * 1e-3, y0 = P[2 * i0 + 1] * 1e-3;
    const x1 = P[2 * i1] * 1e-3, y1 = P[2 * i1 + 1] * 1e-3;
    const x2 = P[2 * i2] * 1e-3, y2 = P[2 * i2 + 1] * 1e-3;
    const det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    assert.ok(det > 0, `triangle ${t} is counter-clockwise`);
    const dadx = ((A[i1] - A[i0]) * (y2 - y0) - (A[i2] - A[i0]) * (y1 - y0)) / det;
    const dady = ((A[i2] - A[i0]) * (x1 - x0) - (A[i1] - A[i0]) * (x2 - x0)) / det;
    // float32 storage of B: relative 2^-24 = 6e-8; 1e-6 relative is a 16x margin (same as the Python test)
    const tol = (v) => 1e-6 * Math.abs(v) + 1e-12;
    assert.ok(Math.abs(B[2 * t] - dady) <= tol(dady), `Bx[${t}]`);
    assert.ok(Math.abs(B[2 * t + 1] + dadx) <= tol(dadx), `By[${t}]`);
  }
});

// ------------------------------------------------------------------ malformed inputs
function mutate(name, fn) {
  const u8 = new Uint8Array(load(name).slice(0));
  fn(u8, new DataView(u8.buffer));
  return u8.buffer;
}

function headerText(u8) {
  const hlen = new DataView(u8.buffer).getUint32(8, true);
  return [new TextDecoder().decode(u8.subarray(12, 12 + hlen)), hlen];
}

function replaceInHeader(u8, from, to) {
  // same-length substitution inside the header JSON (keeps every offset valid)
  assert.equal(from.length, to.length);
  const [text] = headerText(u8);
  const at = text.indexOf(from);
  assert.ok(at >= 0, `"${from}" in the header`);
  for (let i = 0; i < to.length; i++) u8[12 + at + i] = to.charCodeAt(i);
}

const CASES = {
  "too short": () => new ArrayBuffer(8),
  "bad magic": () => mutate("field_small.hpb", (u8) => { u8[0] = 0x58; }),
  "format version 2": () => mutate("field_small.hpb", (u8, dv) => dv.setUint16(6, 2, true)),
  "header length above the cap": () => mutate("field_small.hpb", (u8, dv) => dv.setUint32(8, (1 << 20) + 1, true)),
  "header past the end": () => mutate("field_small.hpb", (u8, dv) => dv.setUint32(8, u8.length, true)),
  "truncated": () => load("field_small.hpb").slice(0, -8),
  "trailing bytes": () => { const b = new Uint8Array(load("table_small.hpb").byteLength + 8); b.set(new Uint8Array(load("table_small.hpb"))); return b.buffer; },
  "header not utf-8": () => mutate("field_small.hpb", (u8) => { u8[13] = 0xff; }),
  "header not json": () => mutate("field_small.hpb", (u8) => { u8[12] = 0x5b; }),
  "dtype float16": () => mutate("field_small.hpb", (u8) => replaceInHeader(u8, '"float32"', '"float16"')),
  "dtype int64": () => mutate("field_small.hpb", (u8) => replaceInHeader(u8, '"uint32"', '"int64 "')),
  "schema major 2": () => mutate("field_small.hpb", (u8) => replaceInHeader(u8, '"schema_version":"1.', '"schema_version":"2.')),
  "unknown header key": () => mutate("field_small.hpb", (u8) => replaceInHeader(u8, '"data_bytes"', '"data_bytez"')),
  "repeated key": () => mutate("table_small.hpb", (u8) => replaceInHeader(u8, '"title"', '"name" ')),
  "noncanonical offset": () => mutate("field_small.hpb", (u8) => replaceInHeader(u8, '"offset":0', '"offset":8')),
  "nbytes mismatch": () => mutate("table_small.hpb", (u8) => {
    const [text] = headerText(u8);
    const m = /"nbytes":(\d)/.exec(text);
    replaceInHeader(u8, m[0], `"nbytes":${(Number(m[1]) + 1) % 10}`);
  }),
  "padding after the header not zero": () => mutate("field_small.hpb", (u8) => {
    const [, hlen] = headerText(u8);
    const start = Math.ceil((12 + hlen) / 8) * 8;
    assert.ok(start > 12 + hlen, "the golden header needs padding");
    u8[12 + hlen] = 1;
  }),
};

for (const [name, make] of Object.entries(CASES)) {
  test(`refuses: ${name}`, () => {
    assert.throws(() => decodeBundle(make()), BundleError);
  });
}

test("refuses: padding after an array not zero (forged bundle with a 3-byte array)", () => {
  // preamble + header for one uint8 array of 3 bytes (padded to 8), built here byte by byte
  const header = JSON.stringify({ arrays: [{ dtype: "uint8", name: "u", nbytes: 3, offset: 0, quantity: "", shape: [3], unit: "" }],
    data_bytes: 8, kind: "field", meta: {}, schema_version: "1.0" });
  const hb = new TextEncoder().encode(header);
  const start = Math.ceil((12 + hb.length) / 8) * 8;
  const u8 = new Uint8Array(start + 8);
  u8.set(new TextEncoder().encode("HPBNDL"), 0);
  const dv = new DataView(u8.buffer);
  dv.setUint16(6, 1, true);
  dv.setUint32(8, hb.length, true);
  u8.set(hb, 12);
  u8.set([1, 2, 3], start);
  const ok = decodeBundle(u8.buffer.slice(0));                   // valid as built
  assert.deepEqual(Array.from(ok.arrays.u.data), [1, 2, 3]);
  u8[start + 5] = 9;                                              // a padding byte after the array
  assert.throws(() => decodeBundle(u8.buffer), BundleError);
});

// ------------------------------------------------------------------ text columns (schema 1.2)
test("table_small: tableText gives the text cells Python's read_table gives", () => {
  const d = decodeBundle(load("table_small.hpb"));
  const got = tableText(d);
  assert.deepEqual(Object.fromEntries(Object.entries(got).map(([k, v]) => [String(k), v])), expect["table_small.hpb"].text);
  assert.deepEqual(got[2], [null, null, "text", null]);
  assert.deepEqual(tableText(decodeBundle(load("table_small.hpb"))), got);
});

function withText(tc) {
  const d = decodeBundle(load("table_small.hpb"));
  return { ...d, meta: { ...d.meta, text_columns: tc } };
}

test("tableText: a bundle without text_columns (1.0 / 1.1) has none", () => {
  const d = decodeBundle(load("table_small.hpb"));
  const old = { ...d, meta: { ...d.meta } };
  delete old.meta.text_columns;
  assert.deepEqual(tableText(old), {});
});

const TEXT_CASES = {
  "not an object": [],
  "unknown column": { nope: { categories: ["a"], codes: [-1, -1, 0, -1] } },
  "extra key": { flag: { categories: ["a"], codes: [-1, -1, 0, -1], x: 1 } },
  "repeated category": { flag: { categories: ["a", "a"], codes: [-1, -1, 0, -1] } },
  "category not a string": { flag: { categories: [1], codes: [-1, -1, 0, -1] } },
  "too few codes": { flag: { categories: ["a"], codes: [-1, 0, -1] } },
  "code out of range": { flag: { categories: ["a"], codes: [-1, -1, 1, -1] } },
  "code not an integer": { flag: { categories: ["a"], codes: [-1, -1, 0.5, -1] } },
  "text on a cell with a number": { flag: { categories: ["a"], codes: [0, -1, -1, -1] } },
};
for (const [name, tc] of Object.entries(TEXT_CASES)) {
  test(`tableText refuses: ${name}`, () => assert.throws(() => tableText(withText(tc)), BundleError));
}
test("tableText: the refusals are needed (a valid variant passes)", () => {
  assert.deepEqual(tableText(withText({ flag: { categories: ["a", "b"], codes: [-1, 1, 0, -1] } }))[2], [null, "b", "a", null]);
});

test("the mutations are needed: the untouched goldens decode", () => {
  decodeBundle(load("field_small.hpb"));
  decodeBundle(load("table_small.hpb"));
});
