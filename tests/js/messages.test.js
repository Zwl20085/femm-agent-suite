// The Messages log reducer: one entry per readable event, kept per job, each once.
import { test } from "node:test";
import assert from "node:assert/strict";
import { messageFromEvent, messagesFromResult, addMessages, filterMessages, unreadCount, markSeen, countsByLevel } from
  "../../src/femm_agent/studio/static/js/messages.js";

test("each event type gives its level and text; progress gives nothing", () => {
  const m = (ev) => messageFromEvent({ seq: 1, t: 0.5, ...ev });
  assert.equal(m({ type: "progress", step: 1, total: 3 }), null);
  assert.deepEqual(m({ type: "queued", position: 3 }), { id: "e1", t: 0.5, level: "info", text: "queued, position 3" });
  assert.equal(m({ type: "stage", stage: "solve", label: "meshing and solving", index: 1, count: 5 }).text,
    "stage 2/5: meshing and solving");
  assert.equal(m({ type: "health", verdict: "FAIL", summary: { passed: 2, failed: 1 } }).level, "error");
  assert.equal(m({ type: "health", verdict: "CHECK", summary: {} }).level, "warn");
  assert.equal(m({ type: "health", verdict: "PASS", summary: {} }).level, "success");
  const err = m({ type: "experiment_error", offer: "back_emf", message: "boom", hint: "try fewer steps" });
  assert.deepEqual([err.level, err.text, err.hint], ["error", "back emf failed: boom", "try fewer steps"]);
  assert.equal(m({ type: "done", state: "done", verdict: "PASS" }).level, "success");
  assert.equal(m({ type: "done", state: "cancelled" }).level, "warn");
  const failed = m({ type: "done", state: "failed", error: { message: "engine lost", hint: "restart" } });
  assert.deepEqual([failed.level, failed.text, failed.hint], ["error", "failed: engine lost", "restart"]);
});

test("entries are kept per job and added once each (a replayed stream adds nothing)", () => {
  let s = { byJob: {}, seen: {} };
  const evs = [{ seq: 0, t: 0, type: "queued", position: 1 }, { seq: 1, t: 0.1, type: "log", message: "hello" }];
  s = addMessages(s, "a", evs.map(messageFromEvent), 100);
  const before = s;
  s = addMessages(s, "a", evs.map(messageFromEvent), 200);
  assert.equal(s, before);
  s = addMessages(s, "b", [messageFromEvent({ seq: 0, t: 0, type: "log", message: "other" })], 300);
  assert.deepEqual(s.byJob.a.map((x) => [x.text, x.at]), [["queued, starting next", 100], ["hello", 100]]);
  assert.equal(s.byJob.b.length, 1);
});

test("unread counts what arrived since the drawer was last read", () => {
  let s = addMessages({ byJob: {}, seen: {} }, "a", [{ id: "1", level: "info", text: "x" }, { id: "2", level: "warn", text: "y" }], 0);
  assert.equal(unreadCount(s, "a"), 2);
  s = markSeen(s, "a");
  assert.equal(unreadCount(s, "a"), 0);
  s = addMessages(s, "a", [{ id: "3", level: "error", text: "z" }], 0);
  assert.equal(unreadCount(s, "a"), 1);
  assert.equal(unreadCount(s, "nobody"), 0);
});

test("filter by level: warn includes errors, others are exact", () => {
  const list = ["info", "success", "warn", "error", "warn"].map((level, i) => ({ id: String(i), level, text: level }));
  assert.equal(filterMessages(list, "all").length, 5);
  assert.deepEqual(filterMessages(list, "warn").map((m) => m.level), ["warn", "error", "warn"]);
  assert.deepEqual(filterMessages(list, "error").map((m) => m.id), ["3"]);
  assert.deepEqual(countsByLevel(list), { info: 1, success: 1, warn: 2, error: 1 });
});

test("a result adds its warnings, doubts and errors with hints", () => {
  const out = messagesFromResult({ experiments: { cogging: { warnings: ["SYNTHETIC"] } }, doubts: ["unchecked"],
    errors: { field: "no png", back_emf: { message: "boom", hint: "h" } } });
  assert.deepEqual(out.map((m) => [m.level, m.text]), [["warn", "cogging: SYNTHETIC"], ["warn", "doubt: unchecked"],
    ["error", "field: no png"], ["error", "back emf: boom"]]);
  assert.equal(out[3].hint, "h");
  assert.deepEqual(messagesFromResult(null), []);
});

test("an error seen as an event is not listed again when the result arrives (calculation and job errors)", () => {
  const evs = [{ seq: 4, t: 1, type: "experiment_error", offer: "cogging", message: "boom", hint: "h" },
    { seq: 9, t: 2, type: "done", state: "failed", error: { message: "engine lost", hint: "restart" } }];
  let s = addMessages({ byJob: {}, seen: {} }, "a", evs.map(messageFromEvent), 1);
  s = addMessages(s, "a", messagesFromResult({ errors: { cogging: { message: "boom", hint: "h" },
    job: { message: "engine lost", hint: "restart" }, field: "no png" } }), 2);
  assert.deepEqual(s.byJob.a.map((m) => m.text), ["cogging failed: boom", "failed: engine lost", "field: no png"]);
});
