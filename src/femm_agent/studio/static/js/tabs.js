// The ribbon's tabs (pure): which exist, what the centre shows for each, when a result tab is available
// and its badge, and the setup tabs' change / error counts.

import { SETUP_TABS, tabOfParam } from "./groups.js";

export const RESULT_TABS = ["field", "output", "graphs", "animation", "report"];
export const TABS = Object.freeze([
  { id: "geometry", title: "Geometry", group: "setup", centre: "viewport", mode: "class" },
  { id: "materials", title: "Materials", group: "setup", centre: "viewport", mode: "material" },
  { id: "winding", title: "Winding", group: "setup", centre: "viewport", mode: "winding" },
  { id: "operation", title: "Operation", group: "setup", centre: "viewport", mode: "class" },
  { id: "calculation", title: "Calculation", group: "setup", centre: "viewport", mode: "class" },
  { id: "field", title: "Field", group: "results", centre: "viewport", mode: "field" },
  { id: "output", title: "Output Data", group: "results", centre: "output" },
  { id: "graphs", title: "Graphs", group: "results", centre: "graphs" },
  { id: "animation", title: "Animation", group: "results", centre: "animation" },
  { id: "report", title: "Report", group: "results", centre: "report" },
]);

export function tabById(id) {
  return TABS.find((t) => t.id === id) || null;
}

export function isTab(id) {
  return !!tabById(id);
}

function chartPoints(live) {
  if (!live) return 0;
  return Object.values(live.charts || {}).reduce((n, c) => n + c.pts.length + c.cells.length, 0);
}

function plotImages(res) {
  let n = 0;
  for (const x of Object.values((res && res.experiments) || {})) {
    for (const [k, p] of Object.entries(x.files || {})) if (k.startsWith("png_") && String(p).endsWith(".png")) n++;
  }
  return n;
}

/**
 * Availability of each result tab for the selected job: {tab: {ok, reason, badge, verdict}}.
 * res: the job's result (null while it runs); live: its live record (charts while it runs).
 */
export function resultAvailability(res, live) {
  const none = (reason) => ({ ok: false, reason, badge: null, verdict: null });
  const noJob = "Run a job first (Calculation tab, Ctrl+Enter).";
  if (!res && !live) return Object.fromEntries(RESULT_TABS.map((t) => [t, none(noJob)]));
  const running = !res;
  const waiting = "Available when the selected job has finished.";
  const out = {};
  const field = res && res.field;
  // the viewport draws the field bundle; while the job runs it is there once the field stage is done
  const liveField = running && live && live.stageState && live.stageState.field === "ok";
  out.field = res && res.field_bundle ? { ok: true, reason: "", badge: res.verdict, verdict: res.verdict }
    : liveField ? { ok: true, reason: "", badge: "live", verdict: null }
      : none(running ? "The field appears after the field stage of the run." : "This job has no field bundle (see Report).");
  const headline = res ? (res.headline || []).length + (field && typeof field.B_max_T === "number" ? 1 : 0) : 0;
  out.output = res ? { ok: true, reason: "", badge: String(headline), verdict: null } : none(waiting);
  const curves = Object.keys((res && res.experiments) || {}).filter((k) => (res.experiments[k].rows || []).length).length;
  const livePts = chartPoints(live);
  const liveCurves = live ? Object.values(live.charts || {}).filter((c) => c.pts.length || c.cells.length).length : 0;
  const imgs = plotImages(res);
  // the chart workspace draws from the table bundles: the badge counts the tables (else curves / plot images)
  const tables = Object.keys((res && res.tables) || {}).length;
  out.graphs = tables || curves || imgs || livePts
    ? { ok: true, reason: "", badge: running ? "live" : String(tables || Math.max(curves, imgs, liveCurves)), verdict: null }
    : none(running ? "Curves appear while a calculation runs." : "This job ran no calculation with a curve.");
  const anim = res && res.experiments && res.experiments.animation;
  out.animation = anim && anim.files && anim.files.gif
    ? { ok: true, reason: "", badge: anim.animation ? String(anim.animation.frames) : "gif", verdict: anim.verdict || null }
    : none(running ? waiting : "Select the rotation animation calculation for a machine to get one.");
  const nerr = res ? Object.keys(res.errors || {}).length : 0;
  out.report = res ? { ok: true, reason: "", badge: nerr ? `${nerr} err` : res.verdict, verdict: nerr ? "FAIL" : res.verdict }
    : none(waiting);
  return out;
}

/** {tab: {changed, invalid}} for the setup tabs, from the schema, the form values and the errors. */
export function setupCounts(schema, values, errors) {
  const out = Object.fromEntries(SETUP_TABS.map((t) => [t, { changed: 0, invalid: 0 }]));
  for (const p of (schema && schema.parameters) || []) {
    const t = tabOfParam(p);
    if (JSON.stringify(values[p.name]) !== JSON.stringify(p.default)) out[t].changed++;
    if (errors[p.name]) out[t].invalid++;
  }
  return out;
}

/** Index of the next tab for a roving-tabindex key press (null: not a navigation key). */
export function nextTabIndex(key, i, n) {
  if (key === "ArrowRight") return (i + 1) % n;
  if (key === "ArrowLeft") return (i - 1 + n) % n;
  if (key === "Home") return 0;
  if (key === "End") return n - 1;
  return null;
}
