// The comparison details: the letters and the sign match the sheet (A = this job, B = the compare job), and a
// calculation with nothing in common is not reported as "0 values differ".
import { test } from "node:test";
import assert from "node:assert/strict";
import { installDom } from "./fakedom.js";
import { renderCompare } from "../../src/femm_agent/studio/static/js/output/compare.js";

const dom = installDom();
const job = (id) => ({ id, template: "spm", verdict: "PASS", experiments: ["cogging"] });
const calc = (more) => ({ id: "cogging", title: "Cogging torque", verdict: "PASS", verdict_a: "PASS", verdict_b: "PASS",
  curve: null, summary: [], columns: [], n_differences: 0, same_within_rtol: false, rtol: 0.02, ...more });
const render = (more) => {
  const box = dom.node();
  renderCompare(box, { a: job("20260101-000000-aaaaaa"), b: job("20260101-000000-bbbbbb"), same_template: true, verdict: "PASS",
    params: [], headline: [], experiments: [], only_a: [], only_b: [], doubts: [], ...more });
  return box.textContent;
};

test("A is this job, B the compare job, the difference is B - A", () => {
  const h = { label: "torque", source: "cogging", unit: "N*m", a: 2, b: 3, diff: 1, rel_pct: 50, verdict: "PASS" };
  const text = render({ headline: [h] });
  assert.match(text, /Job 20260101-000000-bbbbbb \(B\) vs this job \(A\)/);
  assert.match(text, /\+1/);
});

test("nothing compared is said, not counted as zero differences", () => {
  assert.match(render({ experiments: [calc()] }), /Nothing in common to compare/);
  const row = { key: "p", a: 1, b: 1, diff: 0, rel_diff: 0, differs: false };
  const text = render({ experiments: [calc({ summary: [row], same_within_rtol: true })] });
  assert.match(text, /0 values differ by more than 2 %/);
  assert.doesNotMatch(text, /Nothing in common/);
});

test("a NaN on one side has no relative difference", () => {
  const row = (a, b) => ({ key: "thd", a, b, diff: null, rel_diff: null, differs: true });
  for (const [a, b] of [[2, null], [null, 2], [null, null]]) {
    const text = render({ experiments: [calc({ summary: [row(a, b)], n_differences: 1 })] });
    assert.match(text, /thd/);
    assert.doesNotMatch(text, /\d %(?! \()/);
  }
  assert.match(render({ experiments: [calc({ summary: [row(2, 3)], n_differences: 1 })] }), /\+50\.0 %/);
});

test("curves that share no point are said next to the count", () => {
  const row = { key: "p", a: 1, b: 1, diff: 0, rel_diff: 0, differs: false };
  assert.match(render({ experiments: [calc({ summary: [row], not_compared: "no row" })] }), /No row at the same point/);
  assert.doesNotMatch(render({ experiments: [calc({ summary: [row] })] }), /No row at the same point/);
});
