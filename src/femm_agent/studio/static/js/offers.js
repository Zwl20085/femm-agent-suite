// Calculation options (pure): typed values, the minimum that follows another option, the hint text.
// optValue / dynMin / hintText; tests/test_studio.py runs these against the
// server's rule (offers.cogging_min_steps) under node.

/** Current value of option `name` of an offer: the typed value in `opts`, else its default. */
export function optValue(offer, opts, name) {
  if (opts && name in opts) return Number(opts[name]);
  const d = offer.options.find((x) => x.name === name);
  return d ? Number(d.default) : NaN;
}

/** The minimum of an option. op.min_rule makes it follow another option:
 *  max(floor, ceil(per x value - 1e-9) + plus), the rule the server enforces. */
export function dynMin(offer, opts, op) {
  const r = op.min_rule;
  if (!r) return op.min;
  const x = optValue(offer, opts, r.option);
  if (!Number.isFinite(x)) return op.min;
  return Math.max(r.floor, Math.ceil(r.per * x - 1e-9) + r.plus);
}

export function hintText(offer, opts, op, lo) {
  if (!op.min_rule) return `${op.label}: ${op.hint}`;
  const x = optValue(offer, opts, op.min_rule.option);
  return `${op.label}: at least ${lo} for ${op.min_rule.option} = ${x}; ${op.hint}`;
}

/** Is the raw text of a number option out of range? {bad, lo, value}. */
export function checkNumber(offer, opts, op, raw) {
  const lo = dynMin(offer, opts, op);
  const text = String(raw === undefined || raw === null ? "" : raw).trim();
  const v = Number(text);
  const bad = text === "" || !Number.isFinite(v) || (op.type === "int" && !Number.isInteger(v)) ||
    (lo !== undefined && lo !== null && v < lo) || (op.max !== undefined && op.max !== null && v > op.max);
  return { bad, lo, value: v };
}

/** Key of an offer's selection and typed options in the store. */
export function offerKey(template, id) {
  return `${template}:${id}`;
}

/** [{id, options}] of the selected offers of a preview. */
export function selectedExperiments(template, offers, sel, optsByKey) {
  return (offers || []).filter((o) => sel[offerKey(template, o.id)])
    .map((o) => ({ id: o.id, options: { ...(optsByKey[offerKey(template, o.id)] || {}) } }));
}
