// One chart card of the Graphs workspace (DOM): its controls (x, y columns, kind, markers, external overlay) and
// its body (line chart, spectrum or map), drawn from the full table bundles of the selected job, of the compare job
// (dashed) and of a loaded CSV (dotted, labelled external).
//   mountCard(parent, cfg, env) -> { el, draw(), destroy() }
//   cfg = { id, src: "calc:<id>" | "ext:<id>", kind: "line" | "spectrum" | "map", x, ys: [], z, markers, ext: {id, x, ys} }
//   env = { store, result(), onRemove(id), onChange(cfg) }

import { el, fill } from "../dom.js";
import { loadTable, tablesOf, externalTable, tableColumn, columnLabel } from "../output/tabledata.js";
import { mountLineChart } from "./linechart.js";
import { drawSpectrum } from "./spectrum-view.js";
import { drawHeatmap } from "./heatmap-view.js";
import { mapRows } from "./heat.js";
import { seriesStyle } from "./palette.js";
import { periodOf, backendThd, MAP_CALCS } from "./defaults.js";

function opt(v, text, sel) { return el("option", { value: v, text, selected: sel ? true : null }); }

function yLabel(cols) {
  const units = [...new Set(cols.map((c) => c.unit || ""))];
  if (units.length === 1) return `${[...new Set(cols.map((c) => c.quantity || c.name))].join(", ")}${units[0] ? ` (${units[0]})` : ""}`;
  return cols.map((c) => columnLabel(c)).join(", ");
}

export function mountCard(parent, cfg0, env) {
  let cfg = { ...cfg0 };
  const title = el("div", { class: "card-title" });
  const ctrls = el("div", { class: "card-ctrls" });
  const body = el("div", { class: "card-body" });
  const msg = el("div", { class: "small muted card-msg" });
  const rm = el("button", { type: "button", class: "btn small ghost", text: "×", "aria-label": "Remove this chart", title: "Remove this chart" });
  rm.addEventListener("click", () => env.onRemove(cfg.id));
  const card = el("section", { class: "gcard" + (cfg.kind === "map" ? " wide" : "") }, el("div", { class: "card-head" }, title, rm), ctrls, body, msg);
  parent.append(card);
  let line = null, token = 0;

  function setCfg(patch) { cfg = { ...cfg, ...patch }; env.onChange(cfg); draw(); }

  async function source(src, jobId) {
    if (src.startsWith("ext:")) {
      const x = env.store.get().external.find((e) => `ext:${e.id}` === src);
      return x ? externalTable(x) : null;
    }
    return loadTable(jobId, src.slice(5));
  }

  function controls(t, ext) {
    const names = t.columns.map((c) => c.name);
    const xs = el("select", { "aria-label": "x column" }, ...names.map((n) => opt(n, n, n === cfg.x)));
    xs.addEventListener("change", () => setCfg({ x: xs.value }));
    const parts = [el("label", { class: "small" }, "x ", xs)];
    const calc = cfg.src.startsWith("calc:") ? cfg.src.slice(5) : null;
    if (cfg.kind === "map") {
      const yS = el("select", { "aria-label": "y column" }, ...names.map((n) => opt(n, n, n === cfg.y)));
      yS.addEventListener("change", () => setCfg({ y: yS.value }));
      const zS = el("select", { "aria-label": "colour column" }, ...names.filter((n) => n !== cfg.x && n !== cfg.y).map((n) => opt(n, n, n === cfg.z)));
      zS.addEventListener("change", () => setCfg({ z: zS.value }));
      parts.push(el("label", { class: "small" }, "y ", yS), el("label", { class: "small" }, "colour ", zS));
    } else {
      const box = el("span", { class: "ychecks" });
      for (const n of names) {
        if (n === cfg.x || t.columns[names.indexOf(n)].numeric === false) continue;
        const c = el("input", { type: "checkbox", checked: cfg.ys.includes(n) ? true : null, "aria-label": n });
        c.addEventListener("change", () => setCfg({ ys: c.checked ? [...cfg.ys, n] : cfg.ys.filter((y) => y !== n) }));
        box.append(el("label", { class: "small ychk" }, c, n));
      }
      parts.push(el("span", { class: "small" }, "y "), box);
      const kinds = [["line", "curves"]].concat(calc && periodOf(calc, env.result()) ? [["spectrum", "spectrum"]] : []);
      if (kinds.length > 1) {
        const k = el("select", { "aria-label": "chart kind" }, ...kinds.map(([v, t2]) => opt(v, t2, v === cfg.kind)));
        k.addEventListener("change", () => setCfg({ kind: k.value }));
        parts.push(k);
      }
      if (cfg.kind === "line") {
        const mk = el("input", { type: "checkbox", checked: cfg.markers ? true : null });
        mk.addEventListener("change", () => setCfg({ markers: mk.checked }));
        parts.push(el("label", { class: "small" }, mk, " mean / p-p / rms"));
        const exts = env.store.get().external;
        if (exts.length && cfg.src.startsWith("calc:")) {
          const es = el("select", { "aria-label": "external overlay" }, opt("", "no external overlay", !cfg.ext), ...exts.map((e) => opt(e.id, `overlay ${e.file}`, cfg.ext && cfg.ext.id === e.id)));
          es.addEventListener("change", () => {
            const e = exts.find((q) => q.id === es.value);
            const num = e ? e.parsed.columns.filter((c) => c.numeric).map((c) => c.name) : [];
            setCfg({ ext: e ? { id: e.id, x: num[0], ys: num.slice(1, 2) } : null });
          });
          parts.push(es);
          if (ext) {
            const en = ext.columns.filter((c) => c.numeric).map((c) => c.name);
            const ex = el("select", { "aria-label": "external x" }, ...en.map((n) => opt(n, `x: ${n}`, n === cfg.ext.x)));
            ex.addEventListener("change", () => setCfg({ ext: { ...cfg.ext, x: ex.value } }));
            const ey = el("select", { "aria-label": "external y" }, ...en.map((n) => opt(n, `y: ${n}`, cfg.ext.ys.includes(n))));
            ey.addEventListener("change", () => setCfg({ ext: { ...cfg.ext, ys: [ey.value] } }));
            parts.push(ex, ey);
          }
        }
      }
    }
    fill(ctrls, ...parts);
  }

  function series(t, ys, origin, offset, suffix) {
    const xi = t.columns.findIndex((c) => c.name === (origin === "external" ? cfg.ext.x : cfg.x));
    if (xi < 0) return [];
    const x = tableColumn(t, xi);
    return ys.map((name, k) => {
      const j = t.columns.findIndex((c) => c.name === name);
      if (j < 0) return null;
      const st = seriesStyle(offset + k, origin);
      return { id: `${origin}:${name}`, label: `${name}${suffix}`, unit: t.columns[j].unit || "", col: t.columns[j], x, y: tableColumn(t, j), ...st };
    }).filter(Boolean);
  }

  async function draw() {
    const my = ++token;
    const res = env.result();
    if (!res) return;
    msg.textContent = "loading…";
    let t, ext = null, b = null;
    try { t = await source(cfg.src, res.job); } catch (e) { msg.textContent = `could not load the table: ${e.message}`; return; }
    if (my !== token) return;
    if (!t) { msg.textContent = "the data set is gone (removed external CSV)"; return; }
    if (cfg.ext && cfg.kind === "line") {
      const e = env.store.get().external.find((q) => q.id === cfg.ext.id);
      ext = e ? externalTable(e) : null;
    }
    const cmpId = env.store.get().compareId;
    if (cmpId && cfg.src.startsWith("calc:") && cfg.kind === "line") {
      // only a table the compare job has (asking for one it lacks would be a 404)
      try { b = (await tablesOf(cmpId))[cfg.src.slice(5)] ? await loadTable(cmpId, cfg.src.slice(5)) : null; } catch (e) { b = null; }
      if (my !== token) return;
    }
    controls(t, ext);
    const calc = cfg.src.startsWith("calc:") ? cfg.src.slice(5) : null;
    const xcol = t.columns.find((c) => c.name === cfg.x) || {};
    title.textContent = `${t.title}${t.external ? "" : ` · ${t.rows} rows`}${t.synthetic ? " · SYNTHETIC" : ""}`;
    if (cfg.kind === "map") {
      line = null;
      const ix = t.columns.findIndex((c) => c.name === cfg.x), iy = t.columns.findIndex((c) => c.name === cfg.y), iz = t.columns.findIndex((c) => c.name === cfg.z);
      if (ix < 0 || iy < 0 || iz < 0) { msg.textContent = "pick x, y and colour columns"; return; }
      const zc = t.columns[iz];
      const spec = (calc && MAP_CALCS[calc]) || {};
      const m = mapRows(t, ix, iy, iz, spec);
      drawHeatmap(body, m.x, m.y, m.z, { xlabel: columnLabel(t.columns[ix]), ylabel: columnLabel(t.columns[iy]),
        zlabel: zc.quantity && zc.quantity !== zc.name ? `${zc.quantity}: ${zc.name}` : zc.name, zunit: zc.unit,
        envelope: !!spec.envelope, tags: m.tags, tagName: spec.tag, left: m.left });
      msg.textContent = b ? "the compare job's map is not overlaid (open it as the selected job)" : "";
      return;
    }
    if (cfg.kind === "spectrum") {
      line = null;
      const yname = cfg.ys[0];
      const ix = t.columns.findIndex((c) => c.name === cfg.x), iy = t.columns.findIndex((c) => c.name === yname);
      if (ix < 0 || iy < 0) { msg.textContent = "pick a y column"; return; }
      drawSpectrum(body, tableColumn(t, ix), tableColumn(t, iy), periodOf(calc, res), { label: yname, unit: t.columns[iy].unit,
        xunit: xcol.unit, backend: backendThd(calc, yname, res) });
      msg.textContent = `spectrum of ${yname} (the first ticked y column)`;
      return;
    }
    const s = series(t, cfg.ys, "job", 0, "");
    if (b) s.push(...series(b, cfg.ys, "compare", 0, ` (B ${cmpId.slice(-6)})`));
    if (ext && cfg.ext.ys.length) s.push(...series(ext, cfg.ext.ys, "external", cfg.ys.length, ` (${cfg.ext.id}, external)`));
    if (!line || !body.querySelector("svg.lchart") || body.querySelector("svg.spec, svg.heat")) { fill(body); line = mountLineChart(body); }
    line.draw({ series: s, xlabel: columnLabel(xcol), ylabel: yLabel(s.filter((q) => q.id.startsWith("job:")).map((q) => q.col)), markers: !!cfg.markers });
    msg.textContent = [b ? `dashed: job B ${cmpId}` : "", ext ? "dotted: external data from a file (not checked)" : ""].filter(Boolean).join(" · ");
  }

  return { el: card, draw, cfg: () => cfg, destroy() { card.remove(); } };
}
