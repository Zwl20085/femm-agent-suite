// CSV parser / writer (output/csv.js): delimiter and decimal detection, quoting, header and units, limits,
// injection-looking cells kept as text, round trip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseCsv, toCsv, csvField, splitRecords, detectDelimiter, headerUnit, cellNumber, CsvError } from
  "../../src/femm_agent/studio/static/js/output/csv.js";

test("comma file with a header and units", () => {
  const p = parseCsv("angle [deg],torque (N*m),note\r\n0,0.5,a\r\n7.5,-0.25,\"b, c\"\r\n");
  assert.equal(p.delimiter, ",");
  assert.equal(p.decimal, ".");
  assert.equal(p.header, true);
  assert.deepEqual(p.columns.map((c) => [c.name, c.unit, c.numeric]), [["angle", "deg", true], ["torque", "N*m", true], ["note", "", false]]);
  assert.deepEqual(Array.from(p.values[1]), [0.5, -0.25]);
  assert.equal(p.cells[1][2], "b, c");
});

test("semicolon file with decimal commas (European export)", () => {
  const p = parseCsv("speed;torque\n1000;1,5\n2000;2,25\n");
  assert.equal(p.delimiter, ";");
  assert.equal(p.decimal, ",");
  assert.deepEqual(Array.from(p.values[1]), [1.5, 2.25]);
});

test("tab separated, no header, missing cells are NaN", () => {
  const p = parseCsv("1\t2\n3\t\n");
  assert.equal(p.delimiter, "\t");
  assert.equal(p.header, false);
  assert.deepEqual(p.columns.map((c) => c.name), ["column 1", "column 2"]);
  assert.ok(Number.isNaN(p.values[1][1]));
  assert.ok(p.columns[1].numeric);
});

test("quoted fields: escaped quotes, delimiters and line breaks inside quotes", () => {
  const r = splitRecords('a,"he said ""hi""","x\ny"\n1,2,3', ",");
  assert.deepEqual(r, [["a", 'he said "hi"', "x\ny"], ["1", "2", "3"]]);
  assert.throws(() => splitRecords('a,"open\n1,2', ","), CsvError);
});

test("formula-looking cells stay text and are never evaluated", () => {
  const p = parseCsv("name,value\n=1+2,3\n@SUM(A1),4\n+cmd|' /C calc'!A0,5\n");
  assert.deepEqual(p.cells.map((r) => r[0]), ["=1+2", "@SUM(A1)", "+cmd|' /C calc'!A0"]);
  assert.equal(p.columns[0].numeric, false);
  assert.ok(Number.isNaN(p.values[0][0]));
  // writing guards them for spreadsheets; negative numbers are numbers, not formulas
  assert.equal(csvField("=1+2"), "'=1+2");
  assert.equal(csvField("@x"), "'@x");
  assert.equal(csvField("-1.5"), "-1.5");
  assert.equal(csvField(-1.5), "-1.5");
});

test("strict numbers only: thousands separators, units in cells and hex stay text", () => {
  assert.equal(cellNumber("1,000", "."), null);
  assert.equal(cellNumber("12 V", "."), null);
  assert.equal(cellNumber("0x10", "."), null);
  assert.equal(cellNumber("1e-3", "."), 0.001);
  assert.ok(Number.isNaN(cellNumber("", ".")));
});

test("round trip: write then parse gives the same numbers (full precision) and text", () => {
  const rows = [["x [deg]", "y [V]", "label"], [0, 1 / 3, "a"], [1e-12, -2.5e7, 'q"uote, comma'], [7.25, Math.PI, " pad "]];
  const p = parseCsv(toCsv(rows));
  assert.equal(p.header, true);
  assert.deepEqual(p.columns.map((c) => c.unit), ["deg", "V", ""]);
  assert.deepEqual(Array.from(p.values[0]), [0, 1e-12, 7.25]);
  assert.deepEqual(Array.from(p.values[1]), [1 / 3, -2.5e7, Math.PI]);
  assert.deepEqual(p.cells.map((r) => r[2]), ["a", 'q"uote, comma', " pad "]);
});

test("limits: size, columns; BOM stripped", () => {
  assert.throws(() => parseCsv("a,b\n1,2\n", { maxBytes: 4 }), /larger than/);
  assert.throws(() => parseCsv(Array.from({ length: 300 }, (_, i) => i).join(",") + "\n"), /columns/);
  assert.equal(parseCsv("﻿a,b\n1,2\n").columns[0].name, "a");
  assert.equal(headerUnit("B max [T]").unit, "T");
  assert.equal(detectDelimiter("a|b|c\n1|2|3\n"), "|");
});
