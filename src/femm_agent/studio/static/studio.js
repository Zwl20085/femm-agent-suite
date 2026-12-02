/* FEMM Studio front end: vanilla JS, no external requests. Talks to the local API with the
   per-launch token (header for fetch, ?token= for EventSource, images and downloads). */
"use strict";

(function () {
  const SVGNS = "http://www.w3.org/2000/svg";
  const $ = (sel, root) => (root || document).querySelector(sel);
  const FAMILY_TITLES = { "pm-machine": "PM machines", "induction-machine": "Induction machines", actuator: "Actuators",
    inductor: "Inductors", transformer: "Transformers", conductor: "Conductors" };
  const GROUP_TITLES = { geometry: "Geometry", stator: "Stator", rotor: "Rotor", magnets: "Magnets", winding: "Winding",
    excitation: "Excitation", materials: "Materials", domain: "Domain", mesh: "Mesh", solver: "Solver" };
  // secondary parameter groups start collapsed (their changes still show as a badge on the group)
  const SECONDARY_GROUPS = new Set(["mesh", "domain", "solver"]);
  const CLASS_TITLES = { steel: "steel", magnet: "magnet", copper: "copper", air: "air", nomesh: "no mesh" };
  const UNIT_ABBR = { millimeters: "mm", centimeters: "cm", meters: "m", inches: "in", mils: "mil", micrometers: "µm" };
  // sequential ramp of the live (id, iq) grid: the same steps as plotting.py's |B| ramp in each theme
  const RAMPS = { light: ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"], dark: ["#1d2630", "#173f70", "#2a6fc4", "#6aa5f0", "#dce9fb"] };

  const S = {
    token: "", status: null, catalogue: null, tpl: null, schema: null, values: {}, errors: {}, shownErrors: new Set(),
    preview: null, previewSeq: 0, validateTimer: null, offerSel: {}, offerOpts: {}, groupOpen: {},
    job: null, es: null, stages: [], stageState: {}, view: null, follow: null, queueTimer: null, queueJobs: [],
    charts: {}, chartOrder: [], chartSel: null, chartPinned: false, autoField: false, drawPending: false,
    shown: null,
  };

  // ------------------------------------------------------------------ utilities
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "text") e.textContent = v;
      else if (k === "class") e.className = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids) if (k !== null && k !== undefined) e.append(k);
    return e;
  }
  function sv(tag, attrs, text) {
    const e = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) e.setAttribute(k, v);
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function fmt(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return "n/a";
    if (typeof v !== "number") return String(v);
    if (v === 0) return "0";
    const a = Math.abs(v);
    if (a >= 1e5 || a < 1e-3) return v.toExponential(3).replace("e+", "e");
    return Number(v.toPrecision(4)).toString();
  }
  function signed(v) { return v === null || v === undefined ? "n/a" : (v > 0 ? "+" : "") + fmt(v); }
  function bytes(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : n > 1024 ? Math.round(n / 1024) + " kB" : n + " B"; }
  function badge(word, title) {
    const w = word === "PASS" || word === "FAIL" || word === "CHECK" ? word : "NA";
    return el("span", { class: "badge " + w, title: title || verdictTitle(w), text: w === "NA" ? "N/A" : w });
  }
  function verdictTitle(w) {
    return { PASS: "every applicable check passed", CHECK: "inconclusive: some checks not applicable or not run",
      FAIL: "a check failed: do not use this number before finding why", NA: "not applicable" }[w];
  }
  function sstore(get, key, val) {
    try { return get ? sessionStorage.getItem(key) : sessionStorage.setItem(key, val); } catch (e) { return null; }
  }
  function lstore(get, key, val) {
    try { return get ? localStorage.getItem(key) : localStorage.setItem(key, val); } catch (e) { return null; }
  }
  function theme() { return window.femmTheme ? window.femmTheme.theme() : (document.documentElement.dataset.theme || "light"); }
  function readToken() {
    const m = location.hash.match(/token=([A-Za-z0-9_\-]+)/);
    if (m) {
      sstore(false, "femmStudioToken", m[1]);
      try { history.replaceState(null, "", location.pathname); } catch (e) { /* ignore */ }
      return m[1];
    }
    return sstore(true, "femmStudioToken") || "";
  }
  async function api(path, body) {
    const opts = { headers: { "X-Studio-Token": S.token } };
    if (body !== undefined) {
      opts.method = "POST";
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let r;
    try { r = await fetch(path, opts); } catch (e) {
      return { ok: false, status: 0, error: { message: "the Studio server is not reachable", hint: "Is femm-studio still running?" } };
    }
    let data;
    try { data = await r.json(); } catch (e) { data = { ok: false, error: { message: "HTTP " + r.status } }; }
    data.status = r.status;
    return data;
  }
  function fileUrl(jobId, rel, download) {
    const p = rel.split("/").map(encodeURIComponent).join("/");
    return `/api/jobs/${jobId}/files/${p}?token=${encodeURIComponent(S.token)}${download ? "&download=1" : ""}`;
  }
  function showMsg(node, err) {
    node.textContent = "";
    if (!err) { node.hidden = true; return; }
    node.append(el("span", { text: err.message || String(err) }));
    if (err.hint) node.append(el("span", { class: "hint", text: err.hint }));
    node.hidden = false;
  }
  function sameValue(a, b) {
    if (typeof a === "number" && typeof b === "number") return a === b;
    return JSON.stringify(a) === JSON.stringify(b);
  }

  // ------------------------------------------------------------------ status and doctor
  function renderDoctor(doc) {
    const box = $("#doctor");
    box.textContent = "";
    if (!doc) { box.hidden = true; return; }
    box.append(el("h2", { text: "FEMM 5 was not found: the forms work, preview and run need the engine" }));
    const t = el("table");
    for (const c of doc.checks || []) {
      if (c.status === "PASS") continue;
      t.append(el("tr", {}, el("td", {}, badge(c.status === "FAIL" ? "FAIL" : "CHECK")), el("td", { class: "mono", text: c.name }),
        el("td", { text: c.detail }), el("td", { class: "muted", text: c.fix ? "fix: " + c.fix : "" })));
    }
    box.append(t);
    box.hidden = false;
  }
  async function loadStatus() {
    const r = await api("/api/status");
    const pill = $("#engine");
    if (!r.ok) {
      pill.textContent = r.status === 401 ? "no token: open the address femm-studio printed" : "server error";
      pill.className = "pill bad";
      return false;
    }
    S.status = r.result;
    $("#version").textContent = "v" + r.result.version;
    pill.textContent = r.result.femm ? "FEMM 5 found" : "FEMM 5 not found";
    pill.className = "pill " + (r.result.femm ? "ok" : "bad");
    renderDoctor(r.result.femm ? null : r.result.doctor);
    renderQueue(r.result.queue);
    return true;
  }

  // ------------------------------------------------------------------ panes: resize, collapse, remembered per browser
  const PANES = { left: null, right: null, noLeft: false, noRight: false };
  const PANE_MIN = 220, CENTRE_MIN = 360;

  function narrow() { return window.matchMedia("(max-width: 900px)").matches; }
  function paneMax() { return Math.max(PANE_MIN, Math.min(640, Math.round(window.innerWidth * 0.45))); }
  function paneWidth(side) {
    const p = side === "left" ? $("#pane-left") : $("#pane-right");
    return Math.round(p.getBoundingClientRect().width) || (side === "left" ? 320 : 350);
  }
  function loadPanes() {
    try { Object.assign(PANES, JSON.parse(localStorage.getItem("femmStudioPanes") || "{}")); } catch (e) { /* defaults */ }
    applyPanes();
  }
  function savePanes() { lstore(false, "femmStudioPanes", JSON.stringify(PANES)); }
  function applyPanes() {
    const L = $("#layout");
    // keep the centre at least CENTRE_MIN wide: shrink remembered widths proportionally on a smaller window
    let lw = PANES.left, rw = PANES.right;
    const room = window.innerWidth - 52 - CENTRE_MIN;
    const want = (PANES.noLeft ? 0 : lw || 320) + (PANES.noRight ? 0 : rw || 350);
    if ((lw || rw) && want > room && room > 0) {
      const f = room / want;
      if (lw) lw = Math.max(PANE_MIN, Math.round(lw * f));
      if (rw) rw = Math.max(PANE_MIN, Math.round(rw * f));
    }
    if (lw) L.style.setProperty("--left-w", lw + "px"); else L.style.removeProperty("--left-w");
    if (rw) L.style.setProperty("--right-w", rw + "px"); else L.style.removeProperty("--right-w");
    L.classList.toggle("no-left", !!PANES.noLeft);
    L.classList.toggle("no-right", !!PANES.noRight);
    $("#toggle-left").setAttribute("aria-pressed", PANES.noLeft ? "true" : "false");
    $("#toggle-right").setAttribute("aria-pressed", PANES.noRight ? "true" : "false");
    $("#toggle-left").title = PANES.noLeft ? "Show the parameters pane" : "Hide the parameters pane";
    $("#toggle-right").title = PANES.noRight ? "Show the run and results pane" : "Hide the run and results pane";
    for (const side of ["left", "right"]) {
      const sp = $("#split-" + side);
      const hidden = side === "left" ? PANES.noLeft : PANES.noRight;
      sp.setAttribute("aria-valuemin", String(PANE_MIN));
      sp.setAttribute("aria-valuemax", String(paneMax()));
      sp.setAttribute("aria-valuenow", String(hidden ? 0 : paneWidth(side)));
      sp.setAttribute("aria-valuetext", hidden ? "hidden" : paneWidth(side) + " pixels");
    }
    requestAnimationFrame(() => { updateGeoOverlays(); if (S.view === "live") drawChart(); });
  }
  function togglePane(side) {
    if (side === "left") PANES.noLeft = !PANES.noLeft; else PANES.noRight = !PANES.noRight;
    savePanes();
    applyPanes();
  }
  function setPaneWidth(side, w) {
    w = Math.max(PANE_MIN, Math.min(paneMax(), Math.round(w)));
    PANES[side] = w;
    if (side === "left") PANES.noLeft = false; else PANES.noRight = false;
    applyPanes();
  }
  function wirePanes() {
    for (const side of ["left", "right"]) {
      const sp = $("#split-" + side);
      let drag = null;
      sp.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        drag = { x: e.clientX, w: (side === "left" ? PANES.noLeft : PANES.noRight) ? 0 : paneWidth(side) };
        sp.setPointerCapture(e.pointerId);
        sp.classList.add("dragging");
        document.body.classList.add("resizing");
        e.preventDefault();
      });
      sp.addEventListener("pointermove", (e) => {
        if (!drag) return;
        const dx = e.clientX - drag.x;
        setPaneWidth(side, drag.w + (side === "left" ? dx : -dx));
      });
      const end = () => {
        if (!drag) return;
        drag = null;
        sp.classList.remove("dragging");
        document.body.classList.remove("resizing");
        savePanes();
      };
      sp.addEventListener("pointerup", end);
      sp.addEventListener("pointercancel", end);
      sp.addEventListener("dblclick", () => togglePane(side));
      sp.addEventListener("keydown", (e) => {
        const grow = side === "left" ? "ArrowRight" : "ArrowLeft";
        const shrink = side === "left" ? "ArrowLeft" : "ArrowRight";
        const step = e.shiftKey ? 64 : 16;
        if (e.key === grow) setPaneWidth(side, paneWidth(side) + step);
        else if (e.key === shrink) setPaneWidth(side, paneWidth(side) - step);
        else if (e.key === "Home") setPaneWidth(side, PANE_MIN);
        else if (e.key === "End") setPaneWidth(side, paneMax());
        else if (e.key === "Enter" || e.key === " ") togglePane(side);
        else return;
        e.preventDefault();
        savePanes();
      });
    }
    $("#toggle-left").addEventListener("click", () => togglePane("left"));
    $("#toggle-right").addEventListener("click", () => togglePane("right"));
    let t = null;
    window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(applyPanes, 80); });
    loadPanes();
  }

  // ------------------------------------------------------------------ templates and the form
  async function loadTemplates() {
    const r = await api("/api/templates");
    if (!r.ok) return;
    S.catalogue = r.result;
    const sel = $("#template");
    sel.textContent = "";
    for (const fam of r.result.families) {
      const g = el("optgroup", { label: FAMILY_TITLES[fam.family] || fam.family });
      for (const t of fam.templates) g.append(el("option", { value: t.name, text: `${t.title} (${t.name})` }));
      sel.append(g);
    }
    sel.disabled = false;
    const last = sstore(true, "femmStudioTemplate");
    const names = r.result.families.flatMap((f) => f.templates.map((t) => t.name));
    sel.value = names.includes(last) ? last : names.includes("ipm") ? "ipm" : names[0];
    sel.addEventListener("change", () => selectTemplate(sel.value));
    await selectTemplate(sel.value);
  }

  async function selectTemplate(name) {
    sstore(false, "femmStudioTemplate", name);
    const r = await api("/api/templates/" + encodeURIComponent(name));
    if (!r.ok) { showMsg($("#form-error"), r.error); return; }
    S.tpl = name;
    S.schema = r.result;
    S.values = {};
    S.errors = {};
    S.shownErrors = new Set();
    for (const p of S.schema.parameters) S.values[p.name] = p.default;
    $("#template-desc").textContent = S.schema.description;
    $("#template-units").textContent = "lengths in " + S.schema.units;
    buildForm();
    S.preview = null;
    meshWarning(null);
    renderOffers([]);
    schedule(0);
  }

  function prettyGroup(g) { return GROUP_TITLES[g] || g; }

  function buildForm() {
    const form = $("#params");
    form.textContent = "";
    for (const g of S.schema.groups) {
      const params = S.schema.parameters.filter((q) => q.group === g);
      const key = S.tpl + ":" + g;
      const open = key in S.groupOpen ? S.groupOpen[key] : !SECONDARY_GROUPS.has(g);
      const d = el("details", { class: "pgroup", "data-group": g, open: open ? true : null });
      d.append(el("summary", {}, el("span", { text: prettyGroup(g) }), el("span", { class: "gcount", text: String(params.length) }),
        el("span", { class: "gbadge changed", hidden: true }), el("span", { class: "gbadge invalid", hidden: true })));
      const rows = el("div", { class: "rows" });
      for (const p of params) rows.append(paramRow(p));
      d.append(rows);
      d.addEventListener("toggle", () => { S.groupOpen[key] = d.open; });
      d.addEventListener("pointerenter", () => highlightGroup(g));
      d.addEventListener("pointerleave", () => { if (!d.contains(document.activeElement)) highlightGroup(null); });
      d.addEventListener("focusin", () => highlightGroup(g));
      d.addEventListener("focusout", (e) => { if (!d.contains(e.relatedTarget)) highlightGroup(null); });
      form.append(d);
    }
    updateFormState();
  }

  function rangeText(p) {
    const parts = [];
    if (p.min !== undefined) parts.push((p.exclusive_min ? "> " : ">= ") + p.min);
    if (p.max !== undefined) parts.push("<= " + p.max);
    return parts.join(", ");
  }

  function paramRow(p) {
    const id = "p-" + p.name;
    const row = el("div", { class: "prow", "data-name": p.name });
    const msg = el("div", { class: "msg error", id: id + "-msg", role: "alert", hidden: true });
    const text = p.description + (rangeText(p) ? ` [${rangeText(p)}]` : "") + (p.nullable ? " (empty = auto)" : "");
    const desc = el("div", { class: "pdesc", id: id + "-desc", text });
    let input;
    if (p.type === "bool") {
      input = el("input", { type: "checkbox", id });
      input.checked = !!p.default;
      input.addEventListener("change", () => onParam(p, input));
    } else if (p.type === "choice") {
      input = el("select", { id });
      if (p.nullable) input.append(el("option", { value: "", text: "auto" }));
      for (const c of p.choices) input.append(el("option", { value: c, text: c }));
      input.value = p.default === null ? "" : p.default;
      input.addEventListener("change", () => onParam(p, input));
    } else if (p.type === "str") {
      input = el("input", { type: "text", id, maxlength: "200", spellcheck: "false" });
      input.value = p.default === null ? "" : p.default;
      input.addEventListener("input", () => onParam(p, input));
    } else {
      input = el("input", { type: "number", id, step: p.type === "int" ? "1" : "any", inputmode: "decimal",
        min: p.min !== undefined && !p.exclusive_min ? p.min : null, max: p.max !== undefined ? p.max : null,
        placeholder: p.nullable ? "auto" : null });
      input.value = p.default === null ? "" : p.default;
      input.addEventListener("input", () => onParam(p, input));
    }
    input.setAttribute("aria-describedby", id + "-desc " + id + "-msg");
    input.dataset.param = p.name;
    const reset = el("button", { type: "button", class: "reset", "aria-label": `Reset ${p.name} to default ${p.default}`,
      title: `Reset to default (${p.default === null ? "auto" : p.default})`, text: "↺" });
    reset.addEventListener("click", () => { setInput(p, input, p.default); onParam(p, input); input.focus(); });
    const cell = p.type === "bool" ? el("div", { class: "boolcell" }, input) : input;
    // the key stays the label (parity with the Python API); the description is its tooltip and shows under the
    // focused row (or under every row with "descriptions" ticked)
    // break long keys only after an underscore (the key stays whole and copyable)
    const label = el("label", { for: id, title: text });
    p.name.split("_").forEach((part, i, all) => { label.append(part + (i < all.length - 1 ? "_" : "")); if (i < all.length - 1) label.append(el("wbr")); });
    row.append(label, cell, el("span", { class: "unit", text: p.unit === "-" ? "" : p.unit }),
      reset, desc, msg);
    return row;
  }

  function setInput(p, input, v) {
    if (p.type === "bool") input.checked = !!v;
    else input.value = v === null || v === undefined ? "" : v;
  }

  function parseParam(p, input) {
    if (p.type === "bool") return { value: input.checked };
    const raw = input.value.trim();
    if (raw === "") {
      if (p.nullable) return { value: null };
      return { error: { message: `${p.name} is required`, hint: `Default ${p.default}.` } };
    }
    if (p.type === "choice" || p.type === "str") return { value: raw };
    const v = Number(raw);
    if (!Number.isFinite(v)) return { error: { message: `${p.name} must be a number`, hint: `${p.description} (${p.unit})` } };
    if (p.type === "int" && !Number.isInteger(v)) return { error: { message: `${p.name} must be a whole number`, hint: `Default ${p.default}.` } };
    if (p.min !== undefined && (p.exclusive_min ? v <= p.min : v < p.min))
      return { error: { message: `${p.name} must be ${p.exclusive_min ? ">" : ">="} ${p.min} ${p.unit === "-" ? "" : p.unit}`, hint: p.description } };
    if (p.max !== undefined && v > p.max)
      return { error: { message: `${p.name} must be <= ${p.max} ${p.unit === "-" ? "" : p.unit}`, hint: p.description } };
    return { value: v };
  }

  function fieldError(name, err) {
    const row = document.querySelector(`.prow[data-name="${CSS.escape(name)}"]`);
    if (!row) return false;
    const input = row.querySelector("[data-param]");
    showMsg(row.querySelector(".msg"), err);
    if (input) input.setAttribute("aria-invalid", err ? "true" : "false");
    if (err) {
      S.shownErrors.add(name);
      const g = row.closest("details.pgroup");
      if (g && !g.open) g.open = true;           // never hide a problem inside a collapsed group
    } else S.shownErrors.delete(name);
    updateGroupBadges();
    return true;
  }

  function onParam(p, input) {
    const r = parseParam(p, input);
    const row = input.closest(".prow");
    S.lastChanged = p.name;
    if (r.error) { S.errors[p.name] = r.error; fieldError(p.name, r.error); }
    else {
      delete S.errors[p.name];
      S.values[p.name] = r.value;
      fieldError(p.name, null);
    }
    row.classList.toggle("changed", !!r.error || JSON.stringify(r.value) !== JSON.stringify(p.default));
    updateFormState();
    schedule(450);
  }

  function updateGroupBadges() {
    if (!S.schema) return;
    document.querySelectorAll("details.pgroup").forEach((d) => {
      const ps = S.schema.parameters.filter((q) => q.group === d.dataset.group);
      const changed = ps.filter((q) => JSON.stringify(S.values[q.name]) !== JSON.stringify(q.default) || S.errors[q.name]).length;
      const invalid = ps.filter((q) => S.errors[q.name] || S.shownErrors.has(q.name)).length;
      const [bc, bi] = d.querySelectorAll(".gbadge");
      bc.hidden = !changed; bc.textContent = `${changed} changed`;
      bi.hidden = !invalid; bi.textContent = `${invalid} to fix`;
    });
  }

  function updateFormState() {
    const n = Object.keys(S.errors).length;
    const changed = S.schema ? S.schema.parameters.filter((p) => JSON.stringify(S.values[p.name]) !== JSON.stringify(p.default)).length : 0;
    $("#form-state").textContent = n ? `${n} field${n > 1 ? "s" : ""} to fix` : changed ? `${changed} changed from default` : "all defaults";
    updateGroupBadges();
    updateRunButton();
    updateStale();
  }

  function resetAll() {
    if (!S.schema) return;
    for (const p of S.schema.parameters) {
      const input = document.getElementById("p-" + p.name);
      if (input) { setInput(p, input, p.default); input.closest(".prow").classList.remove("changed"); fieldError(p.name, null); }
      S.values[p.name] = p.default;
    }
    S.errors = {};
    showMsg($("#form-error"), null);
    updateFormState();
    schedule(0);
  }

  function changedParams() {
    const out = {};
    for (const p of S.schema.parameters) if (JSON.stringify(S.values[p.name]) !== JSON.stringify(p.default)) out[p.name] = S.values[p.name];
    return out;
  }

  // ------------------------------------------------------------------ validation and preview
  function schedule(ms) {
    clearTimeout(S.validateTimer);
    S.validateTimer = setTimeout(validateAndPreview, ms);
  }

  async function validateAndPreview() {
    if (!S.schema || Object.keys(S.errors).length) { geoState("fix the highlighted fields to update the preview"); return; }
    const seq = ++S.previewSeq;
    const tpl = S.tpl;
    const params = changedParams();
    const v = await api("/api/validate", { template: tpl, params });
    if (seq !== S.previewSeq) return;
    document.querySelectorAll(".prow .msg").forEach((m) => {
      const name = m.closest(".prow").dataset.name;
      if (!S.errors[name]) fieldError(name, null);
    });
    if (!v.ok) {
      // a cross-parameter problem is shown at the field just edited when the message or hint names it
      const text = v.error ? `${v.error.message} ${v.error.hint || ""}` : "";
      const named = S.lastChanged && new RegExp(`(^|[^A-Za-z0-9_])${S.lastChanged}([^A-Za-z0-9_]|$)`).test(text);
      const f = named ? S.lastChanged : v.error && v.error.field;
      if (!(f && fieldError(f, v.error))) showMsg($("#form-error"), v.error);
      else showMsg($("#form-error"), null);
      S.preview = null;
      meshWarning(null);
      renderOffers([]);
      geoState("parameters not valid: preview not updated");
      updateRunButton();
      return;
    }
    showMsg($("#form-error"), null);
    if (S.status && !S.status.femm) {
      geoOverlay(doctorBox());
      geoState("valid parameters");
      return;
    }
    geoState("building preview…");
    const t0 = performance.now();
    const r = await api("/api/preview", { template: tpl, params });
    if (seq !== S.previewSeq) return;
    if (!r.ok) {
      S.preview = null;
      meshWarning(null);
      renderOffers([]);
      if (r.doctor) { renderDoctor(r.doctor); geoOverlay(doctorBox()); }
      else geoOverlay(el("div", { class: "box" }, el("strong", { text: r.error.message }), el("p", { class: "muted", text: r.error.hint || "" })));
      geoState("preview failed");
      updateRunButton();
      return;
    }
    S.preview = r.result;
    meshWarning(r.result.meta);
    drawGeometry(r.result.geometry, S.lastTpl !== tpl);
    S.lastTpl = tpl;
    renderOffers(r.result.offers);
    markMappedGroups();
    const ms = Math.round(performance.now() - t0);
    geoState(r.result.cached ? `preview (cached, ${ms} ms)` : `preview built in ${ms} ms`);
    updateRunButton();
  }

  // templates.mesh_check: a large estimated mesh is shown under the form before anything runs (never refused)
  function meshWarning(meta) {
    const est = meta && meta.mesh_estimate;
    const node = $("#form-warning");
    if (!est || !est.warning) { showMsg(node, null); return; }
    showMsg(node, { message: `Large mesh: ${est.warning}` });
  }

  function doctorBox() {
    const b = el("div", { class: "box" }, el("strong", { text: "FEMM 5 not found" }),
      el("p", { class: "muted", text: "The geometry preview and runs need a local FEMM 5. The parameters are still checked as you type. See the diagnosis above; after installing FEMM 5 (or setting FEMM_DIR) restart femm-studio." }));
    return b;
  }
  function geoState(t) { $("#geo-state").textContent = t; }
  function geoOverlay(node) {
    const o = $("#geo-overlay");
    o.textContent = "";
    if (!node) { o.hidden = true; return; }
    o.append(node);
    o.hidden = false;
  }

  // ------------------------------------------------------------------ geometry drawing (SVG, pan/zoom)
  const G = { box: null, vb: null, drag: null, phases: {}, faceEls: [], bdryEls: [], axisym: false, units: "", userZoomed: false, hover: null };

  function phaseIndex(c) {
    if (!(c in G.phases)) G.phases[c] = Object.keys(G.phases).length;
    return G.phases[c] % 5;
  }

  function pathOf(pts) {
    let d = "";
    for (let i = 0; i < pts.length; i++) d += (i ? "L" : "M") + pts[i][0] + " " + (-pts[i][1]);
    return d;
  }

  // Refit rule: a new template always fits. For the same template the view is kept while the user
  // is zoomed in on a detail (view narrower than 98 % of the previous fit); otherwise it refits when
  // the drawing's box changes by more than 25 % (width, height, or centre shift relative to the old
  // size). It also refits whenever the new drawing no longer overlaps the view at all.
  function needsRefit(oldBox, newBox) {
    if (!oldBox || !G.vb) return true;
    const ch = Math.max(Math.abs(newBox.w / oldBox.w - 1), Math.abs(newBox.h / oldBox.h - 1),
      Math.abs((newBox.x + newBox.w / 2) - (oldBox.x + oldBox.w / 2)) / oldBox.w,
      Math.abs((newBox.y + newBox.h / 2) - (oldBox.y + oldBox.h / 2)) / oldBox.h);
    const v = G.vb;
    const overlaps = v.x < newBox.x + newBox.w && newBox.x < v.x + v.w && v.y < newBox.y + newBox.h && newBox.y < v.y + v.h;
    if (!overlaps) return true;
    const zoomedIn = G.userZoomed && v.w < oldBox.w * 0.98;
    return !zoomedIn && ch > 0.25;
  }

  function magnetTitle(pol) {
    return { out: "magnet, magnetised outward", in: "magnet, magnetised inward", side: "magnet, magnetised along the tangent or by a formula" }[pol] || "magnet";
  }

  function drawGeometry(g, refit) {
    const svg = $("#geo");
    svg.textContent = "";
    geoOverlay(null);
    G.phases = {};
    G.axisym = g.problem_type === "axisymmetric";
    G.units = UNIT_ABBR[g.units] || g.units || "";
    for (const c of g.circuits || []) phaseIndex(c);
    const bb = g.bbox || { xmin: -1, xmax: 1, ymin: -1, ymax: 1 };
    const w = bb.xmax - bb.xmin || 1;
    const h = bb.ymax - bb.ymin || 1;
    const pad = 0.04 * Math.max(w, h);
    const box = { x: bb.xmin - pad, y: -bb.ymax - pad, w: w + 2 * pad, h: h + 2 * pad };
    // axisymmetric: keep the r = 0 axis in the fitted view
    if (G.axisym && box.x > -pad) { const dx = box.x + pad; box.x -= dx; box.w += dx; }
    if (refit || needsRefit(G.box, box)) { G.vb = { ...box }; G.userZoomed = false; }
    G.box = box;
    applyView();
    const scene = sv("g", { id: "scene" });
    const present = new Set();
    G.faceEls = [];
    G.faces = g.faces;
    if (G.axisym) {
      const span = Math.max(w, h) * 50;
      scene.append(sv("line", { class: "axisline", x1: 0, x2: 0, y1: -(bb.ymax + span), y2: -(bb.ymin - span) }));
    }
    g.faces.forEach((f, i) => {
      let cls = "face ";
      if (f.class === "copper" && f.circuit) { cls += "c-copper ph-" + phaseIndex(f.circuit); present.add("ph:" + f.circuit); }
      else if (f.class === "magnet") { const pol = f.polarity || "side"; cls += "c-magnet mag-" + pol; present.add("mag:" + pol); }
      else if (f.class) { cls += "c-" + f.class; present.add(f.class); }
      else cls += "c-none";
      if (f.turns !== null && f.turns < 0) cls += " neg";
      const p = sv("path", { d: pathOf(f.pts) + "Z", class: cls, "fill-rule": "evenodd" });
      const text = f.material ? `${f.material} (${f.class === "magnet" ? magnetTitle(f.polarity) : CLASS_TITLES[f.class] || f.class})` +
        (f.circuit ? `, circuit ${f.circuit}, ${f.turns > 0 ? "+" : ""}${f.turns} turns` : "") + (f.group ? `, group ${f.group}` : "") : "region without its own label";
      p.addEventListener("pointerenter", () => { G.hover = p; $("#geo-info").textContent = text; });
      p.addEventListener("pointerleave", () => { if (G.hover === p) { G.hover = null; $("#geo-info").textContent = ""; } });
      G.faceEls.push(p);
      scene.append(p);
    });
    G.bdryEls = [];
    for (const b of g.boundaries) {
      present.add("bdry");
      const p = sv("path", { d: pathOf(b.pts), class: "bdry" });
      p.append(sv("title", {}, "boundary " + b.boundary));
      G.bdryEls.push(p);
      scene.append(p);
    }
    const span = Math.max(w, h);
    for (const lab of g.labels) {
      const dir = typeof lab.direction === "number" ? lab.direction : (lab.magdir_formula ? null : lab.magdir);
      if (lab.class === "magnet" && typeof dir === "number") {
        const L = span * 0.028;
        const t = (dir * Math.PI) / 180;
        const dx = Math.cos(t) * L, dy = Math.sin(t) * L;
        const x0 = lab.x - dx / 2, y0 = lab.y - dy / 2, x1 = lab.x + dx / 2, y1 = lab.y + dy / 2;
        const hx = Math.cos(t + 2.6) * L * 0.38, hy = Math.sin(t + 2.6) * L * 0.38;
        const kx = Math.cos(t - 2.6) * L * 0.38, ky = Math.sin(t - 2.6) * L * 0.38;
        scene.append(sv("path", { class: "arrow", d: `M${x0} ${-y0}L${x1} ${-y1}M${x1 + hx} ${-(y1 + hy)}L${x1} ${-y1}L${x1 + kx} ${-(y1 + ky)}` }));
      } else if (lab.class === "copper" && lab.circuit && lab.turns) {
        const r = span * 0.007;
        scene.append(sv("circle", { class: "turns", cx: lab.x, cy: -lab.y, r }));
        if (lab.turns > 0) scene.append(sv("circle", { class: "turns-dot", cx: lab.x, cy: -lab.y, r: r * 0.32 }));
        else scene.append(sv("path", { class: "turns", d: `M${lab.x - r * 0.7} ${-lab.y - r * 0.7}L${lab.x + r * 0.7} ${-lab.y + r * 0.7}M${lab.x - r * 0.7} ${-lab.y + r * 0.7}L${lab.x + r * 0.7} ${-lab.y - r * 0.7}` }));
      }
    }
    svg.append(scene);
    renderLegend(present, g);
    svg.setAttribute("aria-label", `Geometry of ${S.tpl}: ${g.counts.faces} regions, ${g.counts.labels} block labels` +
      (G.axisym ? ", axisymmetric (r horizontal, z vertical, axis at r = 0)" : ""));
    updateGeoOverlays();
    if (S.hlGroup) highlightGroup(S.hlGroup);
  }

  function renderLegend(present, g) {
    const lg = $("#legend");
    lg.textContent = "";
    for (const c of ["steel", "air", "nomesh"]) if (present.has(c)) lg.append(el("span", {}, el("i", { class: "sw c-" + c }), CLASS_TITLES[c]));
    if (present.has("mag:out")) lg.append(el("span", {}, el("i", { class: "sw mag-out" }), "magnet → outward"));
    if (present.has("mag:in")) lg.append(el("span", {}, el("i", { class: "sw mag-in" }), "magnet → inward"));
    if (present.has("mag:side")) lg.append(el("span", {}, el("i", { class: "sw c-magnet" }), "magnet, other direction"));
    for (const c of Object.keys(G.phases)) if (present.has("ph:" + c)) lg.append(el("span", {}, el("i", { class: "sw ph-" + phaseIndex(c) }), "phase " + c));
    if (present.has("copper")) lg.append(el("span", {}, el("i", { class: "sw c-copper" }), "conductor"));
    if (present.has("bdry")) lg.append(el("span", {}, el("i", { class: "sw bdry" }), "boundary condition"));
    const pol = present.has("mag:out") || present.has("mag:in") ?
      (G.axisym ? " (relative to +r)" : " (relative to the radius from the origin)") : "";
    lg.append(el("span", { class: "muted", text: `→ magnetisation${pol}, ⊙ +turns, ⊗ −turns · ${g.counts.labels} labels, ${g.counts.faces} regions, units ${g.units}` +
      (G.axisym ? " · axisymmetric: r across, z up" : "") }));
  }

  function applyView() {
    const v = G.vb;
    $("#geo").setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
    updateGeoOverlays();
  }

  // screen pixels per model unit, and the offset of the viewBox inside the svg (preserveAspectRatio meet)
  function viewScale() {
    const svg = $("#geo");
    const cw = svg.clientWidth, ch = svg.clientHeight;
    if (!cw || !ch || !G.vb) return null;
    const k = Math.min(cw / G.vb.w, ch / G.vb.h);
    return { k, ox: (cw - G.vb.w * k) / 2, oy: (ch - G.vb.h * k) / 2, cw, ch };
  }

  function niceLength(target) {
    const mag = Math.pow(10, Math.floor(Math.log10(target)));
    let best = mag;
    for (const m of [1, 2, 5]) if (m * mag <= target) best = m * mag;
    return best;
  }

  function updateGeoOverlays() {
    const sc = $("#geo-scale"), ax = $("#geo-axis");
    const s = viewScale();
    if (!s || !S.preview) { sc.hidden = true; ax.hidden = true; return; }
    const L = niceLength(110 / s.k);
    sc.querySelector(".bar").style.width = Math.round(L * s.k) + "px";
    sc.querySelector(".lbl").textContent = `${fmt(L)} ${G.units}`;
    sc.hidden = false;
    if (G.axisym) {
      const px = s.ox + (0 - G.vb.x) * s.k;
      ax.hidden = px < 0 || px > s.cw - 40;
      ax.style.left = Math.round(px) + "px";
    } else ax.hidden = true;
  }

  function svgPoint(evt) {
    const svg = $("#geo");
    const pt = svg.createSVGPoint();
    pt.x = evt.clientX; pt.y = evt.clientY;
    const m = svg.getScreenCTM();
    return m ? pt.matrixTransform(m.inverse()) : { x: G.vb.x + G.vb.w / 2, y: G.vb.y + G.vb.h / 2 };
  }

  function cursorText(evt) {
    const s = viewScale();
    if (!s) return "";
    const p = svgPoint(evt);
    const x = p.x, y = -p.y;
    const d = Math.max(0, Math.min(4, Math.ceil(-Math.log10(1 / s.k)) + 1));
    const f = (v) => (Math.abs(v) < 0.5 * Math.pow(10, -d) ? 0 : v).toFixed(d);
    if (G.axisym) return `r ${f(x)}  z ${f(y)} ${G.units}`;
    const th = (Math.atan2(y, x) * 180) / Math.PI;
    return `x ${f(x)}  y ${f(y)} ${G.units} · r ${f(Math.hypot(x, y))}  θ ${th.toFixed(1)}°`;
  }

  function zoomAt(f, cx, cy) {
    if (!G.vb) return;
    const v = G.vb;
    const nx = cx - (cx - v.x) * f, ny = cy - (cy - v.y) * f;
    const nw = v.w * f, nh = v.h * f;
    if (nw > G.box.w * 20 || nw < G.box.w / 400) return;
    G.vb = { x: nx, y: ny, w: nw, h: nh };
    G.userZoomed = true;
    applyView();
  }
  function zoomCentre(f) { if (G.vb) zoomAt(f, G.vb.x + G.vb.w / 2, G.vb.y + G.vb.h / 2); }
  function fit() { if (G.box) { G.vb = { ...G.box }; G.userZoomed = false; applyView(); } }
  function pan(dx, dy) { if (G.vb) { G.vb.x += dx * G.vb.w; G.vb.y += dy * G.vb.h; G.userZoomed = true; applyView(); } }

  function wireGeometry() {
    const svg = $("#geo");
    svg.addEventListener("wheel", (e) => { e.preventDefault(); const p = svgPoint(e); zoomAt(e.deltaY > 0 ? 1.15 : 1 / 1.15, p.x, p.y); }, { passive: false });
    svg.addEventListener("pointerdown", (e) => {
      if (!G.vb) return;
      G.drag = { x: e.clientX, y: e.clientY, vb: { ...G.vb }, w: svg.clientWidth, h: svg.clientHeight };
      svg.setPointerCapture(e.pointerId);
      svg.classList.add("dragging");
    });
    svg.addEventListener("pointermove", (e) => {
      $("#geo-cursor").textContent = cursorText(e);
      if (!G.drag) return;
      const d = G.drag;
      const scale = Math.max(d.vb.w / d.w, d.vb.h / d.h);
      G.vb = { ...d.vb, x: d.vb.x - (e.clientX - d.x) * scale, y: d.vb.y - (e.clientY - d.y) * scale };
      G.userZoomed = true;
      applyView();
    });
    svg.addEventListener("pointerleave", () => {
      $("#geo-cursor").textContent = "";
      if (!G.drag) { G.hover = null; $("#geo-info").textContent = ""; }
    });
    const end = () => { G.drag = null; svg.classList.remove("dragging"); };
    svg.addEventListener("pointerup", end);
    svg.addEventListener("pointercancel", end);
    svg.addEventListener("keydown", (e) => {
      const k = e.key;
      if (k === "+" || k === "=") zoomCentre(1 / 1.25);
      else if (k === "-" || k === "_") zoomCentre(1.25);
      else if (k === "0") fit();
      else if (k === "ArrowLeft") pan(-0.1, 0);
      else if (k === "ArrowRight") pan(0.1, 0);
      else if (k === "ArrowUp") pan(0, -0.1);
      else if (k === "ArrowDown") pan(0, 0.1);
      else return;
      e.preventDefault();
    });
    $("#zoom-in").addEventListener("click", () => zoomCentre(1 / 1.25));
    $("#zoom-out").addEventListener("click", () => zoomCentre(1.25));
    $("#zoom-fit").addEventListener("click", fit);
    if (window.ResizeObserver) new ResizeObserver(() => updateGeoOverlays()).observe($("#stage"));
  }

  // ------------------------------------------------------------------ parameter group -> regions
  // Which preview regions a parameter group shapes, from the preview data alone: magnets -> magnet
  // regions; winding / excitation -> conductors; rotor -> the regions of the builder's rotate_groups
  // (or its groups.rotor); stator -> groups.stator, else the steel outside the rotor groups; domain ->
  // the largest air region and the boundary-condition edges. Geometry, materials, mesh and solver
  // touch everything and are not mapped.
  function groupPicker(group) {
    const pv = S.preview;
    if (!pv || !G.faces) return null;
    const meta = pv.meta || {};
    const named = meta.groups || {};
    const rotor = new Set([...(Array.isArray(meta.rotate_groups) ? meta.rotate_groups : []), ...(typeof named.rotor === "number" ? [named.rotor] : [])]);
    if (group === "magnets") return G.faces.some((f) => f.class === "magnet") ? { face: (f) => f.class === "magnet" } : null;
    if (group === "winding" || group === "excitation") return G.faces.some((f) => f.class === "copper") ? { face: (f) => f.class === "copper" } : null;
    if (group === "rotor" && rotor.size) return { face: (f) => rotor.has(f.group) && f.class && f.class !== "air" };
    if (group === "stator") {
      if (typeof named.stator === "number") return { face: (f) => f.group === named.stator && f.class !== "air" };
      if (rotor.size) return { face: (f) => f.class === "steel" && !rotor.has(f.group) };
      return null;
    }
    if (group === "domain") {
      let big = -1, idx = -1;
      G.faces.forEach((f, i) => { if (f.class === "air" && f.area > big) { big = f.area; idx = i; } });
      return { face: (f, i) => i === idx, bdry: true };
    }
    return null;
  }

  function highlightGroup(group) {
    S.hlGroup = group;
    const scene = document.getElementById("scene");
    if (!scene) return;
    const pick = group ? groupPicker(group) : null;
    scene.classList.toggle("dim", !!pick);
    G.faceEls.forEach((p, i) => p.classList.toggle("hl", !!(pick && pick.face(G.faces[i], i))));
    G.bdryEls.forEach((p) => p.classList.toggle("hl", !!(pick && pick.bdry)));
  }

  function markMappedGroups() {
    document.querySelectorAll("details.pgroup").forEach((d) => {
      const m = !!groupPicker(d.dataset.group);
      d.classList.toggle("mapped", m);
      d.querySelector("summary").title = m ? "Hover or focus to highlight the regions this group shapes" : "";
    });
  }

  // ------------------------------------------------------------------ experiments offered
  // current value of another option of the same offer (typed value, else its default)
  function optValue(o, key, name) {
    if (name in S.offerOpts[key]) return Number(S.offerOpts[key][name]);
    const d = o.options.find((x) => x.name === name);
    return d ? Number(d.default) : NaN;
  }

  // the minimum of an option; op.min_rule (offers.COGGING_MIN_RULE) makes it follow another option:
  // max(floor, ceil(per x value - 1e-9) + plus), the rule the server enforces
  function dynMin(o, key, op) {
    const r = op.min_rule;
    if (!r) return op.min;
    const x = optValue(o, key, r.option);
    if (!Number.isFinite(x)) return op.min;
    return Math.max(r.floor, Math.ceil(r.per * x - 1e-9) + r.plus);
  }

  function hintText(o, key, op, lo) {
    if (!op.min_rule) return `${op.label}: ${op.hint}`;
    const x = optValue(o, key, op.min_rule.option);
    return `${op.label}: at least ${lo} for ${op.min_rule.option} = ${x}; ${op.hint}`;
  }

  function renderOffers(list) {
    const box = $("#offers");
    box.textContent = "";
    if (!list || !list.length) {
      box.append(el("p", { class: "muted small", text: S.preview ? "No optional experiments for this model: the run gives the health check and the field map." : "Experiments appear once the geometry preview is built." }));
      return;
    }
    for (const o of list) {
      const key = S.tpl + ":" + o.id;
      if (!(key in S.offerSel)) S.offerSel[key] = !!o.default;
      const on = S.offerSel[key];
      const wrap = el("div", { class: "offer" + (on ? " on" : "") });
      const cb = el("input", { type: "checkbox", id: "o-" + o.id });
      cb.checked = on;
      cb.addEventListener("change", () => { S.offerSel[key] = cb.checked; wrap.classList.toggle("on", cb.checked); updateRunButton(); });
      wrap.append(el("label", { for: "o-" + o.id }, cb, el("span", {}, el("span", { class: "title", text: o.title }), el("br"), el("span", { class: "odesc", text: o.description }))));
      const opts = el("div", { class: "opts" });
      S.offerOpts[key] = S.offerOpts[key] || {};
      const checks = [];        // one per number field; every edit in this offer re-runs them all
      for (const op of o.options) {
        const id = `o-${o.id}-${op.name}`;
        const cur = op.name in S.offerOpts[key] ? S.offerOpts[key][op.name] : op.default;
        let input;
        if (op.type === "bool") {
          input = el("input", { type: "checkbox", id });
          input.checked = !!cur;
          input.addEventListener("change", () => { S.offerOpts[key][op.name] = input.checked; });
          opts.append(el("div", { class: "opt boolopt" }, el("label", { for: id, text: op.label }), input));
          continue;
        }
        if (op.type === "choice") {
          input = el("select", { id });
          op.choices.forEach((c, i) => input.append(el("option", { value: String(c), text: op.labels ? op.labels[i] : String(c) })));
          input.value = String(cur);
          input.addEventListener("change", () => { const c = op.choices.find((x) => String(x) === input.value); S.offerOpts[key][op.name] = c; });
        } else {
          input = el("input", { type: "number", id, step: op.type === "int" ? "1" : "any", min: op.min, max: op.max, class: "num" });
          input.value = cur;
          let hintNode = null;
          // write=false: show the state of the field without storing a value the user did not type
          const check = (write) => {
            const lo = dynMin(o, key, op);
            if (lo !== undefined) input.min = lo;
            const v = Number(input.value);
            const bad = input.value.trim() === "" || !Number.isFinite(v) || (op.type === "int" && !Number.isInteger(v)) ||
              (lo !== undefined && v < lo) || (op.max !== undefined && v > op.max);
            input.setAttribute("aria-invalid", bad ? "true" : "false");
            input.title = bad ? `${op.label}: ${lo} to ${op.max} ${op.unit}` : "";
            if (write) { if (!bad) S.offerOpts[key][op.name] = v; else delete S.offerOpts[key][op.name]; }
            if (hintNode) hintNode.textContent = hintText(o, key, op, lo);
          };
          input.addEventListener("input", () => { check(true); checks.forEach((c) => c.fn !== check && c.fn(false)); updateRunButton(); });
          checks.push({ fn: check, hint: (n) => { hintNode = n; } });
        }
        const hintId = op.hint ? id + "-hint" : null;
        if (hintId) input.setAttribute("aria-describedby", hintId);
        opts.append(el("div", { class: "opt" }, el("label", { for: id, text: op.label }), input, el("span", { class: "unit", text: op.unit === "-" || op.unit === "1" ? "" : op.unit })));
        if (op.hint) {
          const n = el("div", { class: "ohint small muted", id: hintId, text: `${op.label}: ${op.hint}` });
          opts.append(n);
          if (op.type !== "bool" && op.type !== "choice") checks[checks.length - 1].hint(n);
        }
      }
      checks.forEach((c) => c.fn(false));
      if (o.options.length) wrap.append(opts);
      box.append(wrap);
    }
  }

  function selectedExperiments() {
    if (!S.preview) return [];
    return S.preview.offers.filter((o) => S.offerSel[S.tpl + ":" + o.id]).map((o) => ({ id: o.id, options: { ...(S.offerOpts[S.tpl + ":" + o.id] || {}) } }));
  }

  function updateRunButton() {
    const btn = $("#run");
    const note = $("#run-note");
    let why = "";
    if (S.status && !S.status.femm) why = "FEMM 5 not found";
    else if (Object.keys(S.errors).length) why = "fix the parameter fields first";
    else if (!S.preview) why = "waiting for a valid preview";
    else if (document.querySelector(".offer.on [aria-invalid=true]")) why = "an experiment option is out of range";
    btn.disabled = !!why;
    const n = selectedExperiments().length;
    note.textContent = why || `${n} experiment${n === 1 ? "" : "s"} + health check + field map · Ctrl+Enter`;
  }

  // ------------------------------------------------------------------ jobs
  async function run() {
    if ($("#run").disabled) return;
    showMsg($("#run-error"), null);
    const body = { template: S.tpl, params: changedParams(), experiments: selectedExperiments() };
    $("#run").disabled = true;
    const r = await api("/api/jobs", body);
    updateRunButton();
    if (!r.ok) {
      if (r.doctor) renderDoctor(r.doctor);
      const f = r.error && r.error.field;
      showMsg($("#run-error"), r.error);
      if (f && f.indexOf(".") < 0) fieldError(f, r.error);
      return;
    }
    renderQueue(r.result.queue);
    follow(r.result.job.id, true, true);
  }

  function follow(jobId, switchView, fromRun) {
    if (S.es) { S.es.close(); S.es = null; }
    S.follow = jobId;
    S.stages = [];
    S.stageState = {};
    S.charts = {};
    S.chartOrder = [];
    S.chartSel = null;
    S.chartPinned = false;
    // a run without a sweep shows the field map when it finishes, unless the user picks a tab meanwhile
    S.autoField = !!fromRun;
    $("#live").hidden = false;
    $("#live-empty").hidden = true;
    $("#live-title").textContent = "Job " + jobId;
    $("#live-sub").textContent = "connecting…";
    $("#stages").textContent = "";
    $("#log").textContent = "";
    $("#chart").textContent = "";
    $("#chart-title").textContent = "";
    renderChartTabs();
    setProgress(0, "");
    $("#cancel-live").hidden = false;
    $("#cancel-live").onclick = () => cancel(jobId);
    if (switchView) showView("live");
    const es = new EventSource(`/api/jobs/${jobId}/events?token=${encodeURIComponent(S.token)}`);
    S.es = es;
    es.onmessage = (m) => { try { onEvent(jobId, JSON.parse(m.data)); } catch (e) { logLine("bad event: " + e); } };
    es.addEventListener("end", () => { es.close(); if (S.es === es) S.es = null; loadResult(jobId); });
    es.onerror = () => { if (es.readyState === EventSource.CLOSED) logLine("event stream closed"); };
  }

  function logLine(t) {
    const log = $("#log");
    log.textContent += t + "\n";
    log.scrollTop = log.scrollHeight;
  }

  function setProgress(frac, cls) {
    const p = $("#progress");
    const pct = Math.max(0, Math.min(100, Math.round(frac * 100)));
    $("#progress-bar").style.width = pct + "%";
    p.setAttribute("aria-valuenow", String(pct));
    p.className = "progress " + (cls || "");
  }

  function renderStages() {
    const ol = $("#stages");
    ol.textContent = "";
    for (const s of S.stages) ol.append(el("li", { class: S.stageState[s] || "", text: s.replace(/_/g, " ") }));
  }

  function onEvent(jobId, ev) {
    if (jobId !== S.follow) return;
    if (ev.type === "queued") {
      $("#live-sub").textContent = ev.position > 1 ? `queued, position ${ev.position}` : "starting…";
    } else if (ev.type === "stage") {
      S.stages = ev.stages || S.stages;
      for (let i = 0; i < ev.index; i++) if (S.stageState[S.stages[i]] !== "err") S.stageState[S.stages[i]] = "ok";
      S.stageState[ev.stage] = "running";
      S.curStage = { index: ev.index, count: ev.count };
      $("#live-sub").textContent = ev.label + "…";
      setProgress(ev.index / ev.count, "");
      renderStages();
      logLine(`[${ev.t.toFixed(1)} s] ${ev.label}`);
      // the job carries its own chart spec, so a job reopened from the queue draws its curve whatever
      // template is in the form now; the preview's offers are only a fallback for older events
      const offer = ev.chart ? { id: ev.stage, title: ev.chart.title || ev.stage, chart: ev.chart }
        : S.preview && S.preview.offers.find((o) => o.id === ev.stage);
      if (offer) startChart(offer);
    } else if (ev.type === "progress") {
      if (ev.step && ev.total && S.curStage) {
        setProgress((S.curStage.index + ev.step / ev.total) / S.curStage.count, "");
        $("#live-sub").textContent = `${ev.offer.replace(/_/g, " ")}: step ${ev.step}/${ev.total}, ${ev.solves} solves, ${ev.elapsed_s.toFixed(1)} s`;
      }
      const c = S.charts[ev.offer];
      if (c && ev.values && addPoint(c, ev.values)) {
        S.autoField = false;
        if (S.chartSel === ev.offer) scheduleDraw();
      }
    } else if (ev.type === "health") {
      logLine(`health check: ${ev.verdict} (${ev.summary.passed} passed, ${ev.summary.failed} failed, ${ev.summary.not_applicable} n/a)`);
    } else if (ev.type === "experiment_done") {
      S.stageState[ev.offer] = "ok";
      if (S.charts[ev.offer]) S.charts[ev.offer].state = "ok";
      renderStages();
      renderChartTabs();
      if (S.chartSel === ev.offer) scheduleDraw();
      logLine(`${ev.offer}: done, checks ${ev.verdict}`);
    } else if (ev.type === "experiment_error") {
      S.stageState[ev.offer] = "err";
      if (S.charts[ev.offer]) S.charts[ev.offer].state = "err";
      renderStages();
      renderChartTabs();
      if (S.chartSel === ev.offer) scheduleDraw();
      logLine(`${ev.offer}: ${ev.message}`);
    } else if (ev.type === "log") {
      logLine(ev.message);
    } else if (ev.type === "done") {
      for (const s of S.stages) if (S.stageState[s] === "running") S.stageState[s] = ev.state === "done" ? "ok" : "err";
      for (const c of Object.values(S.charts)) if (c.state === "running") c.state = ev.state === "done" ? "ok" : "err";
      renderStages();
      renderChartTabs();
      scheduleDraw();
      setProgress(ev.state === "done" ? 1 : (S.curStage ? S.curStage.index / S.curStage.count : 0), ev.state === "done" ? "done" : "failed");
      $("#live-sub").textContent = ev.state === "done" ? `finished in ${ev.t.toFixed(1)} s, model health ${ev.verdict}` :
        ev.state === "cancelled" ? "cancelled" : "failed: " + (ev.error ? ev.error.message : "");
      $("#cancel-live").hidden = true;
      logLine(`[${ev.t.toFixed(1)} s] ${ev.state}` + (ev.error ? `: ${ev.error.message}` : ""));
      refreshQueue();
    }
  }

  async function cancel(jobId) {
    const r = await api(`/api/jobs/${jobId}/cancel`, {});
    if (r.ok) logLine("cancel requested");
    refreshQueue();
  }

  async function refreshQueue() {
    const r = await api("/api/jobs");
    if (r.ok) renderQueue(r.result.jobs);
  }

  function renderQueue(jobs) {
    const ul = $("#queue");
    ul.textContent = "";
    jobs = jobs || [];
    S.queueJobs = jobs;
    $("#queue-panel").hidden = !jobs.length;
    const active = jobs.filter((j) => j.state === "queued" || j.state === "running");
    $("#queue-summary").textContent = active.length ? `${active.length} job${active.length > 1 ? "s" : ""} active` : "";
    for (const j of jobs) {
      const li = el("li", { class: j.id === S.follow ? "current" : "" });
      const open = el("button", { type: "button", class: "link", title: "Show this job", text: `${j.template}: ${j.experiments.join(", ") || "solve + checks"}` });
      open.addEventListener("click", () => { follow(j.id, true); });
      li.append(el("div", {}, open, el("div", { class: "jid", text: j.id })), el("span", { class: "small muted", text: j.state + (j.stage ? ` (${j.stage})` : "") }));
      if (j.state === "queued" || j.state === "running") {
        const b = el("button", { type: "button", class: "btn small danger", text: "Cancel", "aria-label": "Cancel job " + j.id });
        b.addEventListener("click", () => cancel(j.id));
        li.append(b);
      } else li.append(el("span"));
      ul.append(li);
    }
    renderCompareChoices();
    clearTimeout(S.queueTimer);
    if (active.length) S.queueTimer = setTimeout(refreshQueue, 2000);
  }

  // ------------------------------------------------------------------ live charts: one per experiment of the job
  function startChart(offer) {
    if (!S.charts[offer.id]) {
      const spec = offer.chart;
      S.charts[offer.id] = { id: offer.id, title: offer.title, kind: spec.kind || "line", x: spec.x, y: spec.y, z: spec.z,
        xlabel: spec.xlabel, ylabel: spec.ylabel, zlabel: spec.zlabel, pts: [], cells: new Map(), state: "running" };
      S.chartOrder.push(offer.id);
    }
    S.charts[offer.id].state = "running";
    if (!S.chartPinned || !S.chartSel) S.chartSel = offer.id;
    renderChartTabs();
    drawChart();
  }

  function addPoint(c, values) {
    const x = values[c.x], y = values[c.y];
    if (typeof x !== "number" || typeof y !== "number") return false;
    if (c.kind === "grid") {
      const z = values[c.z];
      if (typeof z !== "number") return false;
      const key = x + "|" + y;
      const cell = c.cells.get(key) || { x, y, sum: 0, n: 0 };
      cell.sum += z; cell.n += 1;
      c.cells.set(key, cell);
      return true;
    }
    c.pts.push([x, y]);
    return true;
  }

  function scheduleDraw() {
    if (S.drawPending) return;
    S.drawPending = true;
    requestAnimationFrame(() => { S.drawPending = false; drawChart(); });
  }

  function renderChartTabs() {
    const box = $("#chart-tabs");
    box.textContent = "";
    if (S.chartOrder.length < 2) { box.hidden = true; updateChartTitle(); return; }
    box.hidden = false;
    for (const id of S.chartOrder) {
      const c = S.charts[id];
      const mark = { ok: "✓", err: "✕", running: "●" }[c.state] || "";
      const b = el("button", { type: "button", "aria-pressed": id === S.chartSel ? "true" : "false",
        title: `${c.title}: ${c.state === "running" ? "running" : c.state === "ok" ? "done" : "failed"}` },
        c.title, el("span", { class: "st " + c.state, "aria-hidden": "true", text: mark }));
      b.addEventListener("click", () => { S.chartSel = id; S.chartPinned = true; renderChartTabs(); drawChart(); });
      box.append(b);
    }
    updateChartTitle();
  }

  function updateChartTitle() {
    const c = S.charts[S.chartSel];
    $("#chart-title").textContent = c ? `${c.title} (${c.state === "running" ? "live" : c.state === "ok" ? "final" : "stopped"})` +
      (c.kind === "grid" ? ` · ${c.cells.size} (i_d, i_q) points, colour = mean ${c.zlabel || c.z} over the rotor positions solved` : "") : "";
  }

  function niceTicks(lo, hi, n) {
    if (!(hi > lo)) { const d = Math.abs(lo) * 0.1 || 1; lo -= d; hi += d; }
    const raw = (hi - lo) / n;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const t = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) t.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return { lo: Math.min(lo, t[0]), hi: Math.max(hi, t[t.length - 1]), ticks: t };
  }

  function tickFmt(v) {
    if (v === 0) return "0";
    const a = Math.abs(v);
    if (a >= 1e4 || a < 1e-2) return v.toExponential(1).replace("e+", "e").replace(".0e", "e");
    return String(Number(v.toPrecision(3)));
  }

  // axes, grid and labels into an svg; returns the data -> pixel maps
  function axes(svg, xs, ys, xlabel, ylabel, rightPad) {
    const W = svg.clientWidth || 600, H = svg.clientHeight || 260;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const m = { l: 64, r: 14 + (rightPad || 0), t: 10, b: 36 };
    const xt = niceTicks(xs.length ? Math.min(...xs) : 0, xs.length ? Math.max(...xs) : 1, Math.max(3, Math.min(6, Math.floor(W / 90))));
    const yt = niceTicks(ys.length ? Math.min(...ys) : -1, ys.length ? Math.max(...ys) : 1, H < 220 ? 4 : 5);
    const X = (v) => m.l + ((v - xt.lo) / (xt.hi - xt.lo)) * (W - m.l - m.r);
    const Y = (v) => H - m.b - ((v - yt.lo) / (yt.hi - yt.lo)) * (H - m.t - m.b);
    for (const v of yt.ticks) {
      svg.append(sv("line", { class: "grid", x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }));
      svg.append(sv("text", { class: "tick", x: m.l - 6, y: Y(v) + 3, "text-anchor": "end" }, tickFmt(v)));
    }
    for (const v of xt.ticks) svg.append(sv("text", { class: "tick", x: X(v), y: H - m.b + 14, "text-anchor": "middle" }, tickFmt(v)));
    svg.append(sv("line", { class: "axis", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    svg.append(sv("line", { class: "axis", x1: m.l, x2: m.l, y1: m.t, y2: H - m.b }));
    svg.append(sv("text", { class: "alabel", x: (m.l + W - m.r) / 2, y: H - 4, "text-anchor": "middle" }, xlabel || ""));
    svg.append(sv("text", { class: "alabel", x: 12, y: (m.t + H - m.b) / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${(m.t + H - m.b) / 2})` }, ylabel || ""));
    return { X, Y, W, H, m, xt, yt };
  }

  function drawLines(svg, series, xlabel, ylabel) {
    svg.textContent = "";
    const all = series.flatMap((s) => s.pts);
    const a = axes(svg, all.map((p) => p[0]), all.map((p) => p[1]), xlabel, ylabel);
    for (const s of series) {
      if (!s.pts.length) continue;
      svg.append(sv("polyline", { class: "series" + (s.cls ? " " + s.cls : ""), points: s.pts.map((p) => `${a.X(p[0])},${a.Y(p[1])}`).join(" ") }));
      s.pts.forEach((p, i) => {
        const last = s.live && i === s.pts.length - 1;
        svg.append(sv("circle", { class: "pt" + (s.cls ? " " + s.cls : "") + (last ? " last" : ""), cx: a.X(p[0]), cy: a.Y(p[1]), r: last ? 4 : 2.5 }));
      });
    }
  }

  function rampColor(t) {
    const r = RAMPS[theme()] || RAMPS.light;
    t = Math.max(0, Math.min(1, t)) * (r.length - 1);
    const i = Math.min(r.length - 2, Math.floor(t)), f = t - i;
    const a = parseInt(r[i].slice(1), 16), b = parseInt(r[i + 1].slice(1), 16);
    const ch = (s) => Math.round(((a >> s) & 255) * (1 - f) + ((b >> s) & 255) * f);
    return "#" + [16, 8, 0].map((s) => ch(s).toString(16).padStart(2, "0")).join("");
  }

  function minStep(vals) {
    const u = Array.from(new Set(vals)).sort((p, q) => p - q);
    let s = Infinity;
    for (let i = 1; i < u.length; i++) s = Math.min(s, u[i] - u[i - 1]);
    return Number.isFinite(s) ? s : null;
  }

  function drawGrid(svg, c) {
    svg.textContent = "";
    const cells = Array.from(c.cells.values());
    const xs = cells.map((q) => q.x), ys = cells.map((q) => q.y);
    const dx = minStep(xs), dy = minStep(ys);
    // half a grid step of room around the outer cells
    const ex = xs.length ? [Math.min(...xs) - (dx || 0) / 2, Math.max(...xs) + (dx || 0) / 2] : [];
    const ey = ys.length ? [Math.min(...ys) - (dy || 0) / 2, Math.max(...ys) + (dy || 0) / 2] : [];
    const a = axes(svg, ex, ey, c.xlabel, c.ylabel, 70);
    if (!cells.length) return;
    const zs = cells.map((q) => q.sum / q.n);
    const zlo = Math.min(...zs), zhi = Math.max(...zs);
    const pw = dx ? Math.abs(a.X(dx) - a.X(0)) : 18, ph = dy ? Math.abs(a.Y(0) - a.Y(dy)) : 18;
    const w = Math.max(4, Math.min(48, pw * 0.86)), h = Math.max(4, Math.min(48, ph * 0.86));
    cells.forEach((q, i) => {
      const z = zs[i];
      const r = sv("rect", { class: "cell", x: a.X(q.x) - w / 2, y: a.Y(q.y) - h / 2, width: w, height: h, rx: 2,
        fill: rampColor(zhi > zlo ? (z - zlo) / (zhi - zlo) : 0.5) });
      r.append(sv("title", {}, `i_d ${fmt(q.x)} A, i_q ${fmt(q.y)} A: ${c.zlabel || c.z} ${fmt(z)} (mean of ${q.n} rotor position${q.n > 1 ? "s" : ""})`));
      svg.append(r);
    });
    // colour key
    const gid = "ramp-" + theme();
    const defs = sv("defs");
    const lg = sv("linearGradient", { id: gid, x1: 0, y1: 1, x2: 0, y2: 0 });
    (RAMPS[theme()] || RAMPS.light).forEach((col, i, arr) => lg.append(sv("stop", { offset: i / (arr.length - 1), "stop-color": col })));
    defs.append(lg);
    svg.append(defs);
    const kx = a.W - 54, ky0 = a.m.t + 22, ky1 = a.H - a.m.b - 8;
    svg.append(sv("text", { class: "lg", x: a.W - 4, y: a.m.t + 10, "text-anchor": "end" }, c.zlabel || c.z));
    svg.append(sv("rect", { x: kx, y: ky0, width: 12, height: ky1 - ky0, fill: `url(#${gid})`, class: "cell" }));
    svg.append(sv("text", { class: "tick", x: kx + 16, y: ky0 + 8 }, tickFmt(zhi)));
    svg.append(sv("text", { class: "tick", x: kx + 16, y: ky1 }, tickFmt(zlo)));
  }

  function drawChart() {
    const svg = $("#chart");
    const c = S.charts[S.chartSel];
    svg.textContent = "";
    updateChartTitle();
    if (!c) return;
    svg.setAttribute("aria-label", `${c.title}: live chart`);
    if (c.kind === "grid") drawGrid(svg, c);
    else drawLines(svg, [{ pts: c.pts, live: c.state === "running" }], c.xlabel, c.ylabel);
  }

  // ------------------------------------------------------------------ results
  async function loadResult(jobId) {
    const r = await api("/api/jobs/" + jobId);
    if (!r.ok || jobId !== S.follow) return;
    const res = r.result.result;
    if (!res) return;
    renderResult(jobId, res);
    if (S.autoField && res.field && res.field.png && !Object.values(S.charts).some((c) => c.pts.length || c.cells.size)) showView("field");
    S.autoField = false;
  }

  // images: the dark twin (plotting.dark_companions) in the dark theme when the job has one
  function setImage(img, jobId, rel, dark) {
    img.dataset.job = jobId;
    img.dataset.rel = rel;
    img.dataset.dark = dark && dark[rel] ? dark[rel] : "";
    // an image without a dark twin (older job, dark_images off) is framed in the dark theme
    img.classList.toggle("light-only", !img.dataset.dark);
    themeImage(img);
  }
  function themeImage(img) {
    if (!img.dataset.rel) return;
    const rel = theme() === "dark" && img.dataset.dark ? img.dataset.dark : img.dataset.rel;
    const url = fileUrl(img.dataset.job, rel);
    if (img.getAttribute("src") !== url) img.src = url;
  }
  function rethemeImages() {
    document.querySelectorAll("img[data-rel]").forEach(themeImage);
    if (S.view === "live") drawChart();
    if (S.lastCompare) renderCompare(S.lastCompare);
  }

  function renderResult(jobId, res) {
    S.shown = { jobId, res };
    $("#results-empty").hidden = true;
    $("#results").hidden = false;
    const pane = $(".pane.right");
    pane.scrollTop = $("#results-panel").offsetTop - pane.offsetTop - 8;
    updateChartTitle();
    const v = $("#verdict");
    v.className = "verdict " + res.verdict;
    v.textContent = "";
    const hs = res.health ? res.health.summary : null;
    v.append(badge(res.verdict), el("div", {}, el("strong", { text: `Model health ${res.verdict}` }),
      el("div", { class: "small muted", text: hs ? `${hs.passed} passed, ${hs.failed} failed, ${hs.not_applicable} not applicable · ${S.tpl === res.template ? "" : res.template + " · "}job ${jobId}` : "health check did not run" })));
    renderUsed(jobId, res);
    updateStale();
    const tb = $("#headline tbody");
    tb.textContent = "";
    const fieldRow = res.field && typeof res.field.B_max_T === "number" ? [{ label: "|B| max (element)", value: res.field.B_max_T, unit: "T", verdict: res.verdict, source: "field map" }] : [];
    for (const h of [...res.headline, ...fieldRow]) {
      tb.append(el("tr", {}, el("td", {}, h.label, el("span", { class: "src", text: h.source.replace(/_/g, " ") + (h.footing ? `, ${h.footing}` : "") })),
        el("td", { class: "num", text: fmt(h.value) }), el("td", { class: "unitc", text: h.unit === "1" ? "" : h.unit }), el("td", {}, badge(h.verdict))));
    }
    if (!tb.children.length) tb.append(el("tr", {}, el("td", { colspan: "4", class: "muted", text: "no experiment numbers (health check and field map only)" })));
    S.lastCompare = null;
    $("#compare-block").hidden = true;
    $("#compare-block").textContent = "";
    renderCompareChoices();
    const et = $("#estimates tbody");
    et.textContent = "";
    for (const e of res.estimates || []) {
      const info = e.verdict === "INFO";
      const vcell = info ? el("span", { class: "badge NA", title: "no tolerance stated by the template: informational, not graded",
        text: "INFO" }) : badge(e.verdict);
      et.append(el("tr", { title: (info ? "No tolerance stated: informational. " : "") + (e.notes || "") },
        el("td", {}, e.label, el("span", { class: "src", text: e.key + (info && typeof e.ratio === "number" ? ` · FEM / estimate ${fmt(e.ratio)}` : "") })),
        el("td", { class: "num", text: fmt(e.analytic) + " " + e.unit }), el("td", { class: "num", text: fmt(e.fem) }),
        el("td", { class: "num", text: typeof e.diff_pct === "number" ? e.diff_pct.toFixed(1) + " %" : "n/a" }),
        el("td", { class: "num", text: typeof e.tolerance_pct === "number" ? e.tolerance_pct + " %" : "none stated" }), el("td", {}, vcell)));
    }
    $("#estimates-block").hidden = !(res.estimates || []).length;
    const du = $("#doubts");
    du.textContent = "";
    for (const d of res.doubts || []) du.append(el("li", { text: d }));
    $("#doubts-block").hidden = !(res.doubts || []).length;
    const er = $("#errors");
    er.textContent = "";
    for (const [k, e] of Object.entries(res.errors || {})) er.append(el("li", { text: `${k}: ${typeof e === "string" ? e : e.message}` }));
    $("#errors-block").hidden = !Object.keys(res.errors || {}).length;
    // rules
    const rules = $("#rules");
    rules.textContent = "";
    const groups = [["model (health check)", res.health ? res.health.checks : [], res.verdict]];
    for (const [k, x] of Object.entries(res.experiments || {})) groups.push([k.replace(/_/g, " "), x.health, x.verdict]);
    for (const [name, checks, verdict] of groups) {
      const d = el("details", { open: verdict !== "PASS" ? true : null }, el("summary", {}, badge(verdict), " ", name, el("span", { class: "muted small", text: ` (${checks.length} rules)` })));
      for (const c of checks) d.append(el("div", { class: "rule" }, badge(c.verdict), el("span", { class: "rname", text: c.name }), el("span", { class: "rmsg", text: c.message || "" })));
      rules.append(d);
    }
    // downloads (light images only; the dark twins are for the page)
    const dl = $("#downloads");
    dl.textContent = "";
    for (const f of res.files || []) {
      if (f.path.indexOf("frames/") === 0) continue;
      const parts = f.path.split("/");
      const name = parts.pop();
      dl.append(el("li", {}, parts.length ? el("span", { class: "dir", text: parts.join("/") + "/" }) : null,
        el("a", { href: fileUrl(jobId, f.path, true), download: name, text: name }), el("span", { class: "size", text: bytes(f.bytes) })));
    }
    $("#folder").textContent = res.output_dir;
    $("#snippet").textContent = res.snippet;
    $("#copy-snippet").onclick = () => copy(res.snippet, $("#copy-snippet"));
    $("#copy-folder").onclick = () => copy(res.output_dir, $("#copy-folder"));
    // centre views
    const dark = res.dark || {};
    if (res.field && res.field.png) {
      setImage($("#field-img"), jobId, res.field.png, dark);
      $("#field-cap").textContent = `|B| per element, ${res.field.elements} elements, max ${fmt(res.field.B_max_T)} T (p99 ${fmt(res.field.B_p99_T)} T) · model health ${res.verdict} · click to enlarge`;
      $("#field-fig").hidden = false; $("#field-empty").hidden = true;
      dotTab("field");
    }
    const anim = (res.experiments || {}).animation;
    if (anim && anim.files && anim.files.gif) {
      setImage($("#anim-img"), jobId, anim.files.gif, dark);
      $("#anim-cap").textContent = `${anim.animation ? anim.animation.frames : ""} frames, fixed |B| scale 0-${anim.animation ? fmt(anim.animation.b_max_T) : "?"} T, fixed flux-line levels. A sequence of magnetostatic solutions, not a transient simulation.`;
      $("#anim-fig").hidden = false; $("#anim-empty").hidden = true;
      dotTab("animation");
    } else { $("#anim-fig").hidden = true; $("#anim-empty").hidden = false; }
    const plots = $("#plots");
    plots.textContent = "";
    for (const [k, x] of Object.entries(res.experiments || {})) {
      for (const [fk, path] of Object.entries(x.files || {})) {
        if (!fk.startsWith("png_") || !path.endsWith(".png")) continue;
        const title = `${k.replace(/_/g, " ")}: ${fk.slice(4)}`;
        const img = el("img", { alt: `${k} ${fk.slice(4)} plot`, loading: "lazy" });
        setImage(img, jobId, path, dark);
        const btn = el("button", { type: "button", class: "zoomable", title: "Open larger", "aria-label": `Open the ${title} plot larger` }, img);
        btn.addEventListener("click", () => openLightbox(img, title));
        plots.append(el("figure", {}, btn, el("figcaption", { class: "small muted" }, title + " ", badge(x.verdict))));
      }
    }
    $("#plots-empty").hidden = !!plots.children.length;
    if (plots.children.length) dotTab("plots");
  }

  // the form no longer matches the parameters of the job on display
  function updateStale() {
    const box = $("#stale");
    if (!S.shown || !S.schema) { box.hidden = true; return; }
    const res = S.shown.res;
    let text = "";
    if (res.template !== S.tpl) text = `Form edited since this job: the form holds ${S.tpl}, this job ran ${res.template}.`;
    else {
      const diff = S.schema.parameters.filter((p) => !(res.params && p.name in res.params && sameValue(res.params[p.name], S.values[p.name])) || S.errors[p.name]).map((p) => p.name);
      if (diff.length) text = `Form edited since this job: ${diff.slice(0, 6).join(", ")}${diff.length > 6 ? ` and ${diff.length - 6} more` : ""}. The numbers below are for the job's parameters.`;
    }
    box.textContent = text;
    box.hidden = !text;
  }

  // ------------------------------------------------------------------ job vs job
  function jobLabel(j) {
    const t = j.finished ? new Date(j.finished * 1000).toLocaleTimeString() : "";
    return `${j.template}: ${j.experiments.join(", ") || "solve + checks"} · ${t} · ${j.id.slice(-6)}`;
  }
  function renderCompareChoices() {
    const sel = $("#compare-with");
    const cur = sel.value;
    sel.textContent = "";
    const me = S.shown && S.shown.jobId;
    const others = (S.queueJobs || []).filter((j) => j.state === "done" && j.id !== me);
    if (!others.length) sel.append(el("option", { value: "", text: "no other finished job yet" }));
    for (const j of others) sel.append(el("option", { value: j.id, text: jobLabel(j) }));
    if (others.some((j) => j.id === cur)) sel.value = cur;
    sel.disabled = !others.length;
    $("#compare-go").disabled = !others.length || !me;
  }

  async function compareWith() {
    const other = $("#compare-with").value;
    if (!S.shown || !other) return;
    const box = $("#compare-block");
    box.hidden = false;
    box.textContent = "comparing…";
    const r = await api(`/api/jobs/${S.shown.jobId}/compare/${other}`);
    if (!r.ok) { box.textContent = ""; box.append(el("div", { class: "msg error" }, el("span", { text: r.error.message }), el("span", { class: "hint", text: r.error.hint || "" }))); return; }
    S.lastCompare = r.result;
    renderCompare(r.result);
  }

  function relText(p) { return typeof p === "number" ? (p > 0 ? "+" : "") + (Math.abs(p) >= 100 ? p.toFixed(0) : p.toFixed(1)) + " %" : ""; }

  function renderCompare(c) {
    const box = $("#compare-block");
    box.textContent = "";
    box.hidden = false;
    box.append(el("div", { class: "chdr" }, el("strong", { class: "small", text: `This job (B) vs ${c.a.id} (A)` }),
      badge(c.verdict, "verdict of the differences: the weaker of the two jobs' model health")));
    if (!c.same_template) box.append(el("p", { class: "small muted", text: `Different templates: A ${c.a.template}, B ${c.b.template}.` }));
    // parameters
    if (c.params.length) {
      const t = el("table", { class: "numbers" }, el("caption", { class: "sr", text: "Parameters that differ" }),
        el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Parameter" }), el("th", { scope: "col", class: "num", text: "A" }),
          el("th", { scope: "col", class: "num", text: "B" }), el("th", { scope: "col", text: "Unit" }))));
      const tb = el("tbody");
      for (const p of c.params) tb.append(el("tr", {}, el("td", { class: "mono", text: p.name }), el("td", { class: "num", text: showValue(p.a) }),
        el("td", { class: "num", text: showValue(p.b) }), el("td", { class: "unitc", text: p.unit === "-" || p.unit === "1" ? "" : p.unit })));
      t.append(tb);
      box.append(el("div", { class: "h2", text: "Parameters that differ" }), t);
    } else box.append(el("p", { class: "small muted", text: "Same parameters." }));
    // headline deltas, each with the verdict of the difference
    const t = el("table", { class: "numbers" }, el("caption", { class: "sr", text: "Headline numbers, B against A" }),
      el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Quantity" }), el("th", { scope: "col", class: "num", text: "A" }),
        el("th", { scope: "col", class: "num", text: "B" }), el("th", { scope: "col", class: "num", text: "B − A" }), el("th", { scope: "col", text: "Checks" }))));
    const tb = el("tbody");
    for (const h of c.headline) {
      const vb = h.verdict ? badge(h.verdict, `difference of a ${h.verdict_a || "n/a"} and a ${h.verdict_b || "n/a"} number: the weaker verdict`)
        : el("span", { class: "badge NA", text: "N/A", title: "only in one job" });
      tb.append(el("tr", {}, el("td", {}, h.label, el("span", { class: "src", text: (h.source || "").replace(/_/g, " ") + (h.unit && h.unit !== "1" ? ` · ${h.unit}` : "") })),
        el("td", { class: "num", text: fmt(h.a) }), el("td", { class: "num", text: fmt(h.b) }),
        el("td", { class: "num" }, signed(h.diff), h.rel_pct !== null && h.rel_pct !== undefined ? el("span", { class: "src", text: relText(h.rel_pct) }) : null),
        el("td", {}, vb)));
    }
    t.append(tb);
    box.append(el("div", { class: "h2", text: "Headline numbers" }), t);
    // experiments with overlaid curves
    for (const e of c.experiments) {
      box.append(el("div", { class: "h2" }, e.title + " ", badge(e.verdict, `A ${e.verdict_a}, B ${e.verdict_b}: the weaker verdict`)));
      if (e.curve) {
        const svg = sv("svg", { class: "cmp", role: "img", "aria-label": `${e.title}: A solid, B dashed` });
        box.append(svg);
        drawLines(svg, [{ pts: e.curve.a }, { pts: e.curve.b, cls: "b" }], e.curve.xlabel, e.curve.ylabel);
        box.append(el("div", { class: "small muted" }, el("span", { class: "key" }, el("i"), `A ${c.a.id.slice(-6)}`),
          el("span", { class: "key" }, el("i", { class: "b" }), `B ${c.b.id.slice(-6)} (this job)`)));
      }
      const diffs = e.summary.filter((s) => s.differs);
      box.append(el("p", { class: "small muted", text: `${e.n_differences} value${e.n_differences === 1 ? "" : "s"} differ by more than ${Math.round(e.rtol * 100)} % (summary values and curve columns)` }));
      if (diffs.length) {
        const d = el("details", {}, el("summary", { class: "small", text: `Summary values that differ (${diffs.length})` }));
        const tt = el("table", { class: "numbers" });
        const b2 = el("tbody");
        for (const s of diffs.slice(0, 60)) b2.append(el("tr", {}, el("td", { class: "mono small", text: s.key }), el("td", { class: "num", text: fmt(s.a) }),
          el("td", { class: "num", text: fmt(s.b) }), el("td", { class: "num", text: relText(s.a ? (s.b - s.a) / Math.abs(s.a) * 100 : null) })));
        tt.append(b2);
        d.append(tt);
        box.append(d);
      }
    }
    if (c.only_a.length || c.only_b.length) box.append(el("p", { class: "small muted", text: `Not compared: ${[...c.only_a.map((o) => o + " (A only)"), ...c.only_b.map((o) => o + " (B only)")].join(", ")}.` }));
    if (c.doubts.length) {
      const d = el("details", { open: c.verdict !== "PASS" ? true : null }, el("summary", { class: "small", text: `Doubts (${c.doubts.length})` }));
      const ul = el("ul", { class: "doubts" });
      for (const x of c.doubts) ul.append(el("li", { text: x }));
      d.append(ul);
      box.append(d);
    }
  }

  // ------------------------------------------------------------------ parameters a job ran with
  function showValue(v) {
    if (v === null || v === undefined) return "auto";
    if (typeof v === "boolean") return v ? "yes" : "no";
    return typeof v === "number" ? fmt(v) : String(v);
  }

  function renderUsed(jobId, res) {
    const used = res.params_used || [];
    const changed = used.filter((p) => p.changed);
    $("#used-summary").textContent = `Parameters used: ${res.template}, ` +
      (changed.length ? `${changed.length} changed from default (${changed.map((p) => p.name).join(", ")})` : "all defaults");
    const tb = $("#used tbody");
    tb.textContent = "";
    for (const p of used) {
      const tr = el("tr", { class: p.changed ? "changed" : "", title: p.changed ? `default ${showValue(p.default)}` : "default" },
        el("td", {}, p.name, p.changed ? el("span", { class: "src", text: `default ${showValue(p.default)}` }) : null),
        el("td", { class: "num", text: showValue(p.value) }), el("td", { class: "unitc", text: p.unit === "-" || p.unit === "1" ? "" : p.unit }));
      tb.append(tr);
    }
    const exps = Object.entries(res.experiments || {});
    $("#used-exps").textContent = exps.length ? "Experiments: " + exps.map(([k, x]) =>
      `${k.replace(/_/g, " ")} (${Object.entries(x.options || {}).map(([n, v]) => `${n} ${showValue(v)}`).join(", ") || "no options"})`).join("; ") : "";
    $("#load-note").textContent = "";
    $("#load-params").onclick = () => loadParams(res);
    // open by default when something was changed, so the highlighted values are seen next to the numbers
    $("#used-block").open = changed.length > 0;
  }

  async function loadParams(res) {
    const note = $("#load-note");
    if (!S.catalogue) return;
    if (S.tpl !== res.template) {
      const sel = $("#template");
      sel.value = res.template;
      if (sel.value !== res.template) { note.textContent = `template ${res.template} is not in this Studio`; return; }
      await selectTemplate(res.template);
    }
    for (const p of S.schema.parameters) {
      const v = res.params && p.name in res.params ? res.params[p.name] : p.default;
      const input = document.getElementById("p-" + p.name);
      if (!input) continue;
      setInput(p, input, v);
      S.values[p.name] = v;
      delete S.errors[p.name];
      fieldError(p.name, null);
      input.closest(".prow").classList.toggle("changed", JSON.stringify(v) !== JSON.stringify(p.default));
    }
    // the experiments and their options, too
    for (const key of Object.keys(S.offerSel)) if (key.startsWith(res.template + ":")) S.offerSel[key] = false;
    for (const [k, x] of Object.entries(res.experiments || {})) {
      S.offerSel[res.template + ":" + k] = true;
      S.offerOpts[res.template + ":" + k] = { ...(x.options || {}) };
    }
    showMsg($("#form-error"), null);
    updateFormState();
    note.textContent = "loaded: the preview updates";
    schedule(0);
  }

  function dotTab(view) {
    const t = document.getElementById("tab-" + view);
    if (t && !t.querySelector(".dot") && S.view !== view) t.append(el("span", { class: "dot", "aria-hidden": "true" }));
  }

  async function copy(text, btn) {
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
      const ta = el("textarea", {}); ta.value = text; document.body.append(ta); ta.select();
      try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
      ta.remove();
    }
    const old = btn.textContent;
    btn.textContent = ok ? "Copied" : "Copy failed";
    setTimeout(() => { btn.textContent = old; }, 1400);
  }

  // ------------------------------------------------------------------ lightbox (click to zoom)
  function openLightbox(img, title) {
    const dlg = $("#lightbox");
    const big = $("#lb-img");
    big.dataset.job = img.dataset.job || "";
    big.dataset.rel = img.dataset.rel || "";
    big.dataset.dark = img.dataset.dark || "";
    if (big.dataset.rel) themeImage(big); else big.src = img.src;
    big.alt = img.alt;
    big.classList.toggle("light-only", img.classList.contains("light-only"));
    $("#lb-title").textContent = title || img.alt;
    lbZoom("fit");
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    $("#lb-close").focus();
  }
  function lbZoom(mode) {
    const body = $("#lb-body"), big = $("#lb-img");
    body.classList.toggle("fit", mode === "fit");
    const nw = big.naturalWidth || 0;
    big.style.width = mode === "fit" || !nw ? "" : (mode === "2x" ? nw * 2 : nw) + "px";
    big.style.maxWidth = mode === "fit" ? "" : "none";
    for (const [id, m] of [["#lb-fit", "fit"], ["#lb-1x", "1x"], ["#lb-2x", "2x"]]) $(id).setAttribute("aria-pressed", m === mode ? "true" : "false");
  }
  function wireLightbox() {
    const dlg = $("#lightbox");
    $("#lb-close").addEventListener("click", () => dlg.close());
    $("#lb-fit").addEventListener("click", () => lbZoom("fit"));
    $("#lb-1x").addEventListener("click", () => lbZoom("1x"));
    $("#lb-2x").addEventListener("click", () => lbZoom("2x"));
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });     // backdrop
    $("#lb-img").addEventListener("dblclick", () => lbZoom($("#lb-body").classList.contains("fit") ? "1x" : "fit"));
    $("#field-zoom").addEventListener("click", () => openLightbox($("#field-img"), "|B| field map"));
    $("#anim-zoom").addEventListener("click", () => openLightbox($("#anim-img"), "Rotation animation"));
  }

  // ------------------------------------------------------------------ views
  function showView(name) {
    S.view = name;
    document.querySelectorAll(".tabs [role=tab]").forEach((t) => {
      const on = t.dataset.view === name;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on) { const d = t.querySelector(".dot"); if (d) d.remove(); }
    });
    document.querySelectorAll(".view").forEach((v) => { v.hidden = v.id !== "view-" + name; });
    if (name === "live") drawChart();
    if (name === "geometry") updateGeoOverlays();
  }
  function wireTabs() {
    const tabs = Array.from(document.querySelectorAll(".tabs [role=tab]"));
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => { S.autoField = false; showView(t.dataset.view); });
      t.addEventListener("keydown", (e) => {
        let j = null;
        if (e.key === "ArrowRight") j = (i + 1) % tabs.length;
        else if (e.key === "ArrowLeft") j = (i - 1 + tabs.length) % tabs.length;
        if (j !== null) { e.preventDefault(); S.autoField = false; tabs[j].focus(); showView(tabs[j].dataset.view); }
      });
    });
    showView("geometry");
  }

  // ------------------------------------------------------------------ start
  function themeLabel() {
    const c = window.femmTheme ? window.femmTheme.choice() : "system";
    $("#theme").textContent = "theme: " + c + (c === "system" ? ` (${theme()})` : "");
  }
  function wireTheme() {
    themeLabel();
    $("#theme").addEventListener("click", () => {
      if (!window.femmTheme) return;
      const c = window.femmTheme.choice();
      window.femmTheme.set(c === "system" ? "light" : c === "light" ? "dark" : "system");
    });
    document.addEventListener("femm-theme", () => { themeLabel(); rethemeImages(); });
  }

  function wireDescriptions() {
    const cb = $("#show-desc");
    cb.checked = lstore(true, "femmStudioDescs") === "1";
    const apply = () => { $("#params").classList.toggle("descs", cb.checked); lstore(false, "femmStudioDescs", cb.checked ? "1" : "0"); };
    cb.addEventListener("change", apply);
    apply();
  }

  async function start() {
    wireTheme();
    S.token = readToken();
    wirePanes();
    wireTabs();
    wireGeometry();
    wireLightbox();
    wireDescriptions();
    $("#reset-all").addEventListener("click", resetAll);
    $("#run").addEventListener("click", run);
    $("#compare-go").addEventListener("click", compareWith);
    $("#params").addEventListener("submit", (e) => e.preventDefault());
    // Ctrl+Enter / Cmd+Enter runs when the form is valid (the Run button's own checks)
    document.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        if ($("#lightbox").open) return;
        e.preventDefault();
        run();
      }
    });
    window.addEventListener("resize", () => { if (S.view === "live") drawChart(); });
    if (!(await loadStatus())) return;
    await loadTemplates();
  }
  start();
})();
