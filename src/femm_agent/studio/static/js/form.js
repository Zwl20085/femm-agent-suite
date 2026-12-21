// The model form: template, parameter values, validation and the geometry preview (controller; writes
// the store, draws nothing). Validation and preview run 450 ms after the last edit.

import { api } from "./api.js";
import { sstore } from "./dom.js";
import { withKey } from "./store.js";
import { changedParams, defaults, errorField, parseParam } from "./params.js";
import { offerKey } from "./offers.js";

const DEBOUNCE_MS = 450;

export function createForm(store) {
  let timer = null;
  let seq = 0;                // the last validation started; an edit makes the running one stale
  let pick = 0;               // the last template asked for
  let lastChanged = null;

  async function loadCatalogue() {
    const r = await api("/api/templates");
    if (!r.ok) { store.set({ formError: r.error }); return; }
    store.set({ catalogue: r.result });
    const names = r.result.families.flatMap((f) => f.templates.map((t) => t.name));
    const last = sstore("femmStudioTemplate");
    await selectTemplate(names.includes(last) ? last : names.includes("ipm") ? "ipm" : names[0]);
  }

  /** Resolves to true when `name` is in the form; false when it failed or a later choice overtook it. */
  async function selectTemplate(name) {
    if (!name) return false;
    const my = ++pick;
    sstore("femmStudioTemplate", name);
    const r = await api("/api/templates/" + encodeURIComponent(name));
    if (my !== pick) return false;
    if (!r.ok) { store.set({ formError: r.error }); return false; }
    store.set({ template: name, schema: r.result, values: defaults(r.result), errors: {}, formError: null,
      preview: null, previewError: null, previewState: "", runError: null });
    schedule(0);
    return true;
  }

  /** A typed value for one parameter (raw: input text, or a bool for a checkbox). */
  function setParam(name, raw) {
    const st = store.get();
    const p = st.schema && st.schema.parameters.find((q) => q.name === name);
    if (!p) return;
    lastChanged = name;
    const r = parseParam(p, raw);
    if (r.error) store.set({ errors: withKey(st.errors, name, r.error) });
    else store.set({ values: withKey(st.values, name, r.value), errors: withKey(st.errors, name, undefined) });
    schedule(DEBOUNCE_MS);
  }

  function resetParam(name) {
    const st = store.get();
    const p = st.schema && st.schema.parameters.find((q) => q.name === name);
    if (!p) return;
    store.set({ values: withKey(st.values, name, p.default), errors: withKey(st.errors, name, undefined) });
    schedule(0);
  }

  function resetAll() {
    const st = store.get();
    if (!st.schema) return;
    store.set({ values: defaults(st.schema), errors: {}, formError: null });
    schedule(0);
  }

  function schedule(ms) {
    clearTimeout(timer);
    seq++;                    // what is in flight answers for the values (or the template) before this change
    timer = setTimeout(validateAndPreview, ms);
  }

  function clientErrors(errors) {
    return Object.fromEntries(Object.entries(errors).filter(([, e]) => !e.server));
  }

  async function validateAndPreview() {
    let st = store.get();
    if (!st.schema) return;
    if (Object.keys(clientErrors(st.errors)).length) {
      store.set({ previewState: "fix the highlighted fields to update the preview" });
      return;
    }
    const my = ++seq;
    const tpl = st.template;
    const params = changedParams(st.schema, st.values);
    const v = await api("/api/validate", { template: tpl, params });
    if (my !== seq) return;
    st = store.get();
    const errors = clientErrors(st.errors);
    if (!v.ok) {
      const f = errorField(st.schema, v.error, lastChanged);
      store.set({ errors: f ? { ...errors, [f]: { ...v.error, server: true } } : errors, formError: f ? null : v.error,
        preview: null, previewState: "parameters not valid: preview not updated" });
      return;
    }
    store.set({ errors, formError: null });
    if (st.status && !st.status.available) {
      store.set({ previewState: "valid parameters", previewError: { doctor: st.status.doctor || null } });
      return;
    }
    store.set({ previewState: "building preview…" });
    const t0 = performance.now();
    const r = await api("/api/preview", { template: tpl, params });
    if (my !== seq) return;
    if (!r.ok) {
      store.set({ preview: null, previewState: "preview failed",
        previewError: r.doctor ? { doctor: r.doctor } : r.error });
      return;
    }
    const ms = Math.round(performance.now() - t0);
    store.set({ preview: r.result, previewError: null,
      previewState: r.result.cached ? `preview (cached, ${ms} ms)` : `preview built in ${ms} ms` });
  }

  /** Put a finished job's template, parameters and calculations back into the form. */
  async function loadParams(res) {
    let st = store.get();
    if (!st.catalogue) return "no catalogue";
    const names = st.catalogue.families.flatMap((f) => f.templates.map((t) => t.name));
    if (!names.includes(res.template)) return `template ${res.template} is not offered by this backend`;
    if (st.template !== res.template && !(await selectTemplate(res.template))) return "not loaded: the template changed or could not be read";
    st = store.get();
    const values = { ...defaults(st.schema) };
    for (const p of st.schema.parameters) if (res.params && p.name in res.params) values[p.name] = res.params[p.name];
    const offerSel = { ...st.offerSel };
    const offerOpts = { ...st.offerOpts };
    for (const key of Object.keys(offerSel)) if (key.startsWith(res.template + ":")) offerSel[key] = false;
    for (const [k, x] of Object.entries(res.experiments || {})) {
      offerSel[offerKey(res.template, k)] = true;
      offerOpts[offerKey(res.template, k)] = { ...(x.options || {}) };
    }
    store.set({ values, errors: {}, formError: null, offerSel, offerOpts });
    schedule(0);
    return "loaded: the preview updates";
  }

  return { loadCatalogue, selectTemplate, setParam, resetParam, resetAll, schedule, loadParams,
    changed: () => changedParams(store.get().schema, store.get().values) };
}
