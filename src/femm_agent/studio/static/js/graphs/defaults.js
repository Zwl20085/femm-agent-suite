// What to plot by default for each calculation (pure). Column names are the backends' table columns
// (femm5: femm_agent experiments; mock: backends/mock.py). A name pattern ending in * matches every column with
// that prefix and suffix (e.g. "emf_*_V" -> emf_A_V, emf_B_V, ...).

// rows: which rows are map points, by a text column of the table bundle (schema 1.2 text_columns): the dq map's
// kind is "grid" for the lattice and "symmetry check" for the check points off it. tag: a text column shown per cell.
export const MAP_CALCS = {
  dq_map: { x: "id_A", y: "iq_A", z: ["torque_fem_Nm", "psi_d_Wb", "psi_q_Wb", "torque_dq_Nm"], rows: { column: "kind", value: "grid" } },
  efficiency_map: { x: "speed_rpm", y: "torque_Nm", z: ["efficiency", "P_cu_W", "power_factor", "v_V", "i_A"], envelope: true, tag: "region" },
};

const LINES = {
  cogging: [{ x: "angle_deg", y: ["cogging_torque_Nm", "torque_virtual_work_Nm"], spectrum: "cogging_torque_Nm" }],
  back_emf: [{ x: ["angle_deg_mech", "angle_deg"], y: ["emf_*_V"], spectrum: "emf_*_V" },
    { x: ["angle_deg_mech", "angle_deg"], y: ["psi_*_Wb"] }],
  torque_vs_angle: [{ x: ["angle_deg", "current_angle_deg"], y: ["torque_Nm", "torque_dq_Nm", "torque_virtual_work_Nm"],
    spectrum: "torque_Nm", spectrumX: "angle_deg" }],
  inductance_dq: [{ x: "id_A", y: ["psi_d_Wb", "psi_q_Wb"] }],
  animation: [{ x: "angle_deg", y: ["torque_Nm"] }],
  force_vs_position: [{ x: "position", y: ["F_along_motion_N", "F_virtual_work_N"] }],
  inductance: [{ x: "current_A", y: ["psi_*_per_A"] }],
  inductance_vs_current: [{ x: "current_A", y: ["L_secant_H", "L_incremental_H"] }],
  torque_vs_slip: [{ x: "slip", y: ["torque_Nm", "torque_from_bar_loss_Nm", "torque_from_flux_linkage_Nm"] },
    { x: "slip", y: ["power_factor"] }],
};

/** Column names matching a pattern ("a_*_V" style or an exact name). */
export function matchColumns(names, pattern) {
  if (!pattern.includes("*")) return names.includes(pattern) ? [pattern] : [];
  const [pre, suf] = pattern.split("*");
  return names.filter((n) => n.length > pre.length + suf.length && n.startsWith(pre) && n.endsWith(suf));
}

function firstOf(names, pats) {
  for (const p of [].concat(pats)) { const m = matchColumns(names, p); if (m.length) return m[0]; }
  return null;
}

/** Default charts of a calculation table with columns `names`: [{kind: "line", x, ys, spectrum?} | {kind: "map",
 *  x, y, z, zs, envelope}]. Unknown calculations: the first column against the next numeric one. */
export function defaultCharts(calc, names) {
  const map = MAP_CALCS[calc];
  if (map && names.includes(map.x) && names.includes(map.y)) {
    const zs = map.z.filter((z) => names.includes(z));
    if (zs.length) return [{ kind: "map", x: map.x, y: map.y, z: zs[0], zs, envelope: !!map.envelope }];
  }
  const out = [];
  for (const spec of LINES[calc] || []) {
    const x = firstOf(names, spec.x);
    if (!x) continue;
    const ys = [].concat(spec.y).flatMap((p) => matchColumns(names, p)).filter((n) => n !== x);
    if (!ys.length) continue;
    const sp = spec.spectrum && (!spec.spectrumX || x === spec.spectrumX) ? firstOf(names, spec.spectrum) : null;
    out.push({ kind: "line", x, ys, spectrum: sp });
  }
  if (!out.length && names.length > 1) out.push({ kind: "line", x: names[0], ys: [names[1]] });
  return out;
}

/**
 * The period of the waveform in a calculation table, in the x column's unit, and where it comes from, or null when
 * the job does not state one: cogging -> summary.period_deg; back_emf and torque_vs_angle -> one electrical period
 * 360 / pole pairs (mechanical degrees) from the model's poles; torque_vs_angle only when its sweep is that period.
 */
export function periodOf(calc, result) {
  const x = ((result && result.experiments) || {})[calc] || {};
  const s = x.summary || {};
  const meta = (result && result.meta) || {};
  const poles = Number(meta.poles || (meta.pole_pairs ? 2 * meta.pole_pairs : 0));
  if (calc === "cogging" && s.period_deg > 0) return { period: s.period_deg, from: "summary.period_deg" };
  if ((calc === "back_emf" || calc === "torque_vs_angle") && poles > 0) {
    return { period: 360 / (poles / 2), from: `360 / pole pairs (${poles / 2}), mechanical degrees` };
  }
  return null;
}

/** The THD the backend reports for a column, as a fraction, or null: femm5 back_emf summary.emf_thd[phase],
 *  mock back_emf summary.thd_pct (percent, phase A). */
export function backendThd(calc, column, result) {
  if (calc !== "back_emf") return null;
  const s = ((((result && result.experiments) || {})[calc]) || {}).summary || {};
  const m = /^emf_(.+)_V$/.exec(column);
  if (!m) return null;
  if (s.emf_thd && typeof s.emf_thd[m[1]] === "number") return { thd: s.emf_thd[m[1]], from: `summary.emf_thd.${m[1]}` };
  if (typeof s.thd_pct === "number" && m[1] === "A") return { thd: s.thd_pct / 100, from: "summary.thd_pct (phase A)" };
  return null;
}
