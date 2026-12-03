// Harmonic spectrum card body (DOM): bars of amplitude against harmonic order, THD, the comparison with the
// THD the backend reports, and the assumptions of graphs/fft.js stated under the chart.

import { el, sv, fill } from "../dom.js";
import { spectrum, SpectrumError } from "./fft.js";
import { ticks, scale, tickText } from "./axis.js";
import { eng } from "../output/numfmt.js";

const M = { l: 62, r: 12, t: 12, b: 38 };
const MAX_ORDER_SHOWN = 40;

/** Draw the spectrum of (x, y) with period `per` ({period, from}) into box. `backend`: {thd, from} or null. */
export function drawSpectrum(box, x, y, per, info) {
  const svg = sv("svg", { class: "lchart spec", role: "img", "aria-label": `harmonic spectrum of ${info.label}` });
  const facts = el("div", { class: "spec-facts small" });
  fill(box, svg, facts);
  if (!per) {
    facts.append(el("p", { class: "fail-text", text: "No spectrum: this job does not state the period of the waveform (cogging period, or the poles for one electrical period)." }));
    return null;
  }
  let s;
  try { s = spectrum(x, y, per.period); } catch (e) {
    if (!(e instanceof SpectrumError)) throw e;
    facts.append(el("p", { class: "fail-text", text: `No spectrum: ${e.message}` }));
    return null;
  }
  const W = svg.clientWidth || 640, H = svg.clientHeight || 260;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const bars = s.orders.filter((o) => o.order > 0 && o.order <= MAX_ORDER_SHOWN);
  const maxO = bars.length ? bars[bars.length - 1].order : 1;
  const yt = ticks(0, Math.max(...bars.map((o) => o.amplitude), 1e-30), 5, true);
  const X = scale(0, maxO + 1, M.l, W - M.r), Y = scale(0, yt.hi, H - M.b, M.t);
  for (const v of yt.ticks) {
    svg.append(sv("line", { class: "grid", x1: M.l, x2: W - M.r, y1: Y(v), y2: Y(v) }));
    svg.append(sv("text", { class: "tick", x: M.l - 6, y: Y(v) + 3, "text-anchor": "end" }, tickText(v)));
  }
  const bw = Math.max(1.5, Math.min(18, ((W - M.l - M.r) / (maxO + 1)) * (s.periods > 1 ? 0.35 : 0.7)));
  const xt = ticks(0, maxO, Math.max(3, Math.min(10, Math.floor(W / 70))));
  for (const v of xt.ticks) svg.append(sv("text", { class: "tick", x: X(v), y: H - M.b + 14, "text-anchor": "middle" }, tickText(v)));
  for (const o of bars) {
    const r = sv("rect", { class: "bar" + (Math.abs(o.order - 1) < 1e-12 ? " fund" : ""), x: X(o.order) - bw / 2, y: Y(o.amplitude),
      width: bw, height: Math.max(0, Y(0) - Y(o.amplitude)) });
    r.append(sv("title", {}, `order ${eng(o.order)}: ${eng(o.amplitude)} ${info.unit || ""} (phase ${o.phase.toFixed(1)} deg)`));
    svg.append(r);
  }
  svg.append(sv("line", { class: "axis", x1: M.l, x2: W - M.r, y1: Y(0), y2: Y(0) }));
  svg.append(sv("text", { class: "alabel", x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle" },
    `harmonic order (of the period ${eng(per.period)} ${info.xunit || ""})`));
  svg.append(sv("text", { class: "alabel", x: 13, y: (M.t + H - M.b) / 2, "text-anchor": "middle", transform: `rotate(-90 13 ${(M.t + H - M.b) / 2})` },
    `amplitude, peak${info.unit ? ` (${info.unit})` : ""}`));
  const u = info.unit || "";
  const lines = [s.thd !== null
    ? el("span", {}, el("strong", { text: `THD ${(100 * s.thd).toPrecision(4)} %` }), ` · fundamental ${eng(s.fundamental)} ${u} · mean ${eng(s.mean)} ${u}`)
    : el("span", {}, el("strong", { text: `order ${eng(s.dominant.order)} dominates: ${eng(s.dominant.amplitude)} ${u}` +
      (s.mean ? ` (${(100 * s.dominant.amplitude / Math.abs(s.mean)).toPrecision(3)} % of the mean)` : "") }),
      ` · mean ${eng(s.mean)} ${u} · no THD: the fundamental is not the largest component`)];
  if (info.backend && s.thd !== null) {
    const d = 100 * (s.thd - info.backend.thd);
    lines.push(el("span", { class: Math.abs(d) <= 1e-6 ? "pass-text" : "check-text",
      text: `backend THD ${(100 * info.backend.thd).toPrecision(6)} % (${info.backend.from}); this spectrum ${(100 * s.thd).toPrecision(6)} %, ` +
        `difference ${d.toExponential(1)} percentage points` }));
  }
  lines.push(el("span", { class: "muted", text: `Window: ${s.samples} uniform samples over ${s.periods} period${s.periods > 1 ? "s" : ""} of ` +
    `${eng(per.period)} ${info.xunit || ""} (period from ${per.from})${s.droppedEnd ? "; the last sample repeats the first and was dropped" : ""}. ` +
    "Peak amplitudes, single-sided, Nyquist bin halved; THD = sqrt(sum of orders > 1 squared) / order 1." +
    (s.periods > 1 ? ` Sub-harmonic content ${(100 * (s.subharmonic || 0)).toPrecision(3)} % of the fundamental.` : "") }));
  fill(facts, ...lines.map((l) => el("div", {}, l)));
  return s;
}
