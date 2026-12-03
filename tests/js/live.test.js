// The live job record built from server-sent events (the event shapes the mock and FEMM 5 backends emit).
import { test } from "node:test";
import assert from "node:assert/strict";
import { newLive, reduceLive, addPoint, solvesSoFar } from "../../src/femm_agent/studio/static/js/live.js";

const STAGES = ["build", "solve", "health", "field", "cogging"];
const CHART = { x: "angle_deg", y: "cogging_torque_Nm", xlabel: "angle", ylabel: "torque", title: "Cogging" };

function run(events) {
  return events.reduce((l, ev, i) => reduceLive(l, { seq: i, t: i * 0.1, ...ev }, 1000 + i), newLive("j1"));
}

const EVENTS = [
  { type: "queued", position: 2 },
  { type: "stage", stage: "build", label: "building", index: 0, count: 5, stages: STAGES },
  { type: "stage", stage: "solve", label: "solving", index: 1, count: 5, stages: STAGES },
  { type: "stage", stage: "health", label: "health check", index: 2, count: 5, stages: STAGES },
  { type: "health", verdict: "PASS", summary: { verdict: "PASS", passed: 3, failed: 0 } },
  { type: "stage", stage: "field", label: "field", index: 3, count: 5, stages: STAGES },
  { type: "stage", stage: "cogging", label: "cogging", index: 4, count: 5, stages: STAGES, chart: CHART },
  { type: "progress", offer: "cogging", step: 1, total: 3, solves: 1, elapsed_s: 0.0, values: { angle_deg: 0, cogging_torque_Nm: 0.5 } },
  { type: "progress", offer: "cogging", step: 2, total: 3, solves: 2, elapsed_s: 0.2, values: { angle_deg: 5, cogging_torque_Nm: -0.5 } },
];

test("stages mark the earlier ones done and the current one running; queue position kept", () => {
  assert.equal(run(EVENTS.slice(0, 1)).state, "queued");
  assert.equal(run(EVENTS.slice(0, 1)).position, 2);
  const l = run(EVENTS.slice(0, 3));
  assert.equal(l.state, "running");
  assert.deepEqual(l.stageState, { build: "ok", solve: "running" });
  assert.equal(l.stageIndex, 1);
  assert.equal(l.label, "solving");
});

test("progress fills the calculation record, its samples and its chart", () => {
  const l = run(EVENTS);
  assert.deepEqual([l.calc.id, l.calc.step, l.calc.total, l.calc.solves], ["cogging", 2, 3, 2]);
  assert.deepEqual(l.calc.samples, [{ step: 1, elapsed: 0 }, { step: 2, elapsed: 0.2 }]);
  assert.deepEqual(l.calc.values, { angle_deg: 5, cogging_torque_Nm: -0.5 });
  assert.equal(l.totals.cogging, 3);
  assert.deepEqual(l.charts.cogging.pts, [[0, 0.5], [5, -0.5]]);
  assert.deepEqual(l.chartOrder, ["cogging"]);
  assert.equal(l.health.verdict, "PASS");
  assert.equal(solvesSoFar(l), 2);
});

test("a replayed or older event changes nothing; the reducer never mutates its input", () => {
  const l = run(EVENTS);
  const frozen = JSON.stringify(l);
  const again = reduceLive(l, { seq: 8, t: 9, ...EVENTS[8] }, 5000);
  assert.equal(again, l);
  const next = reduceLive(l, { seq: 9, t: 1, type: "progress", offer: "cogging", step: 3, total: 3, solves: 3, elapsed_s: 0.4,
    values: { angle_deg: 10, cogging_torque_Nm: 0 } }, 6000);
  assert.equal(JSON.stringify(l), frozen);
  assert.equal(next.charts.cogging.pts.length, 3);
  assert.equal(l.charts.cogging.pts.length, 2);
});

test("done: running stages and charts settle to ok (or err when the job failed)", () => {
  const ok = reduceLive(run(EVENTS), { seq: 20, t: 2, type: "done", state: "done", verdict: "PASS" }, 9000);
  assert.equal(ok.state, "done");
  assert.equal(ok.stageState.cogging, "ok");
  assert.equal(ok.charts.cogging.state, "ok");
  const bad = reduceLive(run(EVENTS), { seq: 20, t: 2, type: "done", state: "failed", error: { message: "boom", hint: "h" } }, 9000);
  assert.equal(bad.stageState.cogging, "err");
  assert.equal(bad.error.message, "boom");
  const cut = reduceLive(run(EVENTS), { seq: 20, t: 2, type: "done", state: "cancelled" }, 9000);
  assert.deepEqual([cut.stageState.cogging, cut.stageState.build, cut.charts.cogging.state], ["cut", "ok", "err"]);
});

test("experiment_error marks the calculation failed and the job runs on", () => {
  const l = reduceLive(run(EVENTS), { seq: 30, t: 3, type: "experiment_error", offer: "cogging", message: "x" }, 1);
  assert.equal(l.stageState.cogging, "err");
  assert.equal(l.charts.cogging.state, "err");
  assert.equal(l.state, "running");
});

test("grid charts average repeated cells; non-numbers are not plotted", () => {
  const c = { kind: "grid", x: "id", y: "iq", z: "T", pts: [], cells: [] };
  const c1 = addPoint(c, { id: 1, iq: 2, T: 4 });
  const c2 = addPoint(c1, { id: 1, iq: 2, T: 6 });
  assert.deepEqual(c2.cells, [{ x: 1, y: 2, sum: 10, n: 2 }]);
  assert.equal(addPoint(c, { id: 1, iq: null, T: 1 }), null);
  assert.equal(addPoint({ ...c, kind: "line" }, { id: { re: 1, im: 0 }, iq: 1 }), null);
});

test("progress units come from the event (schema 1.1); no units means no unit, never a guess", async () => {
  const { valueLabel } = await import("../../src/femm_agent/studio/static/js/live.js");
  const withUnits = run([...EVENTS.slice(0, 7), { type: "progress", offer: "cogging", step: 1, total: 3, values: { angle_deg: 0, cogging_torque_Nm: 0.5 },
    units: { angle_deg: "deg", cogging_torque_Nm: "N*m" } }]);
  assert.deepEqual(withUnits.calc.units, { angle_deg: "deg", cogging_torque_Nm: "N*m" });
  assert.deepEqual(valueLabel("cogging_torque_Nm", withUnits.calc.units), { label: "cogging torque", unit: "N*m" });
  const without = run(EVENTS);
  assert.equal(without.calc.units, null);
  assert.deepEqual(valueLabel("cogging_torque_Nm", without.calc.units), { label: "cogging torque Nm", unit: "" });
  assert.deepEqual(valueLabel("slip", { slip: "" }), { label: "slip", unit: "" });
});
