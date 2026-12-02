// Status dock maths: expected stage shares, segment fill, mascot position, measured ETA.
import { test } from "node:test";
import assert from "node:assert/strict";
import { stagePlan, trackState, etaSeconds, elapsedNow, calcWeight, stepsFromOptions, FIXED_WEIGHT,
  CALC_WEIGHT_DEFAULT, MIN_ETA_SAMPLES } from "../../src/femm_agent/studio/static/js/progress.js";

const STAGES = ["build", "solve", "health", "field", "cogging", "back_emf"];

test("shares are the weights normalised, in stage order, contiguous from 0 to 1", () => {
  const plan = stagePlan(STAGES, { cogging: 61 });
  const w = [FIXED_WEIGHT.build, FIXED_WEIGHT.solve, FIXED_WEIGHT.health, FIXED_WEIGHT.field, 61 * 0.25, CALC_WEIGHT_DEFAULT];
  const sum = w.reduce((a, b) => a + b, 0);
  assert.deepEqual(plan.map((p) => p.id), STAGES);
  plan.forEach((p, i) => {
    assert.ok(Math.abs(p.share - w[i] / sum) < 1e-12, p.id);   // exact up to one rounding of the division
    if (i) assert.ok(Math.abs(p.start - (plan[i - 1].start + plan[i - 1].share)) < 1e-12);
  });
  assert.equal(plan[0].start, 0);
  const last = plan[plan.length - 1];
  assert.ok(Math.abs(last.start + last.share - 1) < 1e-12);
  assert.deepEqual(plan.map((p) => p.calc), [false, false, false, false, true, true]);
});

test("a calculation's weight grows with its steps, clamped; unknown steps take the default", () => {
  assert.equal(calcWeight(undefined), CALC_WEIGHT_DEFAULT);
  assert.equal(calcWeight(1), 3);
  assert.equal(calcWeight(40), 10);
  assert.equal(calcWeight(100000), 40);
  assert.equal(stepsFromOptions({ steps: 61 }), 61);
  assert.equal(stepsFromOptions({ points: 10 }), 10);
  assert.equal(stepsFromOptions({ rpm: 1500 }), undefined);
});

test("segments: done before the active stage, active fills by step / total, pending after", () => {
  const plan = stagePlan(STAGES, { cogging: 40 });
  const live = { state: "running", stageIndex: 4, stageState: { build: "ok", solve: "ok", health: "ok", field: "ok", cogging: "running" },
    calc: { id: "cogging", step: 10, total: 40 } };
  const t = trackState(plan, live);
  assert.deepEqual(t.segments.map((s) => s.state), ["done", "done", "done", "done", "active", "pending"]);
  assert.equal(t.segments[4].fill, 0.25);
  assert.ok(Math.abs(t.position - (plan[4].start + 0.25 * plan[4].share)) < 1e-12);
});

test("a stage without steps is active with fill 0: the mascot stands at its start", () => {
  const plan = stagePlan(STAGES, {});
  const t = trackState(plan, { state: "running", stageIndex: 1, stageState: { build: "ok", solve: "running" }, calc: null });
  assert.deepEqual(t.segments.slice(0, 3).map((s) => [s.state, s.fill]), [["done", 1], ["active", 0], ["pending", 0]]);
  assert.equal(t.position, plan[1].start);
});

test("done ends at 1; a failed stage is an error segment and the position stays there", () => {
  const plan = stagePlan(["build", "solve"], {});
  assert.equal(trackState(plan, { state: "done", stageIndex: 1, stageState: { build: "ok", solve: "ok" } }).position, 1);
  const f = trackState(plan, { state: "failed", stageIndex: 1, stageState: { build: "ok", solve: "err" } });
  assert.deepEqual(f.segments.map((s) => s.state), ["done", "error"]);
  assert.equal(f.position, 1);
  const c = trackState(stagePlan(STAGES, {}), { state: "cancelled", stageIndex: 2, stageState: { build: "ok", solve: "ok", health: "running" } });
  assert.equal(c.segments[2].state, "pending");        // a cancelled stage is not drawn as running
});

test("a calculation cut short fills to the step it reached and the mascot stays there", () => {
  const plan = stagePlan(STAGES, { cogging: 40 });
  const ss = { build: "ok", solve: "ok", health: "ok", field: "ok" };
  const calc = { id: "cogging", step: 10, total: 40 };
  const cut = trackState(plan, { state: "cancelled", stageIndex: 4, stageState: { ...ss, cogging: "cut" }, calc });
  assert.deepEqual([cut.segments[4].state, cut.segments[4].fill], ["cancelled", 0.25]);
  assert.ok(Math.abs(cut.position - (plan[4].start + 0.25 * plan[4].share)) < 1e-12);
  const failed = trackState(plan, { state: "failed", stageIndex: 4, stageState: { ...ss, cogging: "err" }, calc });
  assert.deepEqual([failed.segments[4].state, failed.segments[4].fill], ["error", 0.25]);
  assert.equal(failed.segments[5].state, "pending");
});

test("ETA: none below the minimum number of steps, then (total - step) x observed seconds per step", () => {
  const s = [{ step: 1, elapsed: 0.5 }, { step: 2, elapsed: 1.0 }];
  assert.equal(MIN_ETA_SAMPLES, 3);
  assert.equal(etaSeconds(s, 10), null);
  const s3 = [...s, { step: 3, elapsed: 1.5 }];
  assert.equal(etaSeconds(s3, 10), 7 * 0.5);
  assert.equal(etaSeconds([{ step: 1, elapsed: 0 }, { step: 3, elapsed: 4 }, { step: 5, elapsed: 8 }], 5), 0);
  assert.equal(etaSeconds(s3, 0), null);
  assert.equal(etaSeconds([{ step: 2, elapsed: 1 }, { step: 2, elapsed: 1 }, { step: 2, elapsed: 1 }], 9), null);
});

test("ETA follows the recent rate (window of the last steps)", () => {
  const slow = Array.from({ length: 20 }, (_, i) => ({ step: i + 1, elapsed: (i + 1) * 2 }));
  const fast = Array.from({ length: 12 }, (_, i) => ({ step: 21 + i, elapsed: 40 + (i + 1) * 0.5 }));
  assert.equal(etaSeconds([...slow, ...fast], 42), (42 - 32) * 0.5);
});

test("elapsed ticks with the wall clock while running and stops at the last event otherwise", () => {
  assert.equal(elapsedNow({ state: "running", t: 3, receivedAt: 1000 }, 3500), 5.5);
  assert.equal(elapsedNow({ state: "done", t: 3, receivedAt: 1000 }, 9000), 3);
  assert.equal(elapsedNow({ state: "running", t: null }, 9000), null);
});
