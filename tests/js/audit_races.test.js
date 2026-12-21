// Races between replies, and state left over from another template or job (form.js, jobs.js, viewport/fieldctl.js, api.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createStore } from "../../src/femm_agent/studio/static/js/store.js";
import { createForm } from "../../src/femm_agent/studio/static/js/form.js";
import { createJobs, isRunKey } from "../../src/femm_agent/studio/static/js/jobs.js";
import { createField } from "../../src/femm_agent/studio/static/js/viewport/fieldctl.js";
import { watchHash } from "../../src/femm_agent/studio/static/js/api.js";
import { newLive } from "../../src/femm_agent/studio/static/js/live.js";
import { DEFAULTS } from "../../src/femm_agent/studio/static/js/viewport/controls.js";

const tick = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };

/** fetch() whose replies the test releases by hand: calls [{path, body, reply(result), fail(status), bytes(buffer)}]. */
function manualFetch() {
  const calls = [];
  globalThis.fetch = (path, opts) => new Promise((resolve) => {
    const json = (status, v) => resolve({ ok: status < 400, status, json: async () => v });
    calls.push({ path, body: opts && opts.body ? JSON.parse(opts.body) : undefined,
      reply: (result) => json(200, { ok: true, result }), fail: (status, error) => json(status, { ok: false, error: error || { message: "no" } }),
      bytes: (b) => resolve({ ok: true, status: 200, arrayBuffer: async () => b }) });
  });
  return calls;
}
const schemaOf = (name) => ({ name, title: name, units: "mm", description: "", parameters: [{ name: "gap", type: "float", unit: "mm", default: 1 }] });

test("two quick template choices: the last one wins whatever order the replies come in", async () => {
  const calls = manualFetch();
  const store = createStore();
  const form = createForm(store);
  const a = form.selectTemplate("aaa"), b = form.selectTemplate("bbb");
  calls[1].reply(schemaOf("bbb"));
  calls[0].reply(schemaOf("aaa"));
  assert.deepEqual([await a, await b], [false, true]);
  assert.equal(store.get().template, "bbb");
  assert.equal(store.get().schema.name, "bbb");
  form.setParam("gap", "1"); // leaves one debounce timer, cleared by the next line's schedule
  form.schedule(0);
  await new Promise((r) => setTimeout(r, 5));
});

test("a validation reply for a value edited since does not mark the new value", async () => {
  const calls = manualFetch();
  const store = createStore({ template: "aaa", schema: schemaOf("aaa"), values: { gap: 1 } });
  const form = createForm(store);
  form.setParam("gap", "9");
  form.schedule(0);
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].body.params, { gap: 9 });
  form.setParam("gap", "2");                                    // before the server refused 9
  calls[0].reply(null);
  calls[0].fail(200, { message: "gap = 9 is too large", field: "gap" });
  await tick();
  assert.deepEqual(store.get().errors, {});
  assert.equal(calls.length, 1, "no preview was asked for the old value");
  form.schedule(1e6);
  form.resetAll();
  await new Promise((r) => setTimeout(r, 5));
});

function runnable(over) {
  return createStore({ template: "t", schema: schemaOf("t"), values: { gap: 1 }, offerSel: { "t:cog": true },
    preview: { offers: [{ id: "cog", title: "c", options: [] }] }, ...over });
}
const formStub = { changed: () => ({}) };
class Events { constructor(url) { this.url = url; this.on = {}; Events.last = this; this.readyState = 1; }
  addEventListener(t, f) { this.on[t] = f; } close() { this.readyState = 2; } }
Events.CLOSED = 2;

test("a second Run while the first is being submitted queues nothing", async () => {
  globalThis.EventSource = Events;
  const calls = manualFetch();
  const jobs = createJobs(runnable(), formStub);
  jobs.run(); jobs.run();
  assert.equal(calls.length, 1);
  calls[0].fail(400);
  await tick();
  jobs.run();
  assert.equal(calls.length, 2, "and Run works again after the reply");
});

test("an option out of range on another template's calculation does not block Run", () => {
  const jobs = createJobs(runnable(), formStub);
  const st = runnable({ offerSel: { "t:cog": true, "old:x": true }, offerInvalid: { "old:x.steps": true } }).get();
  assert.equal(jobs.runBlocker(st), "");
  assert.match(jobs.runBlocker({ ...st, offerInvalid: { "t:cog.steps": true } }), /out of range/);
  assert.equal(jobs.runBlocker({ ...st, offerSel: {}, offerInvalid: { "t:cog.steps": true } }), "");
});

test("a job that ended is loaded even when the queue list still says it runs", async () => {
  const calls = manualFetch();
  const store = createStore({ jobs: [{ id: "j1", state: "running" }], live: { j1: { ...newLive("j1"), state: "done" } } });
  createJobs(store, formStub).select("j1");
  assert.deepEqual(calls.map((c) => c.path), ["/api/jobs/j1"]);
});

test("a stream the browser gave up on: the job's end is read from the job itself", async () => {
  globalThis.EventSource = Events;
  const calls = manualFetch();
  const store = createStore();
  const jobs = createJobs(store, formStub);
  jobs.follow("j1");
  Events.last.onmessage({ data: JSON.stringify({ type: "stage", stage: "build", index: 0, stages: ["build"], seq: 0, t: 0 }) });
  assert.equal(store.get().live.j1.state, "running");
  Events.last.readyState = Events.CLOSED;
  Events.last.onerror();
  calls.find((c) => c.path === "/api/jobs/j1").reply({ job: { id: "j1", state: "failed", error: { message: "x" } }, result: null });
  await tick();
  assert.equal(store.get().live.j1.state, "failed");
  assert.equal(store.get().live.j1.stageState.build, "err");
});

test("comparison: A is the selected job, and a reply for a job no longer selected is dropped", async () => {
  const calls = manualFetch();
  const store = createStore({ selectedId: "sel", live: { other: { ...newLive("other"), state: "done" } } });
  const jobs = createJobs(store, formStub);
  jobs.compareWith("cmp");
  assert.equal(calls[0].path, "/api/jobs/cmp/compare/sel");       // B = cmp against A = sel, the sheet's letters
  jobs.select("other");
  calls[0].reply({ stale: true });
  await tick();
  assert.equal(store.get().compare, null);
});

test("Ctrl+Enter or Cmd+Enter runs, other combinations do not", () => {
  const k = (o) => isRunKey({ key: "Enter", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...o });
  assert.deepEqual([k({ ctrlKey: true }), k({ metaKey: true }), k({}), k({ ctrlKey: true, shiftKey: true })], [true, true, false, false]);
});

test("a new tokenised address in an open tab is noticed; the same token or another fragment is not", () => {
  let fire;
  const got = [];
  const win = { location: { hash: "" }, addEventListener: (t, f) => { assert.equal(t, "hashchange"); fire = f; } };
  watchHash(win, "old", (t) => got.push(t));
  for (const h of ["#token=old", "#og-losses", "", "#token=new"]) { win.location.hash = h; fire(); }
  assert.deepEqual(got, ["new"]);
});

// ---------------------------------------------------------------- the viewport's field
const golden = readFileSync(new URL("../goldens/field_small.hpb", import.meta.url));
const FIELD = golden.buffer.slice(golden.byteOffset, golden.byteOffset + golden.byteLength);

function fieldOf(store) {
  const V = { mode: "field", opts: DEFAULTS, g: null, pv: null };
  return createField(store, V, { rend: null, refresh() {}, probes() {} });
}
const fieldOk = (id) => ({ ...newLive(id), state: "running", stageState: { field: "ok" } });

test("back to the shown job while another job's field loads: the late field is not shown", async () => {
  const calls = manualFetch();
  const store = createStore();
  const f = fieldOf(store);
  f.setJob({ job: "A", field_bundle: "field.hpb" });
  calls[0].bytes(FIELD);
  await tick();
  assert.equal(f.F.job, "A");
  f.setJob({ job: "B", field_bundle: "field.hpb" });
  f.setJob({ job: "A", field_bundle: "field.hpb" });
  calls[1].bytes(FIELD);
  await tick();
  assert.equal(f.F.job, "A");
});

test("a field still loading for a job no longer selected is dropped", async () => {
  const calls = manualFetch();
  const store = createStore();
  const f = fieldOf(store);
  f.setJob({ job: "B", field_bundle: "field.hpb" });
  store.set({ selectedId: "C", live: { C: newLive("C") } });
  f.setJob(null);
  calls[0].bytes(FIELD);
  await tick();
  assert.equal(f.F, null);
});

test("a running job without a readable field is asked for it once, not on every event", async () => {
  const calls = manualFetch();
  const store = createStore({ selectedId: "R", live: { R: fieldOk("R") } });
  const f = fieldOf(store);
  for (let i = 0; i < 4; i++) {
    f.watchRunning();
    if (calls[i]) calls[i].fail(409);
    await tick();
  }
  assert.equal(calls.length, 1);
  assert.match(f.message(null), /could not be loaded/);
  f.setJob({ job: "R", field_bundle: "field.hpb" });              // the finished job is asked again
  assert.equal(calls.length, 2);
});
