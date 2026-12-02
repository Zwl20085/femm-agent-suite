// Graphs view: a chart workspace for the selected job instead of an image gallery.
//   mount(root, ctx) -> { setJob(result), refresh(), destroy() }      ctx: { store, openLightbox }
// While a job runs: its live curve (points from the event stream). Once it has finished: a grid of chart cards
// built from the full table bundles (graphs/card.js; sensible defaults per calculation from graphs/defaults.js),
// cards added from any calculation or loaded CSV, the compare job overlaid, and the backend's plot images in a
// collapsed section at the bottom.

import { el, fill, badge } from "../dom.js";
import { setImage } from "../images.js";
import { mountCard } from "./card.js";
import { mountLineChart } from "./linechart.js";
import { defaultCharts, periodOf } from "./defaults.js";
import { seriesStyle } from "./palette.js";

let cid = 0;

/** Default cards of a finished job: per calculation table its default charts (+ a spectrum card where a period is
 *  known), maps first wide. */
export function defaultCards(res) {
  const out = [];
  for (const [calc, t] of Object.entries((res && res.tables) || {})) {
    const names = (t.columns || []).map((c) => c.name);
    for (const d of defaultCharts(calc, names)) {
      if (d.kind === "map") out.push({ id: `c${++cid}`, src: `calc:${calc}`, kind: "map", x: d.x, y: d.y, z: d.z, ys: [] });
      else {
        out.push({ id: `c${++cid}`, src: `calc:${calc}`, kind: "line", x: d.x, ys: d.ys, markers: false, ext: null });
        if (d.spectrum && periodOf(calc, res)) out.push({ id: `c${++cid}`, src: `calc:${calc}`, kind: "spectrum", x: d.x, ys: [d.spectrum], ext: null });
      }
    }
  }
  return out;
}

export function mount(root, ctx) {
  const { store } = ctx;
  let res = null, cfgs = [], cards = [], pending = false, liveChart = null;
  const head = el("div", { class: "g-head" });
  const srcSel = el("select", { "aria-label": "Data for a new chart" });
  const add = el("button", { type: "button", class: "btn small", text: "Add chart" });
  const reset = el("button", { type: "button", class: "btn small ghost", text: "Default charts" });
  const cols = el("select", { "aria-label": "Charts per row" }, el("option", { value: "2", text: "2 per row" }),
    el("option", { value: "1", text: "1 per row" }), el("option", { value: "3", text: "3 per row" }));
  const live = el("section", { class: "gcard wide live-card" });
  const grid = el("div", { class: "g-grid cols-2" });
  const plots = el("div", { class: "plots" });
  const images = el("details", { class: "out-block g-images" }, el("summary", { class: "h2", text: "Backend plot images" }), plots);
  const empty = el("div", { class: "empty", text: "Curves appear here while a calculation runs and after the run." });
  root.append(empty, head, live, grid, images);
  fill(head, el("label", { class: "small" }, "New chart from ", srcSel), add, reset, el("span", { class: "grow" }), cols);

  add.addEventListener("click", () => {
    const v = srcSel.value;
    if (!v) return;
    const st = store.get();
    let names = [];
    if (v.startsWith("calc:")) names = ((res.tables[v.slice(5)] || {}).columns || []).map((c) => c.name);
    else { const x = st.external.find((e) => `ext:${e.id}` === v); names = x ? x.parsed.columns.filter((c) => c.numeric).map((c) => c.name) : []; }
    const d = v.startsWith("calc:") ? defaultCharts(v.slice(5), names)[0] : { kind: "line", x: names[0], ys: names.slice(1, 3) };
    if (!d) return;
    cfgs = [...cfgs, d.kind === "map" ? { id: `c${++cid}`, src: v, kind: "map", x: d.x, y: d.y, z: d.z, ys: [] }
      : { id: `c${++cid}`, src: v, kind: "line", x: d.x, ys: d.ys, markers: false, ext: null }];
    rebuild();
  });
  reset.addEventListener("click", () => { cfgs = defaultCards(res); rebuild(); });
  cols.addEventListener("change", () => { grid.className = `g-grid cols-${cols.value}`; redrawAll(); });

  const env = {
    store, result: () => res,
    onRemove(id) { cfgs = cfgs.filter((c) => c.id !== id); rebuild(); },
    onChange(cfg) { cfgs = cfgs.map((c) => (c.id === cfg.id ? cfg : c)); },
  };

  function sources(st) {
    const out = [];
    for (const [calc, t] of Object.entries((res && res.tables) || {})) out.push([`calc:${calc}`, `${t.title || calc} (${t.rows} rows)`]);
    for (const x of st.external) out.push([`ext:${x.id}`, `${x.file} (external CSV)`]);
    fill(srcSel, ...out.map(([v, t]) => el("option", { value: v, text: t })));
    add.disabled = !out.length;
  }

  function rebuild() {
    for (const c of cards) c.destroy();
    cards = cfgs.map((c) => mountCard(grid, c, env));
    redrawAll();
  }

  function redrawAll() { if (root.offsetParent !== null) for (const c of cards) c.draw(); }

  function renderLive(st) {
    const lv = st.selectedId ? st.live[st.selectedId] : null;
    const running = !!(lv && lv.state === "running");
    live.hidden = !running;
    if (!running) return;
    const c = lv.chartOrder.map((id) => lv.charts[id]).filter(Boolean).reverse().find((q) => q.state === "running" || q.pts.length) || null;
    if (!c) { fill(live, el("p", { class: "small muted", text: `${lv.label || lv.stage}…` })); liveChart = null; return; }
    if (!liveChart) { fill(live, el("div", { class: "card-head" }, el("div", { class: "card-title live-title" }))); const b = el("div", { class: "card-body" }); live.append(b); liveChart = mountLineChart(b); }
    live.querySelector(".live-title").textContent = `${c.title} · live (${c.pts.length} points from the event stream; the full table follows when the job ends)`;
    if (c.kind === "grid") { live.querySelector(".live-title").textContent += " · map: shown when the job ends"; return; }
    const x = Float64Array.from(c.pts.map((p) => p[0])), y = Float64Array.from(c.pts.map((p) => p[1]));
    liveChart.draw({ series: [{ id: c.y, label: c.y, unit: "", x, y, ...seriesStyle(0) }], xlabel: c.xlabel || c.x, ylabel: c.ylabel || c.y });
  }

  function renderPlots() {
    fill(plots);
    for (const [k, x] of Object.entries((res && res.experiments) || {})) {
      for (const [fk, path] of Object.entries(x.files || {})) {
        if (!fk.startsWith("png_") || !String(path).endsWith(".png")) continue;
        const t = `${k.replace(/_/g, " ")}: ${fk.slice(4)}`;
        const img = el("img", { alt: `${k} ${fk.slice(4)} plot`, loading: "lazy" });
        setImage(img, res.job, path, res.dark || {});
        const b = el("button", { type: "button", class: "zoomable", title: "Open larger", "aria-label": `Open the ${t} plot larger` }, img);
        b.addEventListener("click", () => ctx.openLightbox(img, t));
        plots.append(el("figure", {}, b, el("figcaption", { class: "small muted" }, t + " ", badge(x.verdict))));
      }
    }
    images.hidden = !plots.children.length;
  }

  function render() {
    pending = false;
    const st = store.get();
    renderLive(st);
    const has = !!res && Object.keys(res.tables || {}).length > 0;
    head.hidden = !res;
    grid.hidden = !res;
    empty.hidden = !!res || !live.hidden;
    if (res && !has && !cards.length) empty.hidden = false;
  }

  function schedule() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(render);
  }

  const offs = [
    store.subscribe(["live", "selectedId"], () => { if (root.offsetParent !== null) schedule(); }),
    store.subscribe(["external"], (st) => { sources(st); redrawAll(); }),     // cards offer the new CSV as an overlay
    store.subscribe(["compareId", "theme"], () => redrawAll()),
  ];
  let resizeTimer = 0, lastW = 0;
  const ro = window.ResizeObserver ? new ResizeObserver(() => {
    if (grid.clientWidth === lastW) return;            // only a width change redraws (heights are fixed in graphs.css)
    lastW = grid.clientWidth;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { schedule(); redrawAll(); }, 150);
  }) : null;
  if (ro) ro.observe(grid);
  return {
    setJob(r) {
      res = r;
      liveChart = null;
      sources(store.get());
      cfgs = r ? defaultCards(r) : [];
      rebuild();
      renderPlots();
      schedule();
    },
    refresh() { schedule(); redrawAll(); },
    destroy() { offs.forEach((o) => o()); if (ro) ro.disconnect(); root.textContent = ""; },
  };
}
