// Jobs: submit, follow the event streams, the queue, the selected job's result and the comparison
// (controller; writes the store). The dock follows `followId` (the job run or watched live); the result
// tabs and the inspector show `selectedId`. Each job's events are read once per page, into its live
// record (live.js) and its message log (messages.js).

import { api, openEvents } from "./api.js";
import { withKey } from "./store.js";
import { newLive, reduceLive, isTerminal } from "./live.js";
import { addMessages, messageFromEvent, messagesFromResult } from "./messages.js";
import { offerKey, selectedExperiments } from "./offers.js";
import { stepsFromOptions } from "./progress.js";

const QUEUE_POLL_MS = 2000;

/** Ctrl+Enter / Cmd+Enter. */
export function isRunKey(e) {
  return e.key === "Enter" && !!(e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey;
}

export function createJobs(store, form) {
  const streams = new Map();          // job id -> close()
  let queueTimer = null;
  let submitting = false;             // one submit at a time: a double click does not queue the job twice

  function setJobs(jobs) {
    store.set({ jobs: jobs || [] });
    clearTimeout(queueTimer);
    if ((jobs || []).some((j) => !isTerminal(j.state))) queueTimer = setTimeout(refreshQueue, QUEUE_POLL_MS);
  }

  async function refreshQueue() {
    const r = await api("/api/jobs");
    if (r.ok) setJobs(r.result.jobs);
    return r.ok ? r.result.jobs : [];
  }

  async function run() {
    const st = store.get();
    if (submitting || runBlocker(st)) return;
    const experiments = selectedExperiments(st.template, st.preview.offers, st.offerSel, st.offerOpts);
    store.set({ runError: null });
    submitting = true;
    let r;
    try { r = await api("/api/jobs", { template: st.template, params: form.changed(), experiments }); } finally { submitting = false; }
    if (!r.ok) {
      const f = r.error && r.error.field;
      const patch = { runError: r.error };
      if (f && f.indexOf(".") < 0 && st.schema.parameters.some((p) => p.name === f)) {
        patch.errors = withKey(store.get().errors, f, { ...r.error, server: true });
      }
      if (r.doctor) patch.status = { ...st.status, available: false, doctor: r.doctor };
      store.set(patch);
      return;
    }
    setJobs(r.result.queue);
    const totals = {};
    for (const e of experiments) {
      const offer = st.preview.offers.find((o) => o.id === e.id);
      const defaults = Object.fromEntries(((offer && offer.options) || []).map((o) => [o.name, o.default]));
      const n = stepsFromOptions({ ...defaults, ...e.options });
      if (n) totals[e.id] = n;
    }
    follow(r.result.job.id, { replay: false, totals });
    select(r.result.job.id);
  }

  /** Why Run is not possible now ("" when it is). */
  function runBlocker(st) {
    if (st.status && !st.status.available) return `${(st.backend && st.backend.label) || "the solver"} is not available`;
    if (Object.keys(st.errors).length) return "fix the parameter fields first";
    if (!st.preview) return "waiting for a valid preview";
    // only the calculations offered now: a bad option left on another template's calculation is not in this run
    const bad = (key) => st.offerSel[key] && Object.keys(st.offerInvalid).some((k) => k.startsWith(key + "."));
    if (st.preview.offers.some((o) => bad(offerKey(st.template, o.id)))) return "a calculation option is out of range";
    return "";
  }

  /** Read a job's events into its live record and message log. replay: the job had ended before we
   *  looked (its stream is history: the dock and the mascot do not celebrate it). */
  function follow(jobId, opts) {
    const o = opts || {};
    if (streams.has(jobId)) return;
    const live = { ...newLive(jobId, o.totals), replay: !!o.replay };
    store.set({ live: { ...store.get().live, [jobId]: live }, ...(o.replay ? {} : { followId: jobId }) });
    const onEvent = (ev) => {
      const st = store.get();
      const cur = st.live[jobId] || live;
      const next = reduceLive(cur, ev, Date.now());
      const msg = messageFromEvent(ev);
      store.set({ live: next === cur ? st.live : { ...st.live, [jobId]: next },
        messages: msg ? addMessages(st.messages, jobId, [msg], Date.now()) : st.messages });
    };
    const close = openEvents(jobId, onEvent, () => {
      streams.delete(jobId);
      loadResult(jobId);
      refreshQueue();
    }, (why, closed) => {
      if (closed) { streams.delete(jobId); loadResult(jobId); refreshQueue(); }
      const st = store.get();
      store.set({ messages: addMessages(st.messages, jobId, [{ id: `b${Date.now()}`, t: null, level: "warn", text: why }], Date.now()) });
    });
    streams.set(jobId, close);
  }

  /** Show a job on the result tabs (and read its events if this page has not yet). */
  function select(jobId) {
    const st = store.get();
    if (st.selectedId === jobId) return;
    store.set({ selectedId: jobId, result: null, output: null, compare: null,
      compareId: st.compareId === jobId ? null : st.compareId });
    const info = st.jobs.find((j) => j.id === jobId);
    if (!st.live[jobId] && !streams.has(jobId)) follow(jobId, { replay: !!(info && isTerminal(info.state)) });
    else if (!streams.has(jobId)) loadResult(jobId);         // its stream has ended (the queue list may lag behind)
  }

  async function loadResult(jobId) {
    const r = await api("/api/jobs/" + jobId);
    if (!r.ok) return;
    const res = r.result.result;
    closeLive(r.result.job);
    const st = store.get();
    if (res) store.set({ messages: addMessages(st.messages, jobId, messagesFromResult(res), Date.now()) });
    if (store.get().selectedId !== jobId || !res) return;
    store.set({ result: res });
    if (res.output_data) {
      const o = await api(`/api/jobs/${jobId}/output`);
      if (o.ok && store.get().selectedId === jobId) store.set({ output: o.result });
    }
    if (store.get().compareId) compareWith(store.get().compareId);
  }

  /** A job that has ended but whose "done" event never came (a broken stream): end its live record too. */
  function closeLive(job) {
    const st = store.get();
    const lv = st.live[job.id];
    if (!lv || isTerminal(lv.state) || !isTerminal(job.state)) return;
    const done = { type: "done", seq: lv.lastSeq + 1, t: lv.t, state: job.state, error: job.error };
    store.set({ live: { ...st.live, [job.id]: reduceLive(lv, done, Date.now()) } });
  }

  async function cancel(jobId) {
    const r = await api(`/api/jobs/${jobId}/cancel`, {});
    if (!r.ok) {
      const st = store.get();
      store.set({ messages: addMessages(st.messages, jobId, [{ id: `c${Date.now()}`, t: null, level: "error",
        text: `cancel refused: ${r.error ? r.error.message : "error"}` }], Date.now()) });
    }
    refreshQueue();
  }

  async function compareWith(otherId) {
    const st = store.get();
    store.set({ compareId: otherId || null, compare: null });
    if (!otherId || !st.selectedId) return;
    // A = the selected job, B = the compare job, as on the Output Data sheet
    const r = await api(`/api/jobs/${otherId}/compare/${st.selectedId}`);
    if (store.get().compareId !== otherId || store.get().selectedId !== st.selectedId) return;
    store.set({ compare: r.ok ? r.result : { error: r.error } });
  }

  /** On load: watch a job that is running, else show the most recent finished one. */
  async function restore() {
    const jobs = await refreshQueue();
    const active = jobs.find((j) => j.state === "running") || jobs.find((j) => j.state === "queued");
    if (active) { follow(active.id, { replay: false }); select(active.id); return; }
    const done = jobs.find((j) => isTerminal(j.state));
    if (done) select(done.id);
  }

  return { run, runBlocker, follow, select, cancel, compareWith, refreshQueue, restore, loadResult };
}
