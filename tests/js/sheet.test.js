// Output Data sheet maths (output/numfmt.js, output/sheet.js, output/stats.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { eng, fullText, pctText } from "../../src/femm_agent/studio/static/js/output/numfmt.js";
import { filterGroups, compareSheets, sheetCsvRows, rowMatches } from "../../src/femm_agent/studio/static/js/output/sheet.js";
import { stats, column, sortOrder, visibleRange, tableCsvRows } from "../../src/femm_agent/studio/static/js/output/stats.js";

const OD = JSON.parse(readFileSync(new URL("../goldens/output_small.json", import.meta.url), "utf-8"));

test("engineering format: plain in [1e-3, 1e6), exponent multiple of 3 outside, integers exact", () => {
  assert.equal(eng(1.23456), "1.235");
  assert.equal(eng(0.0012346), "0.001235");
  assert.equal(eng(0.00012346), "123.5×10⁻⁶");
  assert.equal(eng(-4.2e-7), "−420×10⁻⁹");
  assert.equal(eng(1234567.8), "1.235×10⁶");
  assert.equal(eng(999999.9), "1×10⁶");
  assert.equal(eng(22418), "22418");
  assert.equal(eng(0), "0");
  assert.equal(eng("M-19"), "M-19");
  assert.equal(eng(true), "yes");
  assert.equal(fullText(0.1 + 0.2), "0.30000000000000004");
  assert.equal(pctText(1.2345), "+1.23 %");
  assert.equal(pctText(-0.00042), "−0.00042 %");
});

test("filter matches label, key, unit and group title; empty groups dropped", () => {
  const g = OD.groups;
  const byUnit = filterGroups(g, "ohm");
  assert.deepEqual(byUnit.flatMap((x) => x.rows.map((r) => r.key)), ["derived.circuit.A.R_dc"]);
  assert.deepEqual(filterGroups(g, "torque").map((x) => x.id), ["torque"]);        // the group title matches
  assert.equal(filterGroups(g, "").length, g.length);
  assert.ok(rowMatches({ label: "Copper loss", key: "k" }, "COPPER loss"));
  assert.ok(!rowMatches({ label: "Copper loss", key: "k" }, "copper torque"));
  assert.equal(filterGroups(g, "no such thing").length, 0);
});

test("comparison: delta = B - A, percent of |A|, text change, unit change, keys only in B", () => {
  const b = JSON.parse(JSON.stringify(OD));
  b.groups[0].rows[0].value = OD.groups[0].rows[0].value * 1.1;          // torque +10 %
  b.groups[1].rows.push({ key: "new.row", label: "new", value: 1, unit: "", source: "solve" });
  const steel = b.groups.find((g) => g.id === "materials").rows[0];
  steel.value = "M-27";
  const c = compareSheets(OD, b);
  const k0 = OD.groups[0].rows[0].key;
  assert.ok(Math.abs(c.byKey[k0].delta - OD.groups[0].rows[0].value * 0.1) < 1e-12);
  assert.ok(Math.abs(c.byKey[k0].pct - 10) < 1e-9);
  assert.equal(c.byKey[k0].changed, true);
  assert.equal(c.byKey[steel.key].changed, true);
  assert.equal(c.byKey[steel.key].delta, null);
  assert.deepEqual(c.onlyB.map((x) => x.row.key), ["new.row"]);
  assert.equal(c.changedCount, 2);
  const same = compareSheets(OD, OD);
  assert.equal(same.changedCount, 0);
  const zero = compareSheets({ groups: [{ id: "x", rows: [{ key: "z", value: 0, unit: "W" }] }] },
    { groups: [{ id: "x", rows: [{ key: "z", value: 2, unit: "W" }] }] });
  assert.equal(zero.byKey.z.pct, null);                                   // no percent of a zero A
  const unit = compareSheets({ groups: [{ id: "x", rows: [{ key: "u", value: 1, unit: "H" }] }] },
    { groups: [{ id: "x", rows: [{ key: "u", value: 1, unit: "mH" }] }] });
  assert.equal(unit.byKey.u.delta, null);
  assert.equal(unit.byKey.u.unitDiffers, true);
});

test("sheet CSV rows carry every row with unit, source, check, formula and the comparison", () => {
  const rows = sheetCsvRows(OD.groups);
  assert.equal(rows.length, 1 + OD.groups.reduce((n, g) => n + g.rows.length, 0));
  const r = rows.find((x) => x[2] === "derived.circuit.A.R_dc");
  assert.equal(r[4], "ohm");
  assert.equal(r[5], "derived");
  assert.ok(r[8].includes("V / I"));
  const withB = sheetCsvRows(OD.groups, compareSheets(OD, OD), "job x");
  assert.equal(withB[0].length, 12);
  assert.equal(withB[1][10], 0);
});

test("column statistics skip NaN; sorting keeps NaN last; virtual range", () => {
  const s = stats([1, 3, NaN, -2]);
  assert.deepEqual([s.n, s.nan, s.min, s.max, s.p2p], [3, 1, -2, 3, 5]);
  assert.ok(Math.abs(s.mean - 2 / 3) < 1e-15);
  assert.ok(Math.abs(s.rms - Math.sqrt(14 / 3)) < 1e-15);
  assert.equal(stats([NaN]).mean, null);
  const data = new Float64Array([3, 30, NaN, 10, 1, 20]);         // 3 rows x 2 cols
  assert.deepEqual(Array.from(column(data, 3, 2, 1)), [30, 10, 20]);
  assert.deepEqual(sortOrder(data, 3, 2, 0, 1), [2, 0, 1]);         // column 0 = [3, NaN, 1]: 1, 3, then NaN
  assert.deepEqual(sortOrder(data, 3, 2, 1, -1), [0, 2, 1]);         // column 1 = [30, 10, 20] descending
  assert.deepEqual(sortOrder(new Float64Array([2, NaN, 1]), 3, 1, 0, 1), [2, 0, 1]);
  assert.deepEqual(sortOrder(new Float64Array([2, NaN, 1]), 3, 1, 0, -1), [0, 2, 1]);
  const v = visibleRange(1000, 20, 400, 200, 2);
  assert.deepEqual([v.first, v.last, v.offset, v.total], [18, 32, 360, 20000]);
  const csv = tableCsvRows({ columns: [{ name: "a", unit: "deg" }, { name: "b", unit: "" }], rows: 1, data: new Float64Array([1, NaN]) });
  assert.deepEqual(csv, [["a [deg]", "b"], [1, ""]]);
});
