// Template parameters in the form (pure): parse one typed value, the changed set the page submits, where a
// server validation error belongs, and which form values differ from a finished job's.

export function rangeText(p) {
  const parts = [];
  if (p.min !== undefined && p.min !== null) parts.push((p.exclusive_min ? "> " : ">= ") + p.min);
  if (p.max !== undefined && p.max !== null) parts.push("<= " + p.max);
  return parts.join(", ");
}

/** {value} or {error: {message, hint}} for the raw input of a parameter (raw: text, or a bool for checkboxes). */
export function parseParam(p, raw) {
  if (p.type === "bool") return { value: !!raw };
  const text = String(raw === null || raw === undefined ? "" : raw).trim();
  const unit = p.unit === "-" || p.unit === "1" ? "" : p.unit;
  if (text === "") {
    if (p.nullable) return { value: null };
    return { error: { message: `${p.name} is required`, hint: `Default ${p.default}.` } };
  }
  if (p.type === "choice" || p.type === "str") return { value: text };
  const v = Number(text);
  if (!Number.isFinite(v)) return { error: { message: `${p.name} must be a number`, hint: `${p.description} (${p.unit})` } };
  if (p.type === "int" && !Number.isInteger(v)) return { error: { message: `${p.name} must be a whole number`, hint: `Default ${p.default}.` } };
  if (p.min !== undefined && p.min !== null && (p.exclusive_min ? v <= p.min : v < p.min))
    return { error: { message: `${p.name} must be ${p.exclusive_min ? ">" : ">="} ${p.min} ${unit}`.trim(), hint: p.description } };
  if (p.max !== undefined && p.max !== null && v > p.max)
    return { error: { message: `${p.name} must be <= ${p.max} ${unit}`.trim(), hint: p.description } };
  return { value: v };
}

export function isChanged(p, values) {
  return JSON.stringify(values[p.name]) !== JSON.stringify(p.default);
}

/** The parameters that differ from their defaults (what the page submits). */
export function changedParams(schema, values) {
  const out = {};
  for (const p of (schema && schema.parameters) || []) if (isChanged(p, values)) out[p.name] = values[p.name];
  return out;
}

export function defaults(schema) {
  return Object.fromEntries(((schema && schema.parameters) || []).map((p) => [p.name, p.default]));
}

/** The parameter a server validation error belongs to: the field just edited when the message or hint
 *  names it, else the error's own `field` when it is a parameter; null: a form-level error. */
export function errorField(schema, err, lastChanged) {
  if (!err) return null;
  const names = new Set(((schema && schema.parameters) || []).map((p) => p.name));
  const text = `${err.message || ""} ${err.hint || ""}`;
  if (lastChanged && names.has(lastChanged) &&
      new RegExp(`(^|[^A-Za-z0-9_])${lastChanged}([^A-Za-z0-9_]|$)`).test(text)) return lastChanged;
  return err.field && names.has(err.field) ? err.field : null;
}

function same(a, b) {
  if (typeof a === "number" && typeof b === "number") return a === b;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Names of the form parameters that differ from the ones a job ran with (the "form edited" notice). */
export function staleParams(schema, values, errors, res) {
  if (!schema || !res) return [];
  return schema.parameters.filter((p) => !(res.params && p.name in res.params && same(res.params[p.name], values[p.name])) ||
    errors[p.name]).map((p) => p.name);
}
