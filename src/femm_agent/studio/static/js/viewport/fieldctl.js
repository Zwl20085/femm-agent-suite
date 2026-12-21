// Which field the viewport shows and its GPU copy: the selected job's field bundle (also while the job still runs,
// as soon as its field stage is done), the compare job's field for the difference mode, the element -> region map,
// the colour scales, the notes, and the timings shown under "Field info".

import { fmt, count, bytes } from "../format.js";
import { staleParams } from "../params.js";
import { loadField, facesOf, nodalOf } from "./fieldload.js";
import { fieldScales } from "./fieldview.js";
import { sameMesh } from "./fieldmath.js";

const ms = (v) => (typeof v === "number" ? `${v.toFixed(1)} ms` : "–");
const avg = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : NaN);

export function createField(store, V, hooks) {
  const S = { F: null, res: null, seq: 0, loading: null, error: null, failed: null, cmp: null, cmpJob: null, cmpErr: null, cmpLoading: null,
    scKey: null, sc: null, pendingFirst: null, hover: [], perf: {} };
  const rend = hooks.rend;

  function mismatch() {
    return !!(S.F && S.res && V.pv && S.res.template !== V.pv.template);
  }

  function faceMap(F) {
    if (!V.g || mismatch()) return { map: new Int32Array(F.m).fill(-1), method: "none (the outlines are of another model)", ms: 0 };
    return facesOf(F, V.g);
  }

  function upload() {
    const F = S.F;
    if (!rend || !F) return;
    const t0 = performance.now();
    const fm = faceMap(F);
    const t1 = performance.now();
    rend.setField(F, fm.map);
    if (V.opts.smooth) rend.setNodalB(nodalOf(F), F.n);
    syncCompare();
    const t2 = performance.now();
    S.perf = { ...F.perf, faces_ms: fm.ms !== undefined ? t1 - t0 : 0, facesMethod: fm.method, upload_ms: t2 - t1 };
    S.pendingFirst = t2;
  }

  async function load(jobId) {
    if (S.loading === jobId) return;
    if (S.F && S.F.job === jobId) {              // already shown: drop another job's field still on its way
      if (S.loading) { S.seq++; S.loading = null; hooks.refresh(); }
      return;
    }
    const seq = ++S.seq;
    S.loading = jobId;
    S.error = null;
    S.failed = null;
    hooks.refresh();
    try {
      const F = await loadField(jobId);
      if (seq !== S.seq) return;
      S.F = F;
      S.scKey = null;
      upload();
    } catch (e) {
      if (seq !== S.seq) return;
      S.F = null;
      S.failed = jobId;
      S.error = `The field of job ${jobId} could not be loaded: ${e.message}`;
    } finally {
      if (seq === S.seq) S.loading = null;
    }
    hooks.probes();
    hooks.refresh();
  }

  function clear(msg) {
    S.seq++;
    S.loading = null;
    S.F = null;
    S.failed = null;
    S.error = msg || null;
    hooks.probes();
    hooks.refresh();
  }

  function watchRunning() {
    const st = store.get();
    if (S.res && S.res.job === st.selectedId) return;
    const live = st.selectedId ? st.live[st.selectedId] : null;
    if (live && live.stageState && live.stageState.field === "ok") {
      if (S.failed !== st.selectedId) load(st.selectedId);     // one try per job while it runs, not one per event
    } else if (!S.res && ((S.F && S.F.job !== st.selectedId) || (S.loading && S.loading !== st.selectedId) || (S.failed && S.failed !== st.selectedId))) clear(null);
  }

  // ---- compare field (difference mode)
  async function loadCompare() {
    const id = store.get().compareId;
    if (!id || V.mode !== "field") return;
    if (S.cmpJob === id && (S.cmp || S.cmpErr || S.cmpLoading)) return;
    S.cmpJob = id; S.cmp = null; S.cmpErr = null; S.cmpLoading = id;
    hooks.refresh();
    try {
      const G = await loadField(id);
      if (S.cmpJob !== id) return;
      S.cmp = G;
    } catch (e) {
      if (S.cmpJob !== id) return;
      S.cmpErr = `the compare job ${id} has no readable field (${e.message})`;
    } finally {
      if (S.cmpJob === id) S.cmpLoading = null;
    }
    S.scKey = null;
    syncCompare();
    hooks.refresh();
  }

  function diffReason() {
    const id = store.get().compareId;
    if (!id) return "Choose a compare job in the job history (Compare with) to colour the difference.";
    if (!S.F) return "No field is shown.";
    if (S.cmpLoading) return `Loading the field of job ${id}…`;
    if (S.cmpErr) return "Difference off: " + S.cmpErr + ".";
    if (!S.cmp) return "The compare job's field is not loaded.";
    const sm = sameMesh(S.F, S.cmp);
    return sm.same ? "" : `Difference off: ${sm.reason}; element values can only be subtracted on the identical mesh.`;
  }
  const diffOn = () => !!(V.opts.diff && !diffReason());

  function syncCompare() {
    if (!rend || !S.F) return;
    if (diffOn()) rend.setCompare(S.cmp.B, V.opts.smooth ? nodalOf(S.cmp) : null, S.cmp.n);
    else rend.setCompare(null, null, 0);
  }

  function scales() {
    const o = V.opts, d = diffOn();
    const key = [S.F && S.F.job, d && S.cmp.job, o.qty, o.range, o.manLo, o.manHi, o.layers.lines, o.layers.nLines].join("|");
    if (key !== S.scKey) { S.sc = fieldScales(S.F, o, d ? S.cmp.B : null); S.scKey = key; }
    return S.sc;
  }

  function message(glErr) {
    if (glErr) return glErr;
    if (S.error) return S.error;
    const st = store.get();
    if (!S.F) {
      if (S.loading) return `Loading the field of job ${S.loading}…`;
      if (S.res) return `Job ${S.res.job} has no field bundle (see its errors on the Report tab). The geometry is shown.`;
      if (st.selectedId) return `Job ${st.selectedId} is running; its field appears here when the field stage is done.`;
      return "No field yet: run a job (Calculation tab, Ctrl+Enter); its field appears here after the field stage. The geometry is shown meanwhile.";
    }
    if (mismatch()) return `The field is of ${S.res.template} (job ${S.F.job}); the form holds ${V.pv.template}, so outlines and regions are hidden. Load the job's parameters (Report tab) to see them.`;
    if (S.res && st.template === S.res.template) {
      const stale = staleParams(st.schema, st.values, st.errors, S.res);
      if (stale && stale.length) return `The form was edited since job ${S.F.job} (${stale.slice(0, 4).join(", ")}${stale.length > 4 ? "…" : ""}): the outlines are the form's model, the field the job's.`;
    }
    return "";
  }

  function infoLines(frames) {
    const F = S.F;
    if (!F) return ["No field loaded."];
    const p = S.perf;
    return [`job ${F.job} · ${F.meta.source || "source not stated"}`,
      `${count(F.m)} elements, ${count(F.n)} nodes, ${bytes(F.bytes)} of arrays; A ${F.A ? "present" : "absent"}`,
      `fetch + decode ${ms(p.fetchDecode_ms)} · index ${ms(p.index_ms)} · centroids ${ms(p.centroids_ms)}`,
      `regions by ${p.facesMethod || "–"} ${ms(p.faces_ms)} · GPU upload ${ms(p.upload_ms)} · first frame ${ms(p.firstFrame_ms)}`,
      `frame (CPU, last ${frames.length}) ${ms(avg(frames))} · hover lookup (last ${S.hover.length}) ${ms(avg(S.hover))}`,
      "Timings by performance.now in this browser; the first frame waits for the GPU (gl.finish)."];
  }

  return {
    get F() { return S.F; },
    get cmp() { return S.cmp; },
    setJob(res) {
      S.res = res;
      if (res && res.field_bundle) load(res.job);
      else if (res) clear(null);
      else watchRunning();
    },
    watchRunning,
    compareChanged() { S.cmpJob = null; S.cmp = null; S.cmpErr = null; S.scKey = null; syncCompare(); loadCompare(); hooks.refresh(); },
    modeChanged() { loadCompare(); },
    geometryChanged() {
      if (!S.F || !rend) return;
      rend.setFaceMap(faceMap(S.F).map);
    },
    optsChanged() {
      if (!S.F || !rend) return;
      if (V.opts.smooth) rend.setNodalB(nodalOf(S.F), S.F.n);
      S.scKey = null;
      syncCompare();
    },
    /** After the first draw of a newly uploaded field (started at t0): wait for the GPU once and record draw + GPU time. */
    firstFrame(r, t0) {
      if (S.pendingFirst === null) return;
      r.finish();
      S.perf.firstFrame_ms = performance.now() - t0;
      S.pendingFirst = null;
      setTimeout(hooks.refresh, 0);
    },
    /** The GPU came back after a lost context: every texture is gone, upload the shown field again. */
    restored: () => upload(),
    faceMapOf: () => (S.F ? faceMap(S.F) : null),
    recordHover(t) { S.hover.push(t); if (S.hover.length > 200) S.hover.shift(); },
    perf: () => S.perf,
    mismatch, diffReason, diffOn, scales, message, infoLines,
    destroy() { S.seq++; },
  };
}
