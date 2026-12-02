// Progress maths for the status dock (pure): the segmented track, the mascot's place on it, the ETA.
//
// Segment widths are EXPECTED shares, not measurements: fixed weights for the four stages every job runs
// and, for each calculation, a weight that grows with its step count once that count is known (from the
// options the page submitted or from the first progress event). The ETA is measured: it comes only from the
// step rate observed in the running calculation, and is null (shown "–") until MIN_ETA_SAMPLES steps exist.

export const FIXED_WEIGHT = Object.freeze({ build: 1, solve: 2, health: 0.5, field: 1 });
export const CALC_WEIGHT_DEFAULT = 8;        // a calculation whose step count is not known yet
export const CALC_WEIGHT_PER_STEP = 0.25;
export const CALC_WEIGHT_MIN = 3;
export const CALC_WEIGHT_MAX = 40;
export const MIN_ETA_SAMPLES = 3;
export const ETA_WINDOW = 12;                // the rate is taken over the last ETA_WINDOW steps

export const STAGE_TITLES = Object.freeze({ build: "Build", solve: "Solve", health: "Health", field: "Field" });

export function isCalcStage(id) {
  return !Object.prototype.hasOwnProperty.call(FIXED_WEIGHT, id);
}

/** Weight of one calculation from its step count (undefined: not known yet). */
export function calcWeight(steps) {
  if (!(typeof steps === "number" && steps > 0)) return CALC_WEIGHT_DEFAULT;
  return Math.max(CALC_WEIGHT_MIN, Math.min(CALC_WEIGHT_MAX, steps * CALC_WEIGHT_PER_STEP));
}

/** [{id, calc, weight, share, start}] for the job's stage list; shares sum to 1. totals: {calcId: steps}. */
export function stagePlan(stages, totals) {
  const t = totals || {};
  const rows = (stages || []).map((id) => {
    const calc = isCalcStage(id);
    return { id, calc, weight: calc ? calcWeight(t[id]) : FIXED_WEIGHT[id] };
  });
  const sum = rows.reduce((a, r) => a + r.weight, 0) || 1;
  let start = 0;
  return rows.map((r) => {
    const share = r.weight / sum;
    const out = { ...r, share, start };
    start += share;
    return out;
  });
}

/**
 * Segment states and the mascot position for a live job record (see live.js):
 * {segments: [{id, state: done|active|pending|error|cancelled, fill (0..1)}], position (0..1)}.
 * A running calculation fills by step / total; a stage without steps is active with fill 0 and the
 * mascot stands at its start (no invented fraction).
 */
export function trackState(plan, live) {
  const l = live || {};
  const ss = l.stageState || {};
  const terminal = l.state === "done" || l.state === "failed" || l.state === "cancelled";
  let position = 0;
  const segments = plan.map((p, i) => {
    let state = { ok: "done", err: "error", cut: "cancelled" }[ss[p.id]] || "pending";
    const c = l.calc;
    const frac = p.calc && c && c.id === p.id && c.total > 0 ? Math.max(0, Math.min(1, c.step / c.total)) : null;
    // a stage that ended early (failed or cancelled) fills to the step it reached, if it had steps
    let fill = state === "done" ? 1 : state === "error" ? (frac ?? 1) : state === "cancelled" ? (frac ?? 0) : 0;
    if (state === "pending" && i === l.stageIndex && !terminal) {
      state = "active";
      if (frac !== null) fill = frac;
    }
    if (state !== "pending") position = p.start + p.share * fill;
    return { id: p.id, state, fill };
  });
  return { segments, position: Math.max(0, Math.min(1, position)) };
}

/** Seconds left in the running calculation from its observed step rate; null below MIN_ETA_SAMPLES steps. */
export function etaSeconds(samples, total) {
  const s = (samples || []).slice(-ETA_WINDOW);
  if (s.length < MIN_ETA_SAMPLES || !(total > 0)) return null;
  const a = s[0], b = s[s.length - 1];
  const dStep = b.step - a.step;
  const dT = b.elapsed - a.elapsed;
  if (!(dStep > 0) || !(dT >= 0)) return null;
  return Math.max(0, total - b.step) * (dT / dStep);
}

/** Job elapsed seconds now: the last event time plus the wall time since it arrived, while running. */
export function elapsedNow(live, nowMs) {
  const l = live || {};
  if (typeof l.t !== "number") return null;
  const running = l.state === "running" || l.state === "queued";
  return running && typeof l.receivedAt === "number" ? l.t + Math.max(0, nowMs - l.receivedAt) / 1000 : l.t;
}

/** Expected step count of a calculation from the options the page sends (`steps` or `points`). */
export function stepsFromOptions(opts) {
  if (!opts) return undefined;
  for (const k of ["steps", "points"]) if (typeof opts[k] === "number" && opts[k] > 0) return opts[k];
  return undefined;
}
