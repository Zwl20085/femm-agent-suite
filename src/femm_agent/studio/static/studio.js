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
  const CLASS_TITLES = { steel: "steel", magnet: "magnet", copper: "copper", air: "air", nomesh: "no mesh" };

  const S = {
    token: "", status: null, catalogue: null, tpl: null, schema: null, values: {}, errors: {},
    preview: null, previewSeq: 0, validateTimer: null, offerSel: {}, offerOpts: {},
    job: null, es: null, stages: [], stageState: {}, chart: null, view: null, follow: null, queueTimer: null,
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
  function sv(tag, attrs) {
    const e = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) e.setAttribute(k, v);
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
  function bytes(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : n > 1024 ? Math.round(n / 1024) + " kB" : n + " B"; }
  function badge(word) {
    const w = word === "PASS" || word === "FAIL" || word === "CHECK" ? word : "NA";
    return el("span", { class: "badge " + w, title: verdictTitle(w), text: w === "NA" ? "N/A" : w });
  }
  function verdictTitle(w) {
    return { PASS: "every applicable check passed", CHECK: "inconclusive: some checks not applicable or not run",
      FAIL: "a check failed: do not use this number before finding why", NA: "not applicable" }[w];
  }
  function setHidden(node, hidden) { node.hidden = !!hidden; }
  function store(get, key, val) {
    try { return get ? sessionStorage.getItem(key) : sessionStorage.setItem(key, val); } catch (e) { return null; }
  }
  function readToken() {
    const m = location.hash.match(/token=([A-Za-z0-9_\-]+)/);
    if (m) {
      store(false, "femmStudioToken", m[1]);
      try { history.replaceState(null, "", location.pathname); } catch (e) { /* ignore */ }
      return m[1];
    }
    return store(true, "femmStudioToken") || "";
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
    const last = store(true, "femmStudioTemplate");
    const names = r.result.families.flatMap((f) => f.templates.map((t) => t.name));
    sel.value = names.includes(last) ? last : names.includes("ipm") ? "ipm" : names[0];
    sel.addEventListener("change", () => selectTemplate(sel.value));
    await selectTemplate(sel.value);
  }

  async function selectTemplate(name) {
    store(false, "femmStudioTemplate", name);
    const r = await api("/api/templates/" + encodeURIComponent(name));
    if (!r.ok) { showMsg($("#form-error"), r.error); return; }
    S.tpl = name;
    S.schema = r.result;
    S.values = {};
    S.errors = {};
    for (const p of S.schema.parameters) S.values[p.name] = p.default;
    $("#template-desc").textContent = S.schema.description;
    $("#template-units").textContent = "lengths in " + S.schema.units;
    buildForm();
    S.preview = null;
    renderOffers([]);
    schedule(0);
  }

  function prettyGroup(g) { return GROUP_TITLES[g] || g; }

  function buildForm() {
    const form = $("#params");
    form.textContent = "";
    for (const g of S.schema.groups) {
      const fs = el("fieldset", {}, el("legend", { text: prettyGroup(g) }));
      for (const p of S.schema.parameters.filter((q) => q.group === g)) fs.append(paramRow(p));
      form.append(fs);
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
    const desc = el("div", { class: "pdesc", id: id + "-desc",
      text: p.description + (rangeText(p) ? ` [${rangeText(p)}]` : "") + (p.nullable ? " (empty = auto)" : "") });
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
    row.append(el("label", { for: id, text: p.name }), cell, el("span", { class: "unit", text: p.unit === "-" ? "" : p.unit }),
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

  function updateFormState() {
    const n = Object.keys(S.errors).length;
    const changed = S.schema ? S.schema.parameters.filter((p) => JSON.stringify(S.values[p.name]) !== JSON.stringify(p.default)).length : 0;
    $("#form-state").textContent = n ? `${n} field${n > 1 ? "s" : ""} to fix` : changed ? `${changed} changed from default` : "all defaults";
    updateRunButton();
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
      renderOffers([]);
      if (r.doctor) { renderDoctor(r.doctor); geoOverlay(doctorBox()); }
      else geoOverlay(el("div", { class: "box" }, el("strong", { text: r.error.message }), el("p", { class: "muted", text: r.error.hint || "" })));
      geoState("preview failed");
      updateRunButton();
      return;
    }
    S.preview = r.result;
    drawGeometry(r.result.geometry, S.lastTpl !== tpl);
    S.lastTpl = tpl;
    renderOffers(r.result.offers);
    const ms = Math.round(performance.now() - t0);
    geoState(r.result.cached ? `preview (cached, ${ms} ms)` : `preview built in ${ms} ms`);
    updateRunButton();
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
  const G = { box: null, vb: null, drag: null, phases: {} };

  function phaseIndex(c) {
    if (!(c in G.phases)) G.phases[c] = Object.keys(G.phases).length;
    return G.phases[c] % 5;
  }

  function pathOf(pts) {
    let d = "";
    for (let i = 0; i < pts.length; i++) d += (i ? "L" : "M") + pts[i][0] + " " + (-pts[i][1]);
    return d;
  }

  function drawGeometry(g, refit) {
    const svg = $("#geo");
    svg.textContent = "";
    geoOverlay(null);
    G.phases = {};
    for (const c of g.circuits || []) phaseIndex(c);
    const bb = g.bbox || { xmin: -1, xmax: 1, ymin: -1, ymax: 1 };
    const w = bb.xmax - bb.xmin || 1;
    const h = bb.ymax - bb.ymin || 1;
    const pad = 0.04 * Math.max(w, h);
    G.box = { x: bb.xmin - pad, y: -bb.ymax - pad, w: w + 2 * pad, h: h + 2 * pad };
    if (refit || !G.vb) G.vb = { ...G.box };
    applyView();
    const scene = sv("g", { id: "scene" });
    const present = new Set();
    for (const f of g.faces) {
      let cls = "face ";
      if (f.class === "copper" && f.circuit) { cls += "c-copper ph-" + phaseIndex(f.circuit); present.add("ph:" + f.circuit); }
      else if (f.class) { cls += "c-" + f.class; present.add(f.class); }
      else cls += "c-none";
      if (f.turns !== null && f.turns < 0) cls += " neg";
      const p = sv("path", { d: pathOf(f.pts) + "Z", class: cls, "fill-rule": "evenodd" });
      p.addEventListener("pointerenter", () => {
        $("#geo-info").textContent = f.material ? `${f.material} (${CLASS_TITLES[f.class] || f.class})` +
          (f.circuit ? `, circuit ${f.circuit}, ${f.turns > 0 ? "+" : ""}${f.turns} turns` : "") : "region without its own label";
      });
      scene.append(p);
    }
    for (const b of g.boundaries) {
      present.add("bdry");
      scene.append(sv("path", { d: pathOf(b.pts), class: "bdry" }, null));
    }
    const span = Math.max(w, h);
    for (const lab of g.labels) {
      if (lab.class === "magnet" && typeof lab.magdir === "number") {
        const L = span * 0.028;
        const t = (lab.magdir * Math.PI) / 180;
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
    svg.setAttribute("aria-label", `Geometry of ${S.tpl}: ${g.counts.faces} regions, ${g.counts.labels} block labels`);
  }

  function renderLegend(present, g) {
    const lg = $("#legend");
    lg.textContent = "";
    for (const c of ["steel", "magnet", "air", "nomesh"]) if (present.has(c)) lg.append(el("span", {}, el("i", { class: "sw c-" + c }), CLASS_TITLES[c]));
    for (const c of Object.keys(G.phases)) if (present.has("ph:" + c)) lg.append(el("span", {}, el("i", { class: "sw ph-" + phaseIndex(c) }), "phase " + c));
    if (present.has("copper")) lg.append(el("span", {}, el("i", { class: "sw c-copper" }), "conductor"));
    if (present.has("bdry")) lg.append(el("span", {}, el("i", { class: "sw bdry" }), "boundary condition"));
    lg.append(el("span", { class: "muted", text: `→ magnetisation, ⊙ +turns, ⊗ −turns · ${g.counts.labels} labels, ${g.counts.faces} regions, units ${g.units}` }));
  }

  function applyView() {
    const v = G.vb;
    $("#geo").setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
  }

  function svgPoint(evt) {
    const svg = $("#geo");
    const pt = svg.createSVGPoint();
    pt.x = evt.clientX; pt.y = evt.clientY;
    const m = svg.getScreenCTM();
    return m ? pt.matrixTransform(m.inverse()) : { x: G.vb.x + G.vb.w / 2, y: G.vb.y + G.vb.h / 2 };
  }

  function zoomAt(f, cx, cy) {
    if (!G.vb) return;
    const v = G.vb;
    const nx = cx - (cx - v.x) * f, ny = cy - (cy - v.y) * f;
    const nw = v.w * f, nh = v.h * f;
    if (nw > G.box.w * 20 || nw < G.box.w / 400) return;
    G.vb = { x: nx, y: ny, w: nw, h: nh };
    applyView();
  }
  function zoomCentre(f) { if (G.vb) zoomAt(f, G.vb.x + G.vb.w / 2, G.vb.y + G.vb.h / 2); }
  function fit() { if (G.box) { G.vb = { ...G.box }; applyView(); } }
  function pan(dx, dy) { if (G.vb) { G.vb.x += dx * G.vb.w; G.vb.y += dy * G.vb.h; applyView(); } }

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
      if (!G.drag) return;
      const d = G.drag;
      const scale = Math.max(d.vb.w / d.w, d.vb.h / d.h);
      G.vb = { ...d.vb, x: d.vb.x - (e.clientX - d.x) * scale, y: d.vb.y - (e.clientY - d.y) * scale };
      applyView();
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
  }

  // ------------------------------------------------------------------ experiments offered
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
          input.addEventListener("input", () => {
            const v = Number(input.value);
            const bad = input.value.trim() === "" || !Number.isFinite(v) || (op.type === "int" && !Number.isInteger(v)) ||
              (op.min !== undefined && v < op.min) || (op.max !== undefined && v > op.max);
            input.setAttribute("aria-invalid", bad ? "true" : "false");
            input.title = bad ? `${op.label}: ${op.min} to ${op.max} ${op.unit}` : "";
            if (!bad) S.offerOpts[key][op.name] = v; else delete S.offerOpts[key][op.name];
            updateRunButton();
          });
        }
        const hintId = op.hint ? id + "-hint" : null;
        if (hintId) input.setAttribute("aria-describedby", hintId);
        opts.append(el("div", { class: "opt" }, el("label", { for: id, text: op.label }), input, el("span", { class: "unit", text: op.unit === "-" || op.unit === "1" ? "" : op.unit })));
        if (op.hint) opts.append(el("div", { class: "ohint small muted", id: hintId, text: `${op.label}: ${op.hint}` }));
      }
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
    note.textContent = why || `${n} experiment${n === 1 ? "" : "s"} + health check + field map`;
  }

  // ------------------------------------------------------------------ jobs
  async function run() {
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
    follow(r.result.job.id, true);
  }

  function follow(jobId, switchView) {
    if (S.es) { S.es.close(); S.es = null; }
    S.follow = jobId;
    S.stages = [];
    S.stageState = {};
    S.chart = null;
    $("#live").hidden = false;
    $("#live-empty").hidden = true;
    $("#live-title").textContent = "Job " + jobId;
    $("#live-sub").textContent = "connecting…";
    $("#stages").textContent = "";
    $("#log").textContent = "";
    $("#chart").textContent = "";
    $("#chart-title").textContent = "";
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
      if (S.chart && S.chart.offer === ev.offer && ev.values) {
        const x = ev.values[S.chart.x], y = ev.values[S.chart.y];
        if (typeof x === "number" && typeof y === "number") { S.chart.pts.push([x, y]); drawChart(); }
      }
    } else if (ev.type === "health") {
      logLine(`health check: ${ev.verdict} (${ev.summary.passed} passed, ${ev.summary.failed} failed, ${ev.summary.not_applicable} n/a)`);
    } else if (ev.type === "experiment_done") {
      S.stageState[ev.offer] = "ok";
      renderStages();
      logLine(`${ev.offer}: done, checks ${ev.verdict}`);
    } else if (ev.type === "experiment_error") {
      S.stageState[ev.offer] = "err";
      renderStages();
      logLine(`${ev.offer}: ${ev.message}`);
    } else if (ev.type === "log") {
      logLine(ev.message);
    } else if (ev.type === "done") {
      for (const s of S.stages) if (S.stageState[s] === "running") S.stageState[s] = ev.state === "done" ? "ok" : "err";
      renderStages();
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
    clearTimeout(S.queueTimer);
    if (active.length) S.queueTimer = setTimeout(refreshQueue, 2000);
  }

  // ------------------------------------------------------------------ live chart
  function startChart(offer) {
    S.chart = { title: offer.title, offer: offer.id, x: offer.chart.x, y: offer.chart.y, xlabel: offer.chart.xlabel, ylabel: offer.chart.ylabel, pts: [] };
    $("#chart-title").textContent = offer.title + " (live)";
    drawChart();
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

  function drawChart() {
    const svg = $("#chart");
    const c = S.chart;
    svg.textContent = "";
    if (!c) return;
    const W = svg.clientWidth || 600, H = svg.clientHeight || 260;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const m = { l: 74, r: 14, t: 10, b: 38 };
    const xs = c.pts.map((p) => p[0]), ys = c.pts.map((p) => p[1]);
    const xt = niceTicks(xs.length ? Math.min(...xs) : 0, xs.length ? Math.max(...xs) : 1, 6);
    const yt = niceTicks(ys.length ? Math.min(...ys) : -1, ys.length ? Math.max(...ys) : 1, 5);
    const X = (v) => m.l + ((v - xt.lo) / (xt.hi - xt.lo)) * (W - m.l - m.r);
    const Y = (v) => H - m.b - ((v - yt.lo) / (yt.hi - yt.lo)) * (H - m.t - m.b);
    for (const v of yt.ticks) {
      svg.append(sv("line", { class: "grid", x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }));
      const t = sv("text", { class: "tick", x: m.l - 6, y: Y(v) + 3, "text-anchor": "end" }); t.textContent = tickFmt(v); svg.append(t);
    }
    for (const v of xt.ticks) {
      const t = sv("text", { class: "tick", x: X(v), y: H - m.b + 14, "text-anchor": "middle" }); t.textContent = tickFmt(v); svg.append(t);
    }
    svg.append(sv("line", { class: "axis", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    svg.append(sv("line", { class: "axis", x1: m.l, x2: m.l, y1: m.t, y2: H - m.b }));
    const xl = sv("text", { class: "alabel", x: (m.l + W - m.r) / 2, y: H - 6, "text-anchor": "middle" }); xl.textContent = c.xlabel; svg.append(xl);
    const yl = sv("text", { class: "alabel", x: 12, y: (m.t + H - m.b) / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${(m.t + H - m.b) / 2})` }); yl.textContent = c.ylabel; svg.append(yl);
    if (!c.pts.length) return;
    svg.append(sv("polyline", { class: "series", points: c.pts.map((p) => `${X(p[0])},${Y(p[1])}`).join(" ") }));
    c.pts.forEach((p, i) => svg.append(sv("circle", { class: "pt" + (i === c.pts.length - 1 ? " last" : ""), cx: X(p[0]), cy: Y(p[1]), r: i === c.pts.length - 1 ? 4 : 2.5 })));
  }

  // ------------------------------------------------------------------ results
  async function loadResult(jobId) {
    const r = await api("/api/jobs/" + jobId);
    if (!r.ok || jobId !== S.follow) return;
    const res = r.result.result;
    if (!res) return;
    renderResult(jobId, res);
  }

  function renderResult(jobId, res) {
    $("#results-empty").hidden = true;
    $("#results").hidden = false;
    const pane = $(".pane.right");
    pane.scrollTop = $("#results-panel").offsetTop - pane.offsetTop - 8;
    if (S.chart) $("#chart-title").textContent = S.chart.title + " (final)";
    const v = $("#verdict");
    v.className = "verdict " + res.verdict;
    v.textContent = "";
    const hs = res.health ? res.health.summary : null;
    v.append(badge(res.verdict), el("div", {}, el("strong", { text: `Model health ${res.verdict}` }),
      el("div", { class: "small muted", text: hs ? `${hs.passed} passed, ${hs.failed} failed, ${hs.not_applicable} not applicable · ${S.tpl === res.template ? "" : res.template + " · "}job ${jobId}` : "health check did not run" })));
    renderUsed(jobId, res);
    const tb = $("#headline tbody");
    tb.textContent = "";
    const fieldRow = res.field && typeof res.field.B_max_T === "number" ? [{ label: "|B| max (element)", value: res.field.B_max_T, unit: "T", verdict: res.verdict, source: "field map" }] : [];
    for (const h of [...res.headline, ...fieldRow]) {
      tb.append(el("tr", {}, el("td", {}, h.label, el("span", { class: "src", text: h.source.replace(/_/g, " ") + (h.footing ? `, ${h.footing}` : "") })),
        el("td", { class: "num", text: fmt(h.value) }), el("td", { class: "unitc", text: h.unit === "1" ? "" : h.unit }), el("td", {}, badge(h.verdict))));
    }
    if (!tb.children.length) tb.append(el("tr", {}, el("td", { colspan: "4", class: "muted", text: "no experiment numbers (health check and field map only)" })));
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
    // downloads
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
    if (res.field && res.field.png) {
      $("#field-img").src = fileUrl(jobId, res.field.png);
      $("#field-cap").textContent = `|B| per element, ${res.field.elements} elements, max ${fmt(res.field.B_max_T)} T (p99 ${fmt(res.field.B_p99_T)} T) · model health ${res.verdict}`;
      $("#field-fig").hidden = false; $("#field-empty").hidden = true;
      dotTab("field");
    }
    const anim = (res.experiments || {}).animation;
    if (anim && anim.files && anim.files.gif) {
      $("#anim-img").src = fileUrl(jobId, anim.files.gif);
      $("#anim-cap").textContent = `${anim.animation ? anim.animation.frames : ""} frames, fixed |B| scale 0-${anim.animation ? fmt(anim.animation.b_max_T) : "?"} T, fixed flux-line levels. A sequence of magnetostatic solutions, not a transient simulation.`;
      $("#anim-fig").hidden = false; $("#anim-empty").hidden = true;
      dotTab("animation");
    } else { $("#anim-fig").hidden = true; $("#anim-empty").hidden = false; }
    const plots = $("#plots");
    plots.textContent = "";
    for (const [k, x] of Object.entries(res.experiments || {})) {
      for (const [fk, path] of Object.entries(x.files || {})) {
        if (!fk.startsWith("png_") || !path.endsWith(".png")) continue;
        plots.append(el("figure", {}, el("img", { src: fileUrl(jobId, path), alt: `${k} ${fk.slice(4)} plot`, loading: "lazy" }),
          el("figcaption", { class: "small muted" }, `${k.replace(/_/g, " ")}: ${fk.slice(4)} `, badge(x.verdict))));
      }
    }
    $("#plots-empty").hidden = !!plots.children.length;
    if (plots.children.length) dotTab("plots");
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
  }
  function wireTabs() {
    const tabs = Array.from(document.querySelectorAll(".tabs [role=tab]"));
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => showView(t.dataset.view));
      t.addEventListener("keydown", (e) => {
        let j = null;
        if (e.key === "ArrowRight") j = (i + 1) % tabs.length;
        else if (e.key === "ArrowLeft") j = (i - 1 + tabs.length) % tabs.length;
        if (j !== null) { e.preventDefault(); tabs[j].focus(); showView(tabs[j].dataset.view); }
      });
    });
    showView("geometry");
  }

  // ------------------------------------------------------------------ start
  function applyTheme(t) {
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
    else delete document.documentElement.dataset.theme;
    $("#theme").textContent = "theme: " + (t || "system");
    try { if (t) localStorage.setItem("femmStudioTheme", t); else localStorage.removeItem("femmStudioTheme"); } catch (e) { /* ignore */ }
  }
  function wireTheme() {
    let t = null;
    try { t = localStorage.getItem("femmStudioTheme"); } catch (e) { t = null; }
    applyTheme(t);
    $("#theme").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme || null;
      applyTheme(cur === null ? "light" : cur === "light" ? "dark" : null);
    });
  }

  async function start() {
    wireTheme();
    S.token = readToken();
    wireTabs();
    wireGeometry();
    $("#reset-all").addEventListener("click", resetAll);
    $("#run").addEventListener("click", run);
    $("#params").addEventListener("submit", (e) => e.preventDefault());
    window.addEventListener("resize", () => { if (S.view === "live") drawChart(); });
    if (!(await loadStatus())) return;
    await loadTemplates();
  }
  start();
})();
