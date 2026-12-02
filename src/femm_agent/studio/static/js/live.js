// The live record of one job, built from its server-sent events (pure reducer: returns a new record).
// Event shapes: docs/dev/studio-protocol.md, ProgressEvent (queued, stage, progress, health, experiment_done,
// experiment_error, log, done). Events are applied once each (by seq), so a replayed stream is harmless.

const MAX_POINTS = 5000;     // a live curve keeps at most this many points (the table bundle keeps all rows)

export function newLive(jobId, totals) {
  return {
    jobId, state: "connecting", position: 0, stages: [], stageIndex: -1, stage: null, label: "", stageState: {},
    calc: null, totals: { ...(totals || {}) }, t: null, receivedAt: null, verdict: null, health: null, error: null,
    charts: {}, chartOrder: [], lastSeq: -1, solvesBy: {},
  };
}

function startChart(live, id, spec) {
  if (!spec || live.charts[id]) return live;
  const c = { id, title: spec.title || id, kind: spec.kind || "line", x: spec.x, y: spec.y, z: spec.z,
    xlabel: spec.xlabel, ylabel: spec.ylabel, zlabel: spec.zlabel, pts: [], cells: [], state: "running" };
  return { ...live, charts: { ...live.charts, [id]: c }, chartOrder: [...live.chartOrder, id] };
}

/** A chart with one more measured point (grid charts average repeated (x, y) cells); null if not plottable. */
export function addPoint(c, values) {
  const x = values && values[c.x], y = values && values[c.y];
  if (typeof x !== "number" || typeof y !== "number") return null;
  if (c.kind === "grid") {
    const z = values[c.z];
    if (typeof z !== "number") return null;
    const i = c.cells.findIndex((q) => q.x === x && q.y === y);
    const cell = i >= 0 ? { ...c.cells[i], sum: c.cells[i].sum + z, n: c.cells[i].n + 1 } : { x, y, sum: z, n: 1 };
    const cells = i >= 0 ? c.cells.map((q, k) => (k === i ? cell : q)) : [...c.cells, cell];
    return { ...c, cells };
  }
  if (c.pts.length >= MAX_POINTS) return c;
  return { ...c, pts: [...c.pts, [x, y]] };
}

function setChartState(live, id, state) {
  const c = live.charts[id];
  return c ? { ...live, charts: { ...live.charts, [id]: { ...c, state } } } : live;
}

function onStage(live, ev) {
  const stages = ev.stages || live.stages;
  const stageState = { ...live.stageState };
  for (let i = 0; i < ev.index; i++) if (stageState[stages[i]] !== "err") stageState[stages[i]] = "ok";
  stageState[ev.stage] = "running";
  let next = { ...live, state: "running", stages, stageIndex: ev.index, stage: ev.stage, label: ev.label || ev.stage,
    stageState, calc: null };
  if (ev.chart) next = startChart(next, ev.stage, ev.chart);
  return next;
}

function onProgress(live, ev) {
  const id = ev.offer || ev.experiment;
  let next = live;
  if (ev.step && ev.total) {
    const prev = live.calc && live.calc.id === id ? live.calc : { id, samples: [], values: null };
    const samples = typeof ev.elapsed_s === "number" && !ev.done
      ? [...prev.samples.slice(-23), { step: ev.step, elapsed: ev.elapsed_s }] : prev.samples;
    next = { ...live, calc: { ...prev, id, step: ev.step, total: ev.total, solves: ev.solves ?? prev.solves,
      elapsed: ev.elapsed_s ?? prev.elapsed, samples, values: ev.values || prev.values,
      units: ev.units || (ev.values ? null : prev.units) || null },
    totals: live.totals[id] === ev.total ? live.totals : { ...live.totals, [id]: ev.total } };
    if (typeof ev.solves === "number") next = { ...next, solvesBy: { ...next.solvesBy, [id]: ev.solves } };
  }
  const c = next.charts[id];
  if (c && ev.values) {
    const nc = addPoint(c, ev.values);
    if (nc && nc !== c) next = { ...next, charts: { ...next.charts, [id]: nc } };
  }
  return next;
}

function onDone(live, ev) {
  const ok = ev.state === "done";
  const stageState = { ...live.stageState };
  // a stage running when the job ended: done, cut short (cancelled) or failed
  const end = ok ? "ok" : ev.state === "cancelled" ? "cut" : "err";
  for (const s of live.stages) if (stageState[s] === "running") stageState[s] = end;
  const charts = {};
  for (const [k, c] of Object.entries(live.charts)) charts[k] = c.state === "running" ? { ...c, state: ok ? "ok" : "err" } : c;
  return { ...live, state: ev.state, stageState, charts, verdict: ev.verdict || live.verdict, error: ev.error || null };
}

/** The record after one event. nowMs: the wall-clock arrival time (for the ticking elapsed time). */
export function reduceLive(live, ev, nowMs) {
  if (!ev || typeof ev.seq !== "number" || ev.seq <= live.lastSeq) return live;
  let next = { ...live, lastSeq: ev.seq, t: typeof ev.t === "number" ? ev.t : live.t, receivedAt: nowMs };
  switch (ev.type) {
    case "queued":
      return { ...next, state: next.state === "connecting" || next.state === "queued" ? "queued" : next.state,
        position: ev.position || 0 };
    case "stage":
      return onStage(next, ev);
    case "progress":
      return onProgress(next, ev);
    case "health":
      return { ...next, health: { verdict: ev.verdict, summary: ev.summary } };
    case "experiment_done":
      next = setChartState(next, ev.offer, "ok");
      return { ...next, stageState: { ...next.stageState, [ev.offer]: "ok" } };
    case "experiment_error":
      next = setChartState(next, ev.offer, "err");
      return { ...next, stageState: { ...next.stageState, [ev.offer]: "err" } };
    case "done":
      return onDone(next, ev);
    default:
      return next;
  }
}

/**
 * {label, unit} of a progress value key from the event's `units` map (schema 1.1): the backend's unit, else NO unit
 * (never guessed from the name). The label drops a trailing "_<unit suffix>" only when a unit was given.
 */
export function valueLabel(key, units) {
  const k = String(key);
  const u = units && typeof units[k] === "string" ? units[k] : "";
  if (!u) return { label: k.replace(/_/g, " "), unit: "" };
  const m = /^(.+)_[A-Za-z0-9]+$/.exec(k);
  return { label: (m ? m[1] : k).replace(/_/g, " "), unit: u };
}

export function isTerminal(state) {
  return state === "done" || state === "failed" || state === "cancelled";
}

/** Solves the calculations reported so far (the last `solves` count of each), summed. */
export function solvesSoFar(live) {
  if (!live) return 0;
  return Object.values(live.solvesBy || {}).reduce((a, n) => a + n, 0);
}
