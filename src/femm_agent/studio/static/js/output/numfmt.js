// Engineering number formatting for the sheet (pure). The shown text is rounded; the full-precision value is
// fullText (shortest round-trip form), used for the hover title and for copying.

const SUP = { "-": "⁻", 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶",
  7: "⁷", 8: "⁸", 9: "⁹" };

/** Exponent as superscript digits: -6 -> "⁻⁶". */
export function superscript(n) {
  return String(n).split("").map((c) => SUP[c] || c).join("");
}

/**
 * A number with `sig` significant digits (default 4): plain between 1e-3 and 1e6 (integers below 1e9 exactly),
 * otherwise in engineering form with an exponent that is a multiple of 3 ("12.35×10⁻⁶"). Text and booleans as
 * text, nothing as "".
 */
export function eng(v, sig) {
  const s = sig || 4;
  if (v === null || v === undefined) return "";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v !== "number") return String(v);
  if (Number.isNaN(v)) return "NaN";
  if (!Number.isFinite(v)) return v > 0 ? "∞" : "−∞";
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (Number.isInteger(v) && a < 1e9) return String(v).replace("-", "−");
  const r = Number(v.toPrecision(s));
  if (Math.abs(r) >= 1e-3 && Math.abs(r) < 1e6) return String(r).replace("-", "−");
  let e = Math.floor(Math.log10(Math.abs(r)) / 3) * 3;
  let m = v / Math.pow(10, e);
  if (Math.abs(Number(m.toPrecision(s))) >= 1000) { e += 3; m = v / Math.pow(10, e); }
  return `${String(Number(m.toPrecision(s))).replace("-", "−")}×10${superscript(e)}`;
}

/** The full-precision text of a value (what copy and the hover title give). */
export function fullText(v) {
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : String(v);
  return String(v);
}

/** Percent with sign and adaptive decimals: 1.234 -> "+1.23 %", -0.0004 -> "−0.0004 %". */
export function pctText(p) {
  if (typeof p !== "number" || !Number.isFinite(p)) return "";
  const a = Math.abs(p);
  const t = a >= 100 ? p.toFixed(0) : a >= 1 ? p.toFixed(2) : Number(p.toPrecision(2)).toString();
  return (p > 0 ? "+" : "") + t.replace("-", "−") + " %";
}
