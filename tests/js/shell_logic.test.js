// Store, ribbon logic and formatters: the remaining pure modules of the shell.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createStore, withKey, INITIAL } from "../../src/femm_agent/studio/static/js/store.js";
import { TABS, RESULT_TABS, resultAvailability, setupCounts, nextTabIndex } from "../../src/femm_agent/studio/static/js/tabs.js";
import { fmt, count, duration, valueUnit, valueText, unitText, showValue } from "../../src/femm_agent/studio/static/js/format.js";
import { dynMin, checkNumber, selectedExperiments } from "../../src/femm_agent/studio/static/js/offers.js";

test("store: frozen state, replaced not mutated; subscribers run only for their keys", () => {
  const s = createStore();
  const s0 = s.get();
  assert.ok(Object.isFrozen(s0));
  assert.equal(s0.activeTab, INITIAL.activeTab);
  const seen = [];
  const off = s.subscribe(["activeTab"], (st, ch) => seen.push([st.activeTab, ch]));
  s.set({ drawerOpen: true });
  s.set({ activeTab: "report", drawerOpen: true });
  s.set({ activeTab: "report" });                         // same value: nobody runs
  assert.deepEqual(seen, [["report", ["activeTab"]]]);
  assert.equal(s0.activeTab, "geometry");                  // the old state object is untouched
  off();
  s.set({ activeTab: "field" });
  assert.equal(seen.length, 1);
  assert.deepEqual(withKey({ a: 1 }, "a", undefined), {});
  assert.deepEqual(withKey({ a: 1 }, "b", 2), { a: 1, b: 2 });
});

test("ribbon: ten tabs, setup then results; result tabs unavailable with a reason before a run", () => {
  assert.deepEqual(TABS.map((t) => t.group), [...Array(5).fill("setup"), ...Array(5).fill("results")]);
  const a = resultAvailability(null, null);
  for (const t of RESULT_TABS) assert.ok(!a[t].ok && a[t].reason, t);
});

test("ribbon: availability and badges follow the selected job's result", () => {
  const res = { verdict: "CHECK", field: { png: "field_B.png", B_max_T: 1.5 }, field_bundle: "field.hpb", headline: [{}, {}], errors: {},
    experiments: { cogging: { rows: [[0, 1]], files: { png_torque: "c/t.png" } } } };
  const a = resultAvailability(res, null);
  assert.deepEqual([a.field.ok, a.field.badge], [true, "CHECK"]);
  assert.deepEqual([a.output.ok, a.output.badge], [true, "3"]);
  assert.deepEqual([a.graphs.ok, a.graphs.badge], [true, "1"]);
  assert.equal(a.animation.ok, false);
  assert.deepEqual([a.report.ok, a.report.badge], [true, "CHECK"]);
  const withErr = resultAvailability({ ...res, errors: { x: "boom" }, field: {}, field_bundle: null }, null);
  assert.deepEqual([withErr.report.badge, withErr.field.ok], ["1 err", false]);
  // the Field tab follows the field BUNDLE (the viewport draws it), not the PNG image
  assert.equal(resultAvailability({ ...res, field_bundle: null }, null).field.ok, false);
  // while the job runs, the field opens as soon as its field stage is done
  const fieldDone = resultAvailability(null, { stageState: { build: "ok", field: "ok", cogging: "running" }, charts: {} });
  assert.deepEqual([fieldDone.field.ok, fieldDone.field.badge], [true, "live"]);
  assert.equal(resultAvailability(null, { stageState: { field: "running" }, charts: {} }).field.ok, false);
  const running = resultAvailability(null, { charts: { c: { pts: [[1, 2]], cells: [] } } });
  assert.deepEqual([running.graphs.ok, running.graphs.badge, running.output.ok], [true, "live", false]);
  // a cancelled job: its result has no rows, its live record has the points it reached
  const cut = resultAvailability({ ...res, experiments: {} }, { charts: { c: { pts: [[1, 2]], cells: [] } } });
  assert.deepEqual([cut.graphs.ok, cut.graphs.badge], [true, "1"]);
  // charts come from the table bundles: four tables and six backend plot images make "4", not "6"
  const imgs = Object.fromEntries([1, 2, 3, 4, 5, 6].map((i) => [`png_${i}`, `c/${i}.png`]));
  const t4 = resultAvailability({ ...res, experiments: { cogging: { rows: [[0, 1]], files: imgs } },
    tables: { a: {}, b: {}, c: {}, d: {} } }, null);
  assert.deepEqual([t4.graphs.ok, t4.graphs.badge], [true, "4"]);
});

test("ribbon: arrow keys wrap, Home / End jump, other keys do nothing", () => {
  assert.equal(nextTabIndex("ArrowRight", 9, 10), 0);
  assert.equal(nextTabIndex("ArrowLeft", 0, 10), 9);
  assert.equal(nextTabIndex("Home", 5, 10), 0);
  assert.equal(nextTabIndex("End", 5, 10), 9);
  assert.equal(nextTabIndex("a", 5, 10), null);
});

test("setup counts: changed and invalid parameters per tab", () => {
  const schema = { parameters: [{ name: "gap", group: "geometry", default: 1 }, { name: "turns", group: "winding", default: 20 },
    { name: "current", group: "excitation", default: 10 }] };
  const c = setupCounts(schema, { gap: 1.2, turns: 20, current: 10 }, { current: { message: "x" } });
  assert.deepEqual(c.geometry, { changed: 1, invalid: 0 });
  assert.deepEqual(c.operation, { changed: 0, invalid: 1 });
  assert.deepEqual(c.winding, { changed: 0, invalid: 0 });
});

test("formatters", () => {
  assert.equal(fmt(1234.5678), "1235");
  assert.equal(fmt(1e-4), "1.000e-4");
  assert.equal(fmt(null), "n/a");
  assert.equal(count(2000000), "2\u2009000\u2009000");
  assert.equal(count(999), "999");
  assert.equal(duration(4.25), "4.3 s");
  assert.equal(duration(42.4), "42 s");
  assert.equal(duration(185), "3 min 05 s");
  assert.equal(duration(-1), "–");
  assert.deepEqual(valueUnit("cogging_torque_Nm"), { label: "cogging torque", unit: "N*m" });
  assert.deepEqual(valueUnit("emf_A_V"), { label: "emf A", unit: "V" });
  assert.deepEqual(valueUnit("angle_deg"), { label: "angle", unit: "deg" });
  assert.deepEqual(valueUnit("slip"), { label: "slip", unit: "" });
  assert.deepEqual(valueUnit("coenergy_J"), { label: "coenergy", unit: "J" });
  assert.equal(valueText({ re: 3, im: 4 }), "5");
  assert.equal(unitText("-"), "");
  assert.equal(showValue(null), "auto");
});

test("offers: the minimum follows another option; selected experiments carry the typed options", () => {
  const o = { id: "cogging", options: [{ name: "steps", type: "int", default: 13, min: 13, max: 361,
    min_rule: { option: "periods", per: 12, plus: 1, floor: 13 } }, { name: "periods", type: "float", default: 1 }] };
  assert.equal(dynMin(o, {}, o.options[0]), 13);
  assert.equal(dynMin(o, { periods: 2 }, o.options[0]), 25);
  assert.equal(checkNumber(o, { periods: 2 }, o.options[0], "24").bad, true);
  assert.equal(checkNumber(o, { periods: 2 }, o.options[0], "25").bad, false);
  assert.equal(checkNumber(o, {}, o.options[0], "13.5").bad, true);
  const sel = selectedExperiments("t", [o, { id: "b", options: [] }], { "t:cogging": true }, { "t:cogging": { steps: 30 } });
  assert.deepEqual(sel, [{ id: "cogging", options: { steps: 30 } }]);
});

test("address fragment: the token, a known tab and the drawer; nothing else is taken", async () => {
  const { parseHash } = await import("../../src/femm_agent/studio/static/js/api.js");
  const tabs = TABS.map((t) => t.id);
  assert.deepEqual(parseHash("#token=abc_DEF-1&tab=report&messages=open", tabs), { token: "abc_DEF-1", tab: "report", messages: true });
  assert.deepEqual(parseHash("#tab=nope&messages=1&token=bad<script>", tabs), { token: null, tab: null, messages: false });
  assert.deepEqual(parseHash("", tabs), { token: null, tab: null, messages: false });
  assert.equal(parseHash("#token=" + "a".repeat(129), tabs).token, null);
});
