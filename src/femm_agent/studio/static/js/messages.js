// The Messages log (pure): one timestamped entry per job event worth reading, kept per job.
// Levels: info, success, warn, error. Entries carry the event's job time `t` (s) and the wall time
// they arrived (`at`, ms), and a stable `id` so a replayed event stream adds nothing twice.

export const LEVELS = ["info", "success", "warn", "error"];
export const MAX_PER_JOB = 2000;

function verdictLevel(v) {
  return v === "FAIL" ? "error" : v === "CHECK" ? "warn" : v === "PASS" ? "success" : "info";
}

function name(id) {
  return String(id || "").replace(/_/g, " ");
}

/** The entry an event makes, or null for events that only move the progress bar. */
export function messageFromEvent(ev) {
  if (!ev || typeof ev !== "object") return null;
  const base = { id: `e${ev.seq}`, t: typeof ev.t === "number" ? ev.t : null };
  switch (ev.type) {
    case "queued":
      return { ...base, level: "info", text: ev.position > 1 ? `queued, position ${ev.position}` : "queued, starting next" };
    case "stage":
      return { ...base, level: "info", text: `stage ${ev.index + 1}/${ev.count}: ${ev.label || name(ev.stage)}` };
    case "health": {
      const s = ev.summary || {};
      const counts = [s.passed !== undefined ? `${s.passed} passed` : null, s.failed !== undefined ? `${s.failed} failed` : null,
        s.not_applicable !== undefined ? `${s.not_applicable} not applicable` : null].filter(Boolean).join(", ");
      return { ...base, level: verdictLevel(ev.verdict), text: `health check ${ev.verdict}${counts ? ` (${counts})` : ""}` };
    }
    case "experiment_done":
      return { ...base, level: verdictLevel(ev.verdict), text: `${name(ev.offer)} done, checks ${ev.verdict || "n/a"}` };
    case "experiment_error":
      // id err:<calculation>: the same error in the finished result (messagesFromResult) is not listed twice
      return { ...base, id: `err:${ev.offer}`, level: "error", text: `${name(ev.offer)} failed: ${ev.message || "error"}`, hint: ev.hint || null };
    case "log":
      return { ...base, level: "info", text: String(ev.message || "") };
    case "done": {
      if (ev.state === "done") return { ...base, level: "success", text: `finished, model health ${ev.verdict || "n/a"}` };
      if (ev.state === "cancelled") return { ...base, level: "warn", text: "cancelled" };
      const e = ev.error || {};
      return { ...base, id: "err:job", level: "error", text: `failed: ${e.message || "unknown error"}`, hint: e.hint || null };
    }
    default:
      return null;
  }
}

/** Entries a finished result adds: each calculation's warnings, the doubts and the errors (with hints). */
export function messagesFromResult(res) {
  if (!res) return [];
  const out = [];
  for (const [k, x] of Object.entries(res.experiments || {})) {
    (x.warnings || []).forEach((w, i) => out.push({ id: `w:${k}:${i}`, t: null, level: "warn", text: `${name(k)}: ${w}` }));
  }
  (res.doubts || []).forEach((d, i) => out.push({ id: `d:${i}`, t: null, level: "warn", text: `doubt: ${d}` }));
  for (const [k, e] of Object.entries(res.errors || {})) {
    const msg = typeof e === "string" ? e : (e && e.message) || "error";
    out.push({ id: `err:${k}`, t: null, level: "error", text: `${name(k)}: ${msg}`, hint: (e && e.hint) || null });
  }
  return out;
}

/** {byJob: {jobId: [entry]}} with the entries added (by id, once each), arrival time `at`. */
export function addMessages(state, jobId, entries, at) {
  const list = (state.byJob && state.byJob[jobId]) || [];
  const seen = new Set(list.map((m) => m.id));
  const fresh = entries.filter((m) => m && !seen.has(m.id)).map((m) => ({ ...m, at }));
  if (!fresh.length) return state;
  const next = [...list, ...fresh].slice(-MAX_PER_JOB);
  return { ...state, byJob: { ...state.byJob, [jobId]: next } };
}

/** Filter: "all" every entry, "warn" warnings and errors, any other level that level only. */
export function filterMessages(list, level) {
  if (!level || level === "all") return list;
  if (level === "warn") return list.filter((m) => m.level === "warn" || m.level === "error");
  return list.filter((m) => m.level === level);
}

/** Unread entries of a job: those after the count already seen. */
export function unreadCount(state, jobId) {
  const n = ((state.byJob && state.byJob[jobId]) || []).length;
  const seen = (state.seen && state.seen[jobId]) || 0;
  return Math.max(0, n - seen);
}

export function markSeen(state, jobId) {
  const n = ((state.byJob && state.byJob[jobId]) || []).length;
  if (((state.seen && state.seen[jobId]) || 0) === n) return state;
  return { ...state, seen: { ...(state.seen || {}), [jobId]: n } };
}

export function countsByLevel(list) {
  const c = { info: 0, success: 0, warn: 0, error: 0 };
  for (const m of list) c[m.level] = (c[m.level] || 0) + 1;
  return c;
}
