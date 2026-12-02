// The mascot's state machine: poses follow the job, celebrations end, idling turns into a nap, and the
// status line only states what the job record says.
import { test } from "node:test";
import assert from "node:assert/strict";
import { nextMascot, statusLine, NAP_AFTER_MS, CELEBRATE_MS } from "../../src/femm_agent/studio/static/js/mascot-state.js";

const job = (state, extra) => ({ id: "j", state, ...extra });

test("poses follow the job: queued, working, sweeping", () => {
  let m = nextMascot(null, null, 0);
  assert.equal(m.pose, "idle");
  m = nextMascot(m, job("queued", { position: 2 }), 10);
  assert.deepEqual([m.pose, m.line], ["queued", "waiting in line, position 2"]);
  m = nextMascot(m, job("running", { label: "meshing and solving", calc: null }), 20);
  assert.deepEqual([m.pose, m.line], ["working", "busy with meshing and solving"]);
  m = nextMascot(m, job("running", { calc: { id: "cogging_torque", step: 7, total: 13 } }), 30);
  assert.deepEqual([m.pose, m.line], ["sweeping", "hopping through cogging torque: step 7 of 13"]);
});

test("done celebrates for CELEBRATE_MS once, then idles; the same finished job does not celebrate again", () => {
  let m = nextMascot(null, job("running", { calc: null }), 0);
  m = nextMascot(m, job("done", { verdict: "PASS" }), 1000);
  assert.deepEqual([m.pose, m.line], ["done", "all done! model health PASS"]);
  m = nextMascot(m, job("done", { verdict: "PASS" }), 1000 + CELEBRATE_MS - 1);
  assert.equal(m.pose, "done");
  m = nextMascot(m, job("done", { verdict: "PASS" }), 1000 + CELEBRATE_MS);
  assert.equal(m.pose, "idle");
  m = nextMascot(m, job("done", { verdict: "PASS" }), 1000 + CELEBRATE_MS + 10);
  assert.equal(m.pose, "idle");
});

test("failed droops and cancelled is dizzy, each held, then idle", () => {
  for (const s of ["failed", "cancelled"]) {
    let m = nextMascot(nextMascot(null, job("running", {}), 0), job(s), 100);
    assert.equal(m.pose, s);
    m = nextMascot(m, job(s), 100 + CELEBRATE_MS);
    assert.equal(m.pose, "idle");
  }
});

test("idling for NAP_AFTER_MS turns into a nap; a new job wakes it", () => {
  let m = nextMascot(null, null, 0);
  m = nextMascot(m, null, NAP_AFTER_MS - 1);
  assert.equal(m.pose, "idle");
  m = nextMascot(m, null, NAP_AFTER_MS);
  assert.equal(m.pose, "nap");
  assert.equal(m.since, 0);
  m = nextMascot(m, job("queued", {}), NAP_AFTER_MS + 5);
  assert.deepEqual([m.pose, m.since], ["queued", NAP_AFTER_MS + 5]);
});

test("status lines name no number the job did not report", () => {
  assert.equal(statusLine("queued", job("queued", { position: 1 })), "waiting for the solver");
  assert.equal(statusLine("working", job("running", {})), "busy with the model");
  assert.equal(statusLine("done", job("done", {})), "all done!");
  // a job that ended with a failed calculation is done, but says so
  assert.equal(statusLine("done", job("done", { verdict: "PASS", failedCalcs: 1 })), "done, but 1 calculation failed (see Messages)");
  assert.equal(statusLine("done", job("done", { failedCalcs: 2 })), "done, but 2 calculations failed (see Messages)");
});
