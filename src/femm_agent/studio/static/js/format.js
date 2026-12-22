// Number and text formatters (pure: no DOM, no state). Shared by every panel and view.

/** Four significant digits; exponent outside [1e-3, 1e5); "n/a" for nothing or NaN. */
export function fmt(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "n/a";
  if (typeof v !== "number") return String(v);
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e5 || a < 1e-3) return v.toExponential(3).replace("e+", "e");
  return Number(v.toPrecision(4)).toString();
}

/** A count with thin-space thousands separators: 2000000 -> "2 000 000". */
export function count(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return "n/a";
  return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "\u2009");
}

export function signed(v) {
  return v === null || v === undefined ? "n/a" : (v > 0 ? "+" : "") + fmt(v);
}

export function bytes(n) {
  return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : n > 1024 ? Math.round(n / 1024) + " kB" : n + " B";
}

/** A parameter or option value as shown in tables: null is "auto", booleans yes / no. */
export function showValue(v) {
  if (v === null || v === undefined) return "auto";
  if (typeof v === "boolean") return v ? "yes" : "no";
  return typeof v === "number" ? fmt(v) : String(v);
}

export function relText(p) {
  return typeof p === "number" ? (p > 0 ? "+" : "") + (Math.abs(p) >= 100 ? p.toFixed(0) : p.toFixed(1)) + " %" : "";
}

/** A unit for display: the schema's "-" and "1" mean dimensionless and show as nothing. */
export function unitText(u) {
  return !u || u === "-" || u === "1" ? "" : u;
}

/** Seconds as "0.4 s", "12 s", "3 min 05 s", "1 h 02 min". */
export function duration(s) {
  if (typeof s !== "number" || !Number.isFinite(s) || s < 0) return "–";
  if (s < 9.95) return s.toFixed(1) + " s";
  const r = Math.round(s);                       // rounded first, so 119.6 s is "2 min 00 s", not "1 min 60 s"
  if (r < 60) return r + " s";
  if (r < 3600) return `${Math.floor(r / 60)} min ${String(r % 60).padStart(2, "0")} s`;
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

export function tickFmt(v) {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e4 || a < 1e-2) return v.toExponential(1).replace("e+", "e").replace(".0e", "e");
  return String(Number(v.toPrecision(3)));
}

/** Round axis ticks covering [lo, hi] with about n intervals. */
export function niceTicks(lo, hi, n) {
  if (!(hi > lo)) { const d = Math.abs(lo) * 0.1 || 1; lo -= d; hi += d; }
  const raw = (hi - lo) / n;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const t = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) t.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return { lo: Math.min(lo, t[0]), hi: Math.max(hi, t[t.length - 1]), ticks: t };
}

/** The largest 1, 2 or 5 x 10^k not above target (scale bars). */
export function niceLength(target) {
  const mag = Math.pow(10, Math.floor(Math.log10(target)));
  let best = mag;
  for (const m of [1, 2, 5]) if (m * mag <= target) best = m * mag;
  return best;
}

// Unit suffixes of the column names the backends use in progress values (`cogging_torque_Nm`, `emf_A_V`,
// `angle_deg`, ...). Longest suffix first. The unit is read from the NAME: the progress event carries no units.
const SUFFIX_UNITS = [
  ["_Nm", "N*m"], ["_Wb", "Wb"], ["_deg", "deg"], ["_pct", "%"], ["_rpm", "rpm"], ["_Hz", "Hz"], ["_mH", "mH"],
  ["_W", "W"], ["_J", "J"], ["_V", "V"], ["_A", "A"], ["_T", "T"], ["_H", "H"], ["_N", "N"], ["_s", "s"], ["_mm", "mm"],
];

/** {label, unit} of a progress value key: "cogging_torque_Nm" -> {label: "cogging torque", unit: "N*m"}. */
export function valueUnit(key) {
  const k = String(key);
  for (const [suf, unit] of SUFFIX_UNITS) {
    if (k.length > suf.length && k.endsWith(suf)) return { label: k.slice(0, -suf.length).replace(/_/g, " "), unit };
  }
  return { label: k.replace(/_/g, " "), unit: "" };
}

/** A progress value as text: numbers formatted, complex {re, im} as magnitude, null as n/a. */
export function valueText(v) {
  if (v && typeof v === "object" && typeof v.re === "number" && typeof v.im === "number") return fmt(Math.hypot(v.re, v.im));
  return fmt(v);
}

export function titleCase(s) {
  const t = String(s || "").replace(/_/g, " ");
  return t ? t[0].toUpperCase() + t.slice(1) : t;
}
