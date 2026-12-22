// Lists that must survive progress events and queue polls, the lost GPU context, and two formatters.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installDom } from "./fakedom.js";
import { createStore } from "../../src/femm_agent/studio/static/js/store.js";
import { historyPanel } from "../../src/femm_agent/studio/static/js/panels/history.js";
import { mountDrawer } from "../../src/femm_agent/studio/static/js/shell/drawer.js";
import { onChange, refill, el } from "../../src/femm_agent/studio/static/js/dom.js";
import { createRenderer } from "../../src/femm_agent/studio/static/js/viewport/gl.js";
import { newLive } from "../../src/femm_agent/studio/static/js/live.js";
import { decodeBundle } from "../../src/femm_agent/studio/static/js/bundle.js";
import { duration } from "../../src/femm_agent/studio/static/js/format.js";
import { parseCsv } from "../../src/femm_agent/studio/static/js/output/csv.js";

const dom = installDom();
const JOBS = [{ id: "20260101-000000-aaaaaa", template: "t", experiments: ["cogging"], state: "running", created: 1 },
  { id: "20260101-000000-bbbbbb", template: "t", experiments: [], state: "done", created: 1 },
  { id: "20260101-000000-cccccc", template: "t", experiments: [], state: "done", created: 1 }];
const copy = (x) => JSON.parse(JSON.stringify(x));

test("onChange redraws on another key only; refill keeps the focus by key", () => {
  let n = 0;
  const draw = onChange(() => { n++; });
  assert.deepEqual([draw([1, "a"]), draw([1, "a"]), draw([2, "a"])], [true, false, true]);
  assert.equal(n, 2);
  const box = dom.node();
  refill(box, el("button", { "data-focus": "x" }));
  box.children[0].focus();
  refill(box, el("button", { "data-focus": "y" }), el("button", { "data-focus": "x" }));
  assert.equal(document.activeElement, box.children[1]);
});

test("job history: a progress event or an unchanged poll keeps the buttons, the focus and the compare choice", () => {
  const store = createStore({ jobs: JOBS, selectedId: JOBS[1].id, activeTab: "output", result: { verdict: "PASS" } });
  const root = dom.node();
  historyPanel(root, { store, jobs: {} });
  const btn = root.querySelector(".hjob"), sel = root.querySelector("select"), opt = sel.children[0];
  btn.focus();
  store.set({ live: { [JOBS[0].id]: { ...newLive(JOBS[0].id), t: 1 } } });
  store.set({ jobs: copy(JOBS).map((j) => ({ ...j, elapsed_s: 5 })) });
  assert.equal(root.querySelector(".hjob"), btn);
  assert.equal(sel.children[0], opt);
  assert.equal(document.activeElement, btn);
  store.set({ jobs: copy(JOBS).map((j) => ({ ...j, state: "done" })) });       // a real change redraws, focus kept
  assert.notEqual(root.querySelector(".hjob"), btn);
  assert.equal(document.activeElement, root.querySelector(".hjob"));
  assert.equal(sel.children.length, 2);
});

test("messages: a poll does not rebuild the log, and a reader who scrolled up stays there", () => {
  const id = JOBS[0].id;
  const entry = (i) => ({ id: "e" + i, t: i, at: 0, level: "info", text: "m" + i });
  const log = (n) => ({ byJob: { [id]: Array.from({ length: n }, (_, i) => entry(i)) }, seen: { [id]: n } });
  const store = createStore({ jobs: JOBS, followId: id, drawerOpen: true, messages: log(3) });
  const root = dom.node();
  mountDrawer(root, { store });
  const list = root.querySelector(".drawer-list"), row = list.children[0], opt = root.querySelector("option");
  store.set({ jobs: copy(JOBS) });
  assert.equal(list.children[0], row);
  assert.equal(root.querySelector("option"), opt);
  Object.assign(list, { scrollHeight: 1000, clientHeight: 100, scrollTop: 200 });
  store.set({ messages: log(4) });
  assert.equal(list.children.length, 4);
  assert.equal(list.scrollTop, 200);
  list.scrollTop = 890;                                          // at the end: follows
  store.set({ messages: log(5) });
  assert.equal(list.scrollTop, 1000);
  list.scrollTop = 0;
  store.set({ drawerOpen: false });
  store.set({ drawerOpen: true });
  assert.equal(list.scrollTop, 1000, "reopened at the end");
});

test("a lost WebGL context is asked back, and everything is built and uploaded again", () => {
  const made = { createProgram: 0, createTexture: 0 };
  const gl = new Proxy({}, { get: (_, k) => {
    if (k in made) return () => { made[k]++; return {}; };
    if (k === "getProgramParameter") return (p, what) => (what === "ACTIVE_UNIFORMS" ? 0 : true);
    if (k === "getParameter") return () => 4096;
    if (k === "getShaderParameter") return () => true;
    if (k === "getExtension") return () => null;
    if (/^[A-Z0-9_]+$/.test(String(k))) return String(k);
    return () => ({});
  } });
  const canvas = Object.assign(dom.node("canvas"), { getContext: () => gl });
  const F = { n: 3, m: 1, nodes: new Float32Array(6), tris: new Uint32Array([0, 1, 2]), B: new Float32Array(2), A: null };
  let restored = 0;
  const r = createRenderer(canvas, () => { restored++; assert.equal(r.hasField(), false); r.setField(F, new Int32Array(1)); });
  r.setField(F, new Int32Array(1));
  const before = made.createTexture;
  let prevented = false;
  canvas.fire("webglcontextlost", { preventDefault: () => { prevented = true; } });
  assert.ok(prevented, "without preventDefault the browser never restores the context");
  canvas.fire("webglcontextrestored");
  assert.deepEqual([restored, made.createProgram, made.createTexture, r.hasField()], [1, 2, 2 * before, true]);
  r.destroy();
  canvas.fire("webglcontextrestored");
  assert.equal(restored, 1);
});

test("durations round before they are split into units", () => {
  assert.deepEqual([9.97, 59.7, 119.6, 125, 3599.7, 7199].map(duration),
    ["10 s", "1 min 00 s", "2 min 00 s", "2 min 05 s", "1 h 00 min", "2 h 00 min"]);
});

test("a CSV of 150 000 rows loads (the stated limit is 200 000)", () => {
  assert.equal(parseCsv("x,y\n" + "1,2\n".repeat(150000)).rows, 150000);
});

test("a byte order mark before the bundle header is refused, as the Python reader does", () => {
  const text = new TextEncoder().encode('\ufeff{"arrays":[],"data_bytes":0,"kind":"table","meta":{},"schema_version":"1.0"}');
  const buf = new Uint8Array(Math.ceil((12 + text.length) / 8) * 8);
  buf.set(new TextEncoder().encode("HPBNDL"));
  new DataView(buf.buffer).setUint16(6, 1, true);
  new DataView(buf.buffer).setUint32(8, text.length, true);
  buf.set(text, 12);
  assert.throws(() => decodeBundle(buf.buffer), /not JSON/);
});
