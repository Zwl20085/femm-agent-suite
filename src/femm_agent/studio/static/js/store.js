// One observable state for the page (pure: no DOM). The state object is frozen and replaced on every
// change, never mutated: `set` makes a new object, so a subscriber may keep the old one for comparison.
// Subscribers name the keys they read; they run only when one of those keys gets a different value
// (Object.is), after the whole patch is applied. Keys and their meaning: docs/dev/studio-architecture.md.

export const INITIAL = Object.freeze({
  token: "",
  status: null,          // GET /api/status result
  backend: null,         // GET /api/backend result (label, synthetic, ...)
  catalogue: null,       // GET /api/templates result
  template: null,        // template name in the form
  schema: null,          // GET /api/templates/<name> result
  values: {},            // parameter name -> value in the form
  errors: {},            // parameter name -> {message, hint}: client-side or located server errors
  formError: null,       // a validation error not tied to a field {message, hint}
  preview: null,         // POST /api/preview result (geometry, meta, offers, model_view)
  previewState: "",      // one line: "building preview...", "preview built in 12 ms", ...
  previewError: null,    // {message, hint} or {doctor} when the preview failed
  offerSel: {},          // "<template>:<calc>" -> selected
  offerOpts: {},         // "<template>:<calc>" -> {option: value} typed by the user
  offerInvalid: {},      // "<template>:<calc>.<option>" -> true while out of range
  runError: null,        // {message, hint} of the last refused submit
  jobs: [],              // GET /api/jobs (queue and recent finished jobs, newest first)
  followId: null,        // the job whose event stream is open
  live: {},              // job id -> live record (live.js)
  selectedId: null,      // the job shown on the result tabs and in the inspector
  result: null,          // that job's result (GET /api/jobs/<id> .result), null while it runs
  output: null,          // that job's Output Data (GET /api/jobs/<id>/output)
  compareId: null,       // the job to compare the selected one with
  compare: null,         // GET /api/jobs/<compareId>/compare/<selectedId> result (A = selected), or {error}
  external: [],          // CSV files loaded from disk [{id, name, file, size, parsed}] (output/import.js): external data
  activeTab: "geometry", // ribbon tab id (tabs.js)
  colourMode: "class",   // viewport colour mode: class | material | winding | field
  selection: null,       // what is selected in the viewport {kind, ...properties}
  probe: null,           // the point under the pointer in the viewport {x, y, units, text, face}
  probes: [],            // pinned probes of the viewport [{id, x, y, units, job, inMesh, B, Bx, By, Br, Bt, A, material}]
  highlight: null,       // a parameter group whose regions the viewport highlights (hover / focus in a panel)
  messages: { byJob: {}, seen: {} },   // messages.js state
  msgFilter: "all",
  drawerOpen: false,     // the Messages drawer
  mascot: null,          // mascot-state.js state
  theme: "light",        // resolved theme (light | dark)
  now: 0,                // wall clock (ms) of the last dock tick, for elapsed and the mascot
});

export function createStore(initial) {
  let state = Object.freeze({ ...INITIAL, ...(initial || {}) });
  const subs = new Set();

  function set(patch) {
    const p = typeof patch === "function" ? patch(state) : patch;
    if (!p) return [];
    const changed = Object.keys(p).filter((k) => !Object.is(state[k], p[k]));
    if (!changed.length) return changed;
    state = Object.freeze({ ...state, ...p });
    for (const s of [...subs]) {
      if (subs.has(s) && (!s.keys || s.keys.some((k) => changed.includes(k)))) s.fn(state, changed);
    }
    return changed;
  }

  /** fn(state, changedKeys) whenever one of `keys` changes (keys null: any change). Returns unsubscribe. */
  function subscribe(keys, fn) {
    const s = { keys: keys ? [...keys] : null, fn };
    subs.add(s);
    return () => subs.delete(s);
  }

  return { get: () => state, set, subscribe };
}

/** A copy of `obj` with key set to value (undefined deletes it). */
export function withKey(obj, key, value) {
  const out = { ...(obj || {}) };
  if (value === undefined) delete out[key];
  else out[key] = value;
  return out;
}
