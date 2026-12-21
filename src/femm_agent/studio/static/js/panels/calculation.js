// Left panel of the Calculation tab: mesh / solver parameters, the pre-solve mesh estimate, the
// calculations the backend offers with their options, the Run button (Ctrl+Enter) and the queue.

import { el, fill, refill, clear, onChange, showMsg } from "../dom.js";
import { count } from "../format.js";
import { withKey } from "../store.js";
import { offerKey, checkNumber, hintText, selectedExperiments } from "../offers.js";
import { isTerminal } from "../live.js";
import { mountSetup } from "./setup.js";

function meshBlock(est) {
  if (!est) return el("p", { class: "muted small", text: "The backend gives no pre-solve mesh estimate for this model." });
  return el("p", { class: "small" + (est.warning ? " warn-text" : "") },
    `Estimated mesh: about ${count(est.elements)} elements` + (est.threshold ? ` (warning above ${count(est.threshold)})` : "") +
    (est.warning ? `. ${est.warning}` : "."));
}

function offerNode(o, ctx) {
  const { store } = ctx;
  const st = store.get();
  const key = offerKey(st.template, o.id);
  const on = key in st.offerSel ? !!st.offerSel[key] : !!o.default;
  if (!(key in st.offerSel)) store.set({ offerSel: withKey(st.offerSel, key, on) });
  const wrap = el("div", { class: "offer" + (on ? " on" : "") });
  const cb = el("input", { type: "checkbox", id: "o-" + o.id });
  cb.checked = on;
  cb.addEventListener("change", () => { store.set({ offerSel: withKey(store.get().offerSel, key, cb.checked) }); wrap.classList.toggle("on", cb.checked); });
  wrap.append(el("label", { for: "o-" + o.id }, cb, el("span", {}, el("span", { class: "title", text: o.title }), el("br"),
    el("span", { class: "odesc", text: o.description }))));
  const opts = el("div", { class: "opts" });
  const checks = [];
  const cur = () => store.get().offerOpts[key] || {};
  for (const op of o.options) {
    const id = `o-${o.id}-${op.name}`;
    const v0 = op.name in cur() ? cur()[op.name] : op.default;
    const unit = op.unit === "-" || op.unit === "1" ? "" : op.unit;
    if (op.type === "bool") {
      const input = el("input", { type: "checkbox", id });
      input.checked = !!v0;
      input.addEventListener("change", () => store.set({ offerOpts: withKey(store.get().offerOpts, key, { ...cur(), [op.name]: input.checked }) }));
      opts.append(el("div", { class: "opt boolopt" }, el("label", { for: id, text: op.label }), input));
      continue;
    }
    let input;
    if (op.type === "choice") {
      input = el("select", { id });
      op.choices.forEach((c, i) => input.append(el("option", { value: String(c), text: op.labels ? op.labels[i] : String(c) })));
      input.value = String(v0);
      input.addEventListener("change", () => {
        const c = op.choices.find((x) => String(x) === input.value);
        store.set({ offerOpts: withKey(store.get().offerOpts, key, { ...cur(), [op.name]: c }) });
      });
    } else {
      input = el("input", { type: "number", id, step: op.type === "int" ? "1" : "any", min: op.min, max: op.max, class: "num" });
      input.value = v0;
      let hintNode = null;
      // write=false: show the state of the field without storing a value the user did not type
      const check = (write) => {
        const r = checkNumber(o, cur(), op, input.value);
        if (r.lo !== undefined && r.lo !== null) input.min = r.lo;
        input.setAttribute("aria-invalid", r.bad ? "true" : "false");
        input.title = r.bad ? `${op.label}: ${r.lo} to ${op.max} ${unit}` : "";
        const st2 = store.get();
        const patch = { offerInvalid: withKey(st2.offerInvalid, `${key}.${op.name}`, r.bad ? true : undefined) };
        if (write) {
          const next = { ...cur() };
          if (!r.bad) next[op.name] = r.value; else delete next[op.name];
          patch.offerOpts = withKey(st2.offerOpts, key, next);
        }
        store.set(patch);
        if (hintNode) hintNode.textContent = hintText(o, cur(), op, r.lo);
      };
      input.addEventListener("input", () => { check(true); checks.forEach((c) => c.fn !== check && c.fn(false)); });
      checks.push({ fn: check, hint: (n) => { hintNode = n; } });
    }
    const hintId = op.hint ? id + "-hint" : null;
    if (hintId) input.setAttribute("aria-describedby", hintId);
    opts.append(el("div", { class: "opt" }, el("label", { for: id, text: op.label }), input, el("span", { class: "unit", text: unit })));
    if (op.hint) {
      const n = el("div", { class: "ohint small muted", id: hintId, text: `${op.label}: ${op.hint}` });
      opts.append(n);
      if (op.type !== "choice") checks[checks.length - 1].hint(n);
    }
  }
  checks.forEach((c) => c.fn(false));
  if (o.options.length) wrap.append(opts);
  return wrap;
}

function queueList(ctx, st) {
  const { jobs } = ctx;
  if (!st.jobs.length) return el("p", { class: "muted small", text: "No jobs yet. One job runs at a time; the rest wait here." });
  const ul = el("ul", { class: "queue" });
  for (const j of st.jobs) {
    const open = el("button", { type: "button", class: "link", "data-focus": "o" + j.id, title: "Show this job on the result tabs",
      text: `${j.template}: ${j.experiments.join(", ") || "solve + checks"}` });
    open.addEventListener("click", () => jobs.select(j.id));
    const li = el("li", { class: j.id === st.selectedId ? "current" : "" }, el("div", {}, open, el("div", { class: "jid", text: j.id })),
      el("span", { class: "small muted", text: j.state + (j.stage ? ` (${j.stage})` : "") }));
    if (!isTerminal(j.state)) {
      const b = el("button", { type: "button", class: "btn small danger", "data-focus": "c" + j.id, text: "Cancel", "aria-label": "Cancel job " + j.id });
      b.addEventListener("click", () => jobs.cancel(j.id));
      li.append(b);
    } else li.append(el("span"));
    ul.append(li);
  }
  return ul;
}

export function calculationPanel(root, ctx) {
  const { store, jobs } = ctx;
  return mountSetup(root, ctx, { tab: "calculation", title: "Calculation",
    intro: "Every run builds, solves, checks the model's health and maps the field; tick the calculations to add.",
    paramsTitle: "Mesh and solver parameters",
    before(r) {
      const mesh = el("div");
      const list = el("div", { class: "offers" });
      const run = el("button", { type: "button", class: "btn primary", id: "run", text: "Run", title: "Run (Ctrl+Enter)",
        "aria-keyshortcuts": "Control+Enter Meta+Enter" });
      const note = el("span", { class: "muted small", "aria-live": "polite" });
      const err = el("div", { class: "msg error", role: "alert", hidden: true });
      const queue = el("div");
      r.append(el("section", { class: "block" }, el("div", { class: "h sub", text: "Mesh estimate" }), mesh),
        el("section", { class: "block" }, el("div", { class: "h sub", text: "Calculations" }), list,
          el("div", { class: "run-row" }, run, note), err),
        el("section", { class: "block" }, el("div", { class: "h sub" }, "Queue ", el("span", { class: "muted small", text: "(one job at a time)" })), queue));
      run.addEventListener("click", () => jobs.run());
      let offersKey = null;
      const drawQueue = onChange((st) => refill(queue, queueList(ctx, st)));
      const sync = (st) => {
        const k = st.preview ? st.preview.hash + ":" + st.template : null;
        if (k !== offersKey) {
          offersKey = k;
          clear(list);
          if (!st.preview) list.append(el("p", { class: "muted small", text: "Calculations appear once the geometry preview is built." }));
          else if (!st.preview.offers.length) list.append(el("p", { class: "muted small", text: "No optional calculations for this model: the run gives the health check and the field map." }));
          else for (const o of st.preview.offers) list.append(offerNode(o, ctx));
          fill(mesh, meshBlock(st.preview && st.preview.meta && st.preview.meta.mesh_estimate));
        }
        const why = jobs.runBlocker(st);
        run.disabled = !!why;
        const n = st.preview ? selectedExperiments(st.template, st.preview.offers, st.offerSel, st.offerOpts).length : 0;
        note.textContent = why || `${n} calculation${n === 1 ? "" : "s"} + health check + field map · Ctrl+Enter`;
        showMsg(err, st.runError);
        drawQueue([st.selectedId, st.jobs.map((j) => [j.id, j.template, j.experiments, j.state, j.stage])], st);
      };
      const off = store.subscribe(["preview", "template", "offerSel", "offerOpts", "offerInvalid", "errors", "status", "runError", "jobs", "selectedId"], sync);
      sync(store.get());
      return off;
    } });
}
