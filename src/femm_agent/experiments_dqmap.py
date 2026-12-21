"""PM synchronous machine experiments built on a flux-linkage map: :func:`dq_map` (psi_d, psi_q and
torque over an (id, iq) grid from magnetostatic solves) and :func:`efficiency_map` (torque-speed
envelope, MTPA / field weakening / MTPV operating points and an efficiency estimate over speed and
torque). Same result shape as the other experiments (rows, summary, health, files, warnings,
timing) plus ``doubts`` on the efficiency map.

FEMM has no transient solver: every number comes from static solves at frozen rotor positions
(steady state, sinusoidal currents, no PWM). The efficiency map is an ESTIMATE: copper loss from a
DC phase resistance (given, or estimated with an end-winding length the 2D model does not have),
iron loss (optional) post-processed from element flux-density waveforms with loss coefficients
given as input; magnet eddy, PWM, AC copper and stray losses are neglected. Its health verdict is
never PASS: an informational check says so, and ``doubts`` lists every limit.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from . import dqmap, estimate, performance, plotting, preflight
from .experiments_core import ExperimentInputError, Run, _restore_currents, check_gap_side


# ============================================================================= shared pre-flight

def _preflight(run: Run, *, method: str, gap_boundary: str | None, gap_side: str, rotate_groups: Sequence[int],
               torque_groups: Sequence[int] | None, center: Sequence[float], circuits: Sequence[str],
               pole_pairs: int, slots: int | None) -> None:
    if len(circuits) != 3:
        raise ExperimentInputError(f"a dq map needs exactly three phase circuits, got {list(circuits)}",
                                   "Pass circuits=['A', 'B', 'C'] in phase order (B lags A by 120 deg elec).")
    run.require_circuits(circuits, "circuits")
    check_gap_side(gap_side)
    if method == "age":
        preflight.require_gap_side(run.model, gap_boundary, rotate_groups, gap_side, center)
    elif method == "rotate":
        run.refuse_rotate_on_sector(center)
        run.require_groups(rotate_groups, "rotate_groups")
        run.require_groups(torque_groups or rotate_groups, "torque_groups", need_labels=True)
    run.warn_sector(center, slots, 2 * pole_pairs, method)
    run.expect_magnetostatic()
    run.torque_from_gap = method == "age"
    if run.scale_unknown:
        raise ExperimentInputError(f"dq map refused: {run.scale_unknown}",
                                   "Use the full machine or a 1/N sector whose angle divides 360.")


def _map_files(run: Run, m: dict, meta: dict) -> None:
    run.files.update(dqmap.save_map(m, run.dir / "flux_map.npz", meta))


def _measure(run: Run, rotor: dqmap.Rotor, *, circuits, p, theta0_deg, i_max, id_min, iq_max, n_id, n_iq, positions,
             span_deg_elec, mirror, extra_steps: int = 0) -> tuple[dict, list[float]]:
    id_axis, iq_axis = dqmap.grid_axes(i_max, id_min, iq_max, n_id, n_iq)
    angles = dqmap.positions_deg(p, positions, span_deg_elec)
    n_pts = len(id_axis) * (len(iq_axis) if mirror else 2 * len(iq_axis) - 1) + (2 if mirror else 0)
    total = n_pts * len(angles) + extra_steps
    try:
        m = dqmap.measure_map(run, rotor, circuits=circuits, pole_pairs=p, theta0_deg=theta0_deg, id_axis=id_axis,
                              iq_axis=iq_axis, angles=angles, mirror=mirror, total_steps=total)
    finally:
        _restore_currents(run)
    return m, angles


def _map_checks(m: dict, fmap: performance.FluxMap) -> list[dict]:
    return [dqmap.check_torque(m), dqmap.check_symmetry(m), dqmap.check_integrability(fmap)]


def _map_rows(m: dict) -> tuple[list[str], list[list]]:
    cols = ["id_A", "iq_A", "psi_d_Wb", "psi_q_Wb", "torque_fem_Nm", "torque_dq_Nm", "kind"]
    rows = []
    iq_full = list(m["iq_A"])
    for i, a in enumerate(m["id_A"]):
        for b in m["measured_iq_A"]:
            j = iq_full.index(b)
            rows.append([float(a), float(b), float(m["psi_d_Wb"][i, j]), float(m["psi_q_Wb"][i, j]),
                         float(m["torque_fem_Nm"][i, j]), float(m["torque_dq_Nm"][i, j]), "grid"])
    p = m["pole_pairs"]
    for r in m.get("symmetry") or []:
        tdq = estimate.dq_torque(p, r["psi_d_Wb"], r["psi_q_Wb"], r["id_A"], r["iq_A"])
        rows.append([r["id_A"], r["iq_A"], r["psi_d_Wb"], r["psi_q_Wb"], r["torque_fem_Nm"], tdq, "symmetry check"])
    return cols, rows


def _map_meta(run: Run, m: dict, *, method, gap_boundary, gap_side, theta0_deg, circuits, span_deg_elec,
              i_max) -> dict:
    return {"model": str(run.model_path), "created": dqmap.now_iso(), "pole_pairs": m["pole_pairs"],
            "i_max_A": i_max, "theta0_deg": theta0_deg, "circuits": list(circuits), "method": method,
            "gap_boundary": gap_boundary, "gap_side": gap_side, "angles_deg": m["angles_deg"],
            "span_deg_elec": span_deg_elec, "mirrored": m["mirrored"], "flux_scale_to_full_machine": run.flux_scale,
            "model_signature": dqmap.model_signature(run.model), "symmetry": m.get("symmetry"), "checks": run.checks}


def _pole_pairs(poles, pole_pairs) -> int:
    return estimate.resolve_pole_pairs(poles, pole_pairs, "dq map")


def _budget(planned: int, max_solves: int | None, what: str) -> None:
    """Refuse a run whose planned solve count exceeds the budget (default dqmap.DEFAULT_MAX_SOLVES)."""
    cap = dqmap.DEFAULT_MAX_SOLVES if max_solves is None else int(max_solves)
    if planned > cap:
        raise ExperimentInputError(
            f"{what} would need {planned} solves, above the budget of {cap}",
            f"Reduce the grid (n_id, n_iq), positions or the iron-loss grid / steps, or pass max_solves={planned} "
            "to accept the cost (about 0.2-0.8 s per solve on the templates).")


# ============================================================================= dq_map

def dq_map(link, *, i_max: float, poles: int | None = None, pole_pairs: int | None = None, id_min: float | None = None,
           iq_max: float | None = None, n_id: int = 7, n_iq: int = 7, positions: int = dqmap.DEFAULT_POSITIONS,
           span_deg_elec: float = dqmap.DEFAULT_SPAN_ELEC, method: str = "age", gap_boundary: str | None = None,
           gap_side: str = "inner", rotate_groups: Sequence[int] = (1,), torque_groups: Sequence[int] | None = None,
           center: Sequence[float] = (0.0, 0.0), circuits: Sequence[str] = ("A", "B", "C"), theta0_deg: float = 0.0,
           mirror: bool = True, slots: int | None = None, max_solves: int | None = None, out_dir=None,
           restore_path=None, solve_timeout: float | None = 600.0, tag: str | None = None) -> dict:
    """Flux-linkage map psi_d(id, iq), psi_q(id, iq) of a three-phase PM machine on the grid id from
    ``id_min`` (default -i_max) to 0 and iq from 0 to ``iq_max`` (default i_max), ``n_id`` x ``n_iq``
    points (peak phase amperes). Each point is the mean over ``positions`` rotor angles spread over
    ``span_deg_elec`` electrical degrees symmetric about the d-axis (default 3 over 60 deg elec, one
    period of the dq ripple; see :mod:`femm_agent.dqmap`). The FEM torque (air-gap element with
    ``method='age'`` and ``gap_side``, or WST on ``torque_groups`` with ``'rotate'``) is recorded at
    every point next to the dq-formula torque 3/2 p (psi_d iq - psi_q id).

    ``mirror`` (default) fills iq < 0 by symmetry (psi_d even, psi_q and torque odd in iq) and
    VERIFIES it by solving two points at -iq (check ``dq_symmetry_in_iq``); ``mirror=False``
    measures both signs. Checks: ``torque_dq_vs_fem`` (2 %), ``dq_symmetry_in_iq`` (2 %),
    ``dq_map_integrability`` (d psi_d/d iq = d psi_q/d id, 5 % of the self incremental
    inductance). Conventions: amplitude-invariant dq, theta_e = p * angle + theta0_deg (templates:
    0), full-machine values. Files: ``map_npz`` / ``map_json`` (load with dqmap.load_map, reuse in
    efficiency_map(map_path=...)), csv, json, plots. Currents and rotor angle are restored. The
    planned solve count (``summary.planned_solves``) is checked before anything is solved against
    ``max_solves`` (default 2000)."""
    p = _pole_pairs(poles, pole_pairs)
    dqmap.grid_axes(i_max, id_min, iq_max, n_id, n_iq)
    dqmap.positions_deg(p, positions, span_deg_elec)
    planned = dqmap.planned_solves(n_id, n_iq, positions, mirror) + 1
    _budget(planned, max_solves, "dq_map")
    run = Run(link, "dq_map", out_dir, restore_path, solve_timeout, tag)
    circuits = list(circuits)
    _preflight(run, method=method, gap_boundary=gap_boundary, gap_side=gap_side, rotate_groups=rotate_groups,
               torque_groups=torque_groups, center=center, circuits=circuits, pole_pairs=p, slots=slots)
    rotor = dqmap.Rotor(run, method, gap_boundary, gap_side, rotate_groups, torque_groups, center)
    m, angles = _measure(run, rotor, circuits=circuits, p=p, theta0_deg=theta0_deg, i_max=i_max, id_min=id_min,
                         iq_max=iq_max, n_id=n_id, n_iq=n_iq, positions=positions, span_deg_elec=span_deg_elec,
                         mirror=mirror)
    fmap = performance.FluxMap.from_dict(m)
    run.checks.extend(_map_checks(m, fmap))
    _map_files(run, m, _map_meta(run, m, method=method, gap_boundary=gap_boundary, gap_side=gap_side,
                                 theta0_deg=theta0_deg, circuits=circuits, span_deg_elec=span_deg_elec, i_max=i_max))
    summary = dqmap.summary_numbers(m, fmap, i_max)
    summary.update({"map_npz": run.files["map_npz"], "method": method, "angles_deg": angles,
                    "planned_solves": planned})
    cols, rows = _map_rows(m)
    mt = _mtpa_points(fmap, i_max)
    plots = [("flux", lambda path: plotting.plot_dq_maps(path, m["id_A"], m["iq_A"][len(m["iq_A"]) // 2:],
                                                         m["psi_d_Wb"][:, len(m["iq_A"]) // 2:],
                                                         m["psi_q_Wb"][:, len(m["iq_A"]) // 2:],
                                                         title="Flux-linkage map (FEM, position-averaged)")),
             ("torque", lambda path: plotting.plot_dq_trajectory(path, m["id_A"], m["iq_A"][len(m["iq_A"]) // 2:],
                                                                 m["torque_fem_Nm"][:, len(m["iq_A"]) // 2:],
                                                                 i_max=i_max, mtpa=mt,
                                                                 title="FEM torque over id-iq with the MTPA curve"))]
    return run.finish({"i_max": i_max, "poles": 2 * p, "id_min": float(m["id_A"][0]), "iq_max": float(m["iq_A"][-1]),
                       "n_id": n_id, "n_iq": n_iq, "positions": positions, "span_deg_elec": span_deg_elec,
                       "method": method, "gap_boundary": gap_boundary, "gap_side": gap_side,
                       "rotate_groups": list(rotate_groups), "circuits": circuits, "theta0_deg": theta0_deg,
                       "mirror": mirror}, cols, rows, summary, plots)


def _mtpa_points(fmap: performance.FluxMap, i_max: float, n: int = 21) -> list[tuple[float, float]]:
    try:
        d = performance.Drive(fmap, i_max=i_max, v_max=1e12, n_fine=101)
        return [(pt["id"], pt["iq"]) for pt in performance.mtpa_curve(d, n)]
    except Exception:
        return []


# ============================================================================= resistance from template metadata

def winding_from_template(meta: dict, *, fill_factor: float = 0.45, temperature_c: float = 20.0,
                          end_length_mm: float | None = None) -> dict[str, Any]:
    """Inputs of :func:`performance.phase_resistance` from a machine template's metadata
    (``parameters`` slot_w, slot_depth, tip_h, depth; slots, poles, turns_per_slot, coil_span,
    radii_mm.bore). Slot copper area = slot_w x slot_depth (the coil region the templates draw);
    series turns per phase = turns_per_slot * slots / 6; end length per end = pi/2 x coil pitch at
    mid-slot radius (semicircular end turns; coil span from the metadata, else Q / 2p)."""
    par = meta.get("parameters") or {}
    try:
        slots = int(meta["slots"])
        p = int(meta["pole_pairs"])
        tps = float(meta["turns_per_slot"])
        slot_area = float(par["slot_w"]) * float(par["slot_depth"])
        stack = float(par.get("depth") or meta.get("depth_mm"))
        bore = float((meta.get("radii_mm") or {})["bore"])
        tip_h = float(par.get("tip_h") or 0.0)
    except (KeyError, TypeError, ValueError) as e:
        raise ExperimentInputError(f"cannot estimate the phase resistance from this metadata ({e})",
                                   "Pass r_phase (ohm) or winding={turns_per_phase, slot_area_mm2, conductors_per_slot, "
                                   "stack_mm, end_length_mm}.") from None
    inward = meta.get("kind") == "spm_outer" or meta.get("template") == "spm_outer"
    r_mid = bore - (tip_h + float(par["slot_depth"]) / 2) if inward else bore + tip_h + float(par["slot_depth"]) / 2
    span = meta.get("coil_span") or max(1, round(slots / (2 * p)))
    pitch = span * 2 * math.pi * r_mid / slots
    end = performance.end_turn_length(pitch) if end_length_mm is None else float(end_length_mm)
    return {"turns_per_phase": tps * slots / 6.0, "slot_area_mm2": slot_area, "conductors_per_slot": tps,
            "stack_mm": stack, "end_length_mm": end, "fill_factor": fill_factor, "temperature_c": temperature_c,
            "note": (f"slot area slot_w x slot_depth = {slot_area:.4g} mm^2, coil span {span} slots, coil pitch "
                     f"{pitch:.4g} mm at r = {r_mid:.4g} mm, end turn pi/2 x pitch = {end:.4g} mm per end"
                     + (" (given)" if end_length_mm is not None else " (semicircle assumption)"))}


def _resistance(r_phase: float | None, winding: dict | None) -> tuple[float, dict]:
    if r_phase is not None:
        if not isinstance(r_phase, (int, float)) or r_phase < 0:
            raise ExperimentInputError(f"r_phase must be >= 0 ohm, got {r_phase!r}", "Phase resistance per phase (ohm).")
        return float(r_phase), {"source": "given", "R_ohm": float(r_phase)}
    if winding:
        w = {k: v for k, v in winding.items() if k != "note"}
        allowed = {"turns_per_phase", "slot_area_mm2", "conductors_per_slot", "stack_mm", "end_length_mm",
                   "fill_factor", "temperature_c", "parallel_paths"}
        bad = sorted(set(w) - allowed)
        if bad:
            raise ExperimentInputError(f"unknown winding keys {bad}", f"Keys: {sorted(allowed)}.")
        if "end_length_mm" not in w:
            raise ExperimentInputError("winding needs end_length_mm (one end connection, mm)",
                                       "The 2D model has no end winding: give its length, e.g. pi/2 x coil pitch.")
        r = performance.phase_resistance(**w)
        return r["R_ohm"], {"source": "estimated", **r, "note": winding.get("note")}
    raise ExperimentInputError("efficiency_map needs the phase resistance",
                               "Pass r_phase (ohm, per phase) or winding={turns_per_phase, slot_area_mm2, "
                               "conductors_per_slot, stack_mm, end_length_mm[, fill_factor, temperature_c]} for an "
                               "estimate (templates: experiments_dqmap.winding_from_template(meta)).")


# ============================================================================= efficiency_map

NEGLECTED_LOSSES = ("magnet eddy current", "PWM harmonics", "AC copper (skin / proximity)", "stray load",
                    "mechanical (unless given)")
"""Short list for summaries and captions; ``NEGLECTED`` below is the long form in ``doubts``."""

NEGLECTED = ("magnet eddy-current loss neglected", "PWM harmonic loss (copper and iron) neglected",
             "AC copper loss (skin / proximity effect) neglected: DC resistance only",
             "stray load loss neglected",
             "steady state from magnetostatic solves at frozen rotor positions: sinusoidal currents, no transient, "
             "no thermal coupling (magnet and copper properties at the model's / stated temperature)",
             "2D model: no end-winding leakage inductance or end effects in the voltage equation")


def efficiency_doubts(*, coeffs: dict | None, r_info: dict, mech: bool, slots: int | None, p: int, steps: int,
                      loss_grid: int, voltage_limit: str, map_limited: bool, failed: bool) -> list[str]:
    """Every limit of an efficiency-map result, as sentences (pure)."""
    doubts = ["efficiency and losses are an ESTIMATE, not a measurement",
              "operating points minimise the CURRENT (minimum current per torque), not the total loss: with iron "
              "loss the loss-minimising point can lie elsewhere, mainly in field weakening, so the efficiency "
              "shown can be below what a loss-optimal control reaches",
              "motoring quadrant only (torque >= 0, iq >= 0); generating operation is not computed"]
    if coeffs is None:
        doubts.append("iron loss NOT included: copper-loss-only map (efficiency is optimistic, most at high speed)")
    else:
        doubts.append(f"iron loss from loss-law coefficients that are inputs, not validated for this steel: "
                      f"{coeffs['source']}")
        doubts.append("iron-loss law (kh f + ke f^2) B^2 per harmonic of the element flux density (alternating, no "
                      "rotational or minor-loop correction); waveforms from static solves at "
                      f"{loss_grid} x {loss_grid} operating points, interpolated over id-iq; "
                      + dqmap.resolved_orders(steps, slots, p))
        if slots and math.gcd(int(slots), p) < p:
            doubts.append(f"rotor iron: one electrical period is not a period of the rotor-frame field when "
                          f"gcd(slots, p) = {math.gcd(int(slots), p)} < p = {p}; rotor iron loss is approximate")
    if r_info.get("source") == "estimated":
        t = float(r_info.get("temperature_c", 20.0) or 20.0)
        doubts.append(f"phase resistance estimated, not measured: {r_info.get('assumptions')}; {r_info.get('note')}")
        if t < 80:
            hot = [(1 + performance.ALPHA_CU * (x - 20)) / (1 + performance.ALPHA_CU * (t - 20)) for x in (100, 120)]
            doubts.append(f"copper resistivity taken at {t:g} C: at a winding temperature of 100-120 C the resistance "
                          f"and copper loss are {hot[0]:.2f}-{hot[1]:.2f}x higher (about 1.3-1.4x), so this copper loss "
                          "is optimistic; pass winding temperature_c for a hot estimate")
    else:
        doubts.append("phase resistance given (r_phase): its temperature is the caller's; copper loss scales with it")
    if not mech:
        doubts.append("mechanical loss (bearings, windage) neglected")
    doubts.extend(NEGLECTED)
    doubts.append("voltage limit " + voltage_limit + ": no inverter voltage drop, dead time or overmodulation")
    if map_limited:
        doubts.append("the map does not cover the whole current circle: operating points limited to the map")
    if failed:
        doubts.append("a map check failed: the flux-linkage map itself is in doubt")
    return doubts


def efficiency_map(link, *, i_max: float, v_dc: float | None = None, v_max: float | None = None,
                   r_phase: float | None = None, winding: dict | None = None, speed_max_rpm: float | None = None,
                   n_speeds: int = 41, n_torques: int = 25, iron_loss: Any = None, loss_grid: int = 3,
                   loss_steps: int | None = None, mech_loss_W: float = 0.0, mech_loss_W_per_rpm: float = 0.0,
                   map_path: str | None = None, torque_source: str = "dq", poles: int | None = None,
                   pole_pairs: int | None = None, slots: int | None = None, id_min: float | None = None,
                   iq_max: float | None = None, n_id: int = 7, n_iq: int = 7,
                   positions: int = dqmap.DEFAULT_POSITIONS, span_deg_elec: float = dqmap.DEFAULT_SPAN_ELEC,
                   method: str = "age", gap_boundary: str | None = None, gap_side: str = "inner",
                   rotate_groups: Sequence[int] = (1,), torque_groups: Sequence[int] | None = None,
                   center: Sequence[float] = (0.0, 0.0), circuits: Sequence[str] = ("A", "B", "C"),
                   theta0_deg: float = 0.0, mirror: bool = True, max_solves: int | None = None, out_dir=None,
                   restore_path=None, solve_timeout: float | None = 600.0, tag: str | None = None) -> dict:
    """Torque-speed envelope and efficiency ESTIMATE over speed and torque for a PM synchronous
    machine, from a flux-linkage map (measured here with the :func:`dq_map` options, or reused from
    ``map_path``) and the drive limits: ``i_max`` (peak phase current, A) and the peak phase voltage
    ``v_max`` or ``v_dc`` (then v_max = v_dc / sqrt(3), linear SVPWM). Phase resistance ``r_phase``
    (ohm) or ``winding`` (inputs of performance.phase_resistance, an estimate with an end-winding
    length). Each (speed, torque) uses the minimum-current point inside both limits (MTPA, field
    weakening, MTPV). Torque axis = electromagnetic torque (``torque_source`` 'dq' = 3/2 p (psi_d iq -
    psi_q id) from the map, default, or 'fem'); efficiency = (T w - P_mech) / (T w + P_cu + P_fe).

    ``iron_loss``: None (copper-loss-only map, labelled so), a preset name ('m19_femm_example', the
    coefficients of the FEMM 5 core-loss example, see performance.IRON_LOSS_PRESETS) or a dict
    {kh, ke, kex[, source]} in W/m^3 units. With it, ``loss_grid`` x ``loss_grid`` operating points
    (id_min..0 x 0..iq_max) are each swept over one electrical period in ``loss_steps`` rotor
    positions (default from the slots per pole pair, >= 24) with method='age' only; element B
    waveforms -> harmonic loss sums, interpolated over (id, iq) and scaled with frequency. Optional
    mechanical loss ``mech_loss_W`` + ``mech_loss_W_per_rpm`` * rpm. Speeds: ``n_speeds`` up to
    ``speed_max_rpm`` (default 3 x base speed); torques: ``n_torques`` levels up to the peak torque.

    The verdict is never PASS: check ``efficiency_is_an_estimate`` is informational and the result
    carries ``doubts`` (every neglected effect and assumption)."""
    p = _pole_pairs(poles, pole_pairs)
    # ---- pure input checks before any FEMM work
    if v_max is None and v_dc is None:
        raise ExperimentInputError("efficiency_map needs the voltage limit", "Pass v_dc (DC link, V; v_max = v_dc / "
                                                                             "sqrt(3)) or v_max (peak phase V).")
    if v_max is not None and v_dc is not None:
        raise ExperimentInputError("give v_dc or v_max, not both", "v_max = v_dc / sqrt(3) in linear SVPWM.")
    vmax = float(v_max) if v_max is not None else performance.v_max_from_dc(float(v_dc))
    if not vmax > 0:
        raise ExperimentInputError(f"voltage limit must be > 0, got {vmax}", "Pass a positive v_dc or v_max.")
    if not (isinstance(i_max, (int, float)) and i_max > 0):
        raise ExperimentInputError(f"i_max must be > 0 A (peak), got {i_max!r}", "Pass the peak phase current limit.")
    r, r_info = _resistance(r_phase, winding)
    coeffs = performance.iron_loss_coefficients(iron_loss)
    if coeffs is not None and map_path is None and method != "age":
        raise ExperimentInputError("the iron-loss estimate needs method='age' (fixed mesh)",
                                   "Use a model with an air-gap element (templates: rotor_method='age') or "
                                   "iron_loss=None for a copper-loss-only map.")
    if speed_max_rpm is not None and not speed_max_rpm > 0:
        raise ExperimentInputError("speed_max_rpm must be > 0", "Or leave it out: 3 x base speed.")
    if n_speeds < 3 or n_torques < 3 or n_speeds * n_torques > 20000:
        raise ExperimentInputError("n_speeds and n_torques must be >= 3 (at most 20000 points)", "Default 41 x 25.")
    if loss_grid < 2 or loss_grid > 6:
        raise ExperimentInputError("loss_grid must be 2..6", "Default 3 (3 x 3 iron-loss operating points).")
    if torque_source not in ("dq", "fem"):
        raise ExperimentInputError("torque_source must be 'dq' or 'fem'", "'dq' keeps P_in = P_mech + P_cu exactly.")
    for nm, v in (("mech_loss_W", mech_loss_W), ("mech_loss_W_per_rpm", mech_loss_W_per_rpm)):
        if not isinstance(v, (int, float)) or v < 0:
            raise ExperimentInputError(f"{nm} must be >= 0", "Constant and speed-proportional mechanical loss (W).")
    if coeffs is not None and not slots and not loss_steps:
        raise ExperimentInputError(
            "the iron-loss sweep needs slots (the slot count) or an explicit loss_steps to resolve the slot harmonics",
            "Pass slots=Q (templates: meta['slots']) so the sweep takes at least 3 Q/p positions per electrical "
            "period, or loss_steps=N directly (N/2 - 1 is the highest order resolved; 24 slots / 4 poles needs >= 28).")
    steps = loss_steps or dqmap.loss_steps_default(slots, p)
    if coeffs is not None and steps < 12:
        raise ExperimentInputError(f"loss_steps={steps} is too few", "Use at least 12 positions per electrical period.")
    loss_solves = loss_grid * loss_grid * steps if coeffs is not None else 0
    map_solves = 0 if map_path is not None else dqmap.planned_solves(n_id, n_iq, positions, mirror)
    planned = map_solves + loss_solves + 1
    _budget(planned, max_solves, "efficiency_map")

    run = Run(link, "efficiency_map", out_dir, restore_path, solve_timeout, tag)
    circuits = list(circuits)
    rotor = None
    if map_path is None or coeffs is not None:
        _preflight(run, method=method, gap_boundary=gap_boundary, gap_side=gap_side, rotate_groups=rotate_groups,
                   torque_groups=torque_groups, center=center, circuits=circuits, pole_pairs=p, slots=slots)
        rotor = dqmap.Rotor(run, method, gap_boundary, gap_side, rotate_groups, torque_groups, center)
    else:
        run.warn_sector(center, slots, 2 * p, method)      # the sector factor the map must match

    # ---- map
    if map_path is not None:
        m = dqmap.load_map(map_path)
        run.warnings.extend(dqmap.check_reuse(m, i_max=float(i_max), pole_pairs=p, flux_scale=run.flux_scale,
                                              circuits=circuits, model_signature=dqmap.model_signature(run.model)))
        mtheta = float((m.get("meta") or {}).get("theta0_deg", 0.0))
        if abs(mtheta - theta0_deg) > 1e-9 and coeffs is not None:
            run.warnings.append(f"theta0_deg {theta0_deg:g} differs from the map's {mtheta:g}: the iron-loss sweeps use "
                                "the map's")
        for c in (m.get("meta") or {}).get("checks") or []:
            run.checks.append({**c, "name": c.get("name"), "message": f"(from the map file) {c.get('message')}"})
        run.files["map_npz"] = str(Path(map_path).with_suffix(".npz"))
        map_note = f"reused from {map_path}"
        fmap = performance.FluxMap.from_dict(m, torque_source)
        theta0 = mtheta
    else:
        m, _angles = _measure(run, rotor, circuits=circuits, p=p, theta0_deg=theta0_deg, i_max=i_max, id_min=id_min,
                              iq_max=iq_max, n_id=n_id, n_iq=n_iq, positions=positions, span_deg_elec=span_deg_elec,
                              mirror=mirror, extra_steps=loss_solves)
        fmap = performance.FluxMap.from_dict(m, torque_source)
        run.checks.extend(_map_checks(m, fmap))
        _map_files(run, m, _map_meta(run, m, method=method, gap_boundary=gap_boundary, gap_side=gap_side,
                                     theta0_deg=theta0_deg, circuits=circuits, span_deg_elec=span_deg_elec,
                                     i_max=i_max))
        map_note = "measured in this run"
        theta0 = theta0_deg

    # ---- iron-loss sweeps
    iron = None
    wf = None
    if coeffs is not None:
        id_l = np.linspace(float(m["id_A"][0]), 0.0, loss_grid)
        iq_l = np.linspace(0.0, float(m["iq_A"][-1]), loss_grid)
        pts = [(float(a), float(b)) for a in id_l for b in iq_l]
        done = run._steps
        try:
            wf = dqmap.waveform_sums(run, rotor, circuits=circuits, pole_pairs=p, theta0_deg=theta0, points=pts,
                                     steps=steps, rotor_groups=rotate_groups,
                                     total_steps=done + loss_solves if map_path is not None else None)
        finally:
            _restore_currents(run)
        iron = dqmap.iron_model(wf, id_l, iq_l, coeffs)
        run.checks.append(dqmap.check_period_mean(fmap, wf))
        _save_waveforms(run, wf, id_l, iq_l)

    # ---- performance
    drive = performance.Drive(fmap, i_max=i_max, v_max=vmax, r_phase=r)
    w_b, mt = drive.base_speed_w()
    base_rpm = w_b / p * 60 / (2 * math.pi)
    w_top = drive.max_speed_w()
    max_rpm = None if w_top is None else w_top / p * 60 / (2 * math.pi)
    if speed_max_rpm:
        smax = float(speed_max_rpm)
    else:   # 3 x base speed, or just past the largest reachable speed when that comes first
        smax = float(f"{min(3 * base_rpm, 1.05 * max_rpm if max_rpm else math.inf):.2g}")
    speeds = [smax * k / (n_speeds - 1) for k in range(n_speeds)]
    speeds[0] = smax / (n_speeds - 1) / 4          # no zero speed (efficiency undefined)
    env = performance.envelope(drive, speeds)
    t_peak = max((e["torque"] for e in env if e["torque"]), default=0.0)
    levels = [t_peak * k / n_torques for k in range(1, n_torques + 1)]
    pts_map = performance.performance_map(drive, speeds, levels, iron=iron, mech_const_W=mech_loss_W,
                                          mech_W_per_rpm=mech_loss_W_per_rpm)
    mtpa = performance.mtpa_curve(drive, 21)

    # ---- rows
    cols = ["speed_rpm", "torque_Nm", "id_A", "iq_A", "i_A", "v_V", "power_factor", "P_shaft_W", "P_cu_W",
            "P_fe_stator_W", "P_fe_rotor_W", "P_mech_W", "efficiency", "region"]
    rows = [[q["speed_rpm"], q["torque"], q["id"], q["iq"], q["i"], q["v"], q["pf"], q["P_shaft_W"], q["P_cu_W"],
             q["P_fe_stator_W"], q["P_fe_rotor_W"], q["P_mech_W"], q["efficiency"], q["region"]] for q in pts_map]
    env_rows = [[e["speed_rpm"], e.get("torque"), e.get("power_W"), e.get("id"), e.get("iq"), e.get("i"), e.get("v"),
                 e.get("pf"), e.get("region")] for e in env]
    env_csv = run.dir / "efficiency_map_envelope.csv"
    with open(env_csv, "w", encoding="utf-8", newline="") as fh:
        import csv
        wr = csv.writer(fh)
        wr.writerow(["speed_rpm", "torque_Nm", "power_W", "id_A", "iq_A", "i_A", "v_V", "power_factor", "region"])
        wr.writerows(env_rows)
    run.files["envelope_csv"] = str(env_csv)

    # ---- summary
    etas = [q for q in pts_map if q["efficiency"] == q["efficiency"]]
    best = max(etas, key=lambda q: q["efficiency"]) if etas else None
    label = ("copper + iron loss (estimate)" if coeffs is not None else "copper loss only (iron loss NOT included)")
    p_env = [e for e in env if e.get("torque")]
    summary: dict[str, Any] = {
        "estimate": True, "loss_model": label,
        "neglected_losses": [x for x in NEGLECTED_LOSSES
                             if not (x.startswith("mechanical") and (mech_loss_W or mech_loss_W_per_rpm))]
        + ([] if coeffs is not None else ["iron"]),
        "i_max_A": float(i_max), "v_max_V": vmax, "v_dc_V": float(v_dc) if v_dc is not None else None,
        "voltage_limit": "V_dc / sqrt(3), linear SVPWM" if v_dc is not None else "given peak phase voltage",
        "r_phase_ohm": r, "r_phase_source": r_info.get("source"),
        "base_speed_rpm": base_rpm, "max_speed_rpm": max_rpm,
        "max_speed_note": (None if max_rpm is not None else
                           "unbounded in this model: psi_d reaches 0 inside the current limit (characteristic "
                           "current < i_max), so field weakening continues at any speed (mechanical limits apply)"),
        "peak_torque_Nm": t_peak, "mtpa_torque_at_i_max_Nm": mt["torque"], "mtpa_gamma_deg_at_i_max": mt["gamma_deg"],
        "max_power_W": max((e["power_W"] for e in p_env), default=None),
        "speed_max_rpm": smax, "speeds": len(speeds), "torque_levels": n_torques, "points": len(rows),
        "peak_efficiency": best["efficiency"] if best else None,
        "peak_efficiency_at": {"speed_rpm": best["speed_rpm"], "torque_Nm": best["torque"]} if best else None,
        "torque_source": torque_source, "map": map_note, "map_npz": run.files.get("map_npz"),
        "psi_pm_Wb": float(fmap.sd(0.0, 0.0)), "pole_pairs": p,
    }
    if coeffs is not None:
        ps, pr = iron(mt["id"], mt["iq"], p * base_rpm / 60)
        summary.update({"iron_loss_coefficients": coeffs, "iron_loss_points": loss_grid * loss_grid,
                        "iron_loss_steps_per_period": steps,
                        "iron_loss_at_base_speed_i_max_W": {"stator": ps, "rotor": pr}})
    else:
        summary["iron_loss_coefficients"] = None
    if r_info.get("source") == "estimated":
        summary["r_phase_estimate"] = {k: r_info.get(k) for k in ("mean_turn_mm", "conductor_area_mm2",
                                                                    "end_length_mm", "end_winding_share",
                                                                    "assumptions", "note")}

    # ---- health and doubts
    run.checks.append({"name": "efficiency_is_an_estimate", "ok": None, "value": None, "expected": None,
                       "tolerance": None,
                       "message": "not checkable here: the loss models are not validated against measurement "
                                  f"({label}); see doubts. The map checks above cover the flux linkage and torque."})
    doubts = efficiency_doubts(coeffs=coeffs, r_info=r_info, mech=bool(mech_loss_W or mech_loss_W_per_rpm),
                               slots=slots, p=p, steps=steps, loss_grid=loss_grid,
                               voltage_limit=summary["voltage_limit"], map_limited=drive.map_limited,
                               failed=any(c.get("ok") is False for c in run.checks))
    doubts.extend(f"map reuse: {w}" for w in run.warnings if "map's current range" in w)
    summary["planned_solves"] = planned

    # ---- plots
    sp = speeds
    eta_grid = np.full((len(levels), len(sp)), np.nan)
    idx_s = {s: k for k, s in enumerate(sp)}
    for q in pts_map:
        j = idx_s[q["speed_rpm"]]
        i = int(round(q["torque"] / t_peak * n_torques)) - 1
        if 0 <= i < len(levels):
            eta_grid[i, j] = 100 * q["efficiency"]
    half = len(fmap.iq) // 2 if m.get("mirrored", True) is not False and fmap.iq[0] < 0 else 0
    tq_grid = performance.dq_torque_grid(m["psi_d_Wb"], m["psi_q_Wb"], m["id_A"], m["iq_A"], p)
    title_eta = "Efficiency (estimate, " + ("copper + iron)" if coeffs is not None else "copper loss only)")
    plots = [
        ("envelope", lambda path: plotting.plot_envelope(path, [e["speed_rpm"] for e in env],
                                                         [e.get("torque") for e in env],
                                                         [(e.get("power_W") or 0) / 1e3 for e in env],
                                                         base_speed_rpm=base_rpm,
                                                         title="Torque-speed envelope (FEM flux map)")),
        ("efficiency", lambda path: plotting.plot_efficiency_map(path, sp, levels, eta_grid,
                                                                 env_speed=[e["speed_rpm"] for e in env],
                                                                 env_torque=[e.get("torque") for e in env],
                                                                 title=title_eta,
                                                                 note="ESTIMATE; neglected: "
                                                                      + ", ".join(summary["neglected_losses"]))),
        ("trajectory", lambda path: plotting.plot_dq_trajectory(path, m["id_A"], np.asarray(m["iq_A"])[half:],
                                                                np.asarray(tq_grid)[:, half:], i_max=i_max,
                                                                mtpa=[(q["id"], q["iq"]) for q in mtpa],
                                                                envelope=[(e["id"], e["iq"]) for e in env
                                                                          if e.get("torque")],
                                                                title="MTPA and field-weakening trajectory")),
        ("flux", lambda path: plotting.plot_dq_maps(path, m["id_A"], np.asarray(m["iq_A"])[half:],
                                                    np.asarray(m["psi_d_Wb"])[:, half:],
                                                    np.asarray(m["psi_q_Wb"])[:, half:],
                                                    title="Flux-linkage map (FEM, position-averaged)")),
    ]
    params = {"i_max": i_max, "v_dc": v_dc, "v_max": vmax, "r_phase": r, "winding": winding,
              "speed_max_rpm": smax, "n_speeds": n_speeds, "n_torques": n_torques,
              "iron_loss": coeffs, "loss_grid": loss_grid if coeffs else None, "loss_steps": steps if coeffs else None,
              "mech_loss_W": mech_loss_W, "mech_loss_W_per_rpm": mech_loss_W_per_rpm, "map_path": map_path,
              "torque_source": torque_source, "poles": 2 * p, "n_id": n_id, "n_iq": n_iq, "positions": positions,
              "span_deg_elec": span_deg_elec, "method": method, "gap_boundary": gap_boundary, "gap_side": gap_side,
              "theta0_deg": theta0}
    return run.finish(params, cols, rows, summary, plots, leave_solved=True,
                      extra={"doubts": doubts, "envelope": env_rows,
                             "envelope_columns": ["speed_rpm", "torque_Nm", "power_W", "id_A", "iq_A", "i_A", "v_V",
                                                  "power_factor", "region"],
                             "mtpa": [[q["i"], q["id"], q["iq"], q["gamma_deg"], q["torque"]] for q in mtpa]})


def _save_waveforms(run: Run, wf: dict, id_l, iq_l) -> None:
    geo = wf.get("geometry") or {}
    pts = wf["points"]
    np.savez_compressed(run.dir / "iron_loss_waveforms.npz", loss_id_A=np.asarray(id_l), loss_iq_A=np.asarray(iq_l),
                        centroid=geo.get("centroid"), volume_m3=geo.get("volume"), group=geo.get("group"),
                        iron=geo.get("iron"), fill=geo.get("fill"), rotor=geo.get("rotor"),
                        B1=np.vstack([p_["B1_element"] for p_ in pts]),
                        Bpeak=np.vstack([p_["Bpeak_element"] for p_ in pts]),
                        H_stator=np.asarray([p_["stator"]["H"] for p_ in pts]),
                        E_stator=np.asarray([p_["stator"]["E"] for p_ in pts]),
                        H_rotor=np.asarray([p_["rotor"]["H"] for p_ in pts]),
                        E_rotor=np.asarray([p_["rotor"]["E"] for p_ in pts]),
                        torque_mean_Nm=np.asarray([p_["torque_mean_Nm"] for p_ in pts]),
                        angles_deg=np.asarray(wf["angles_deg"]))
    run.files["iron_loss_npz"] = str(run.dir / "iron_loss_waveforms.npz")
    for p_ in pts:
        p_.pop("B1_element", None)
        p_.pop("Bpeak_element", None)


EXPERIMENTS = {"dq_map": dq_map, "efficiency_map": efficiency_map}
