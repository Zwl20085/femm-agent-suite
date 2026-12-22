"""Parametric squirrel-cage induction machine drawn over the FEMM command protocol (registered in
:mod:`femm_agent.templates` as ``induction``; the slip sweep is :mod:`femm_agent.experiments_induction`).

Modelling (the standard FEMM approach for a cage rotor, as in D. Meeker's induction-motor example):

* **Rotor frame, standstill.** The rotor is drawn at standstill and the problem is time-harmonic at
  the *slip* frequency ``f_s = s f``. Seen from the rotor, the stator MMF of a balanced three-phase
  current set rotates at the slip speed, so the stator circuits carry the supply current phasors
  ``I, I e^{-j120}, I e^{+j120}`` (peak) at ``f_s``. Phase and amplitude of each phasor are the same
  in both frames, so flux linkages and the stator-side impedance at the supply frequency follow from
  the same solution (:mod:`femm_agent.experiments_induction`).
* **Bars.** Each bar is its own block of a solid, non-magnetic conductor (``'Rotor bar'``, the
  conductivity ``bar_conductivity / (1 + end_ring_factor)`` MS/m) in *no* circuit. FEMM then sets
  ``J = -j omega_s sigma A`` in the bar with no voltage-gradient term: every bar has zero voltage
  across its ends, i.e. all bars are shorted at both ends by perfectly conducting end rings. Each bar
  current is free (eddy currents and deep-bar effect included); the bar currents add to zero because
  the cage sees a balanced travelling field (measured: docs/femm5-facts.md).
* **Neglected:** end-ring resistance (unless ``end_ring_factor`` > 0: the referred end-ring resistance
  as a fraction of the bar resistance is lumped into the bar conductivity, which also scales the
  deep-bar effect slightly wrongly), end-ring and end-winding leakage inductance, skew, rotor motion
  harmonics (slot-harmonic torques), iron losses beyond FEMM's lamination model, mechanical losses.
  The stator coils are stranded (multi-turn) regions: no eddy currents in them.

Group numbers as in the PM templates: rotor iron 1, stator iron 2, stator coils 3, bars 4. Phase A's
axis is at 0 mechanical degrees (:func:`femm_agent.winding.design`); a positive sequence A-B-C
rotates counter-clockwise, so motoring torque (0 < s <= 1) is positive (WST torque, counter-clockwise
about the origin, docs/femm5-facts.md).
"""
from __future__ import annotations

import cmath
import math
from typing import Any

from . import estimate
from .benchmarks import _circle, _draw_slotted_stator, _label, _material, _rot, _save
from .templates_pm import MIN_CORE, MIN_FEATURE, MIN_WEB, GeometryError, _turns_per_layer, stator_checks, winding_for
from .units import MU0

BAR_MATERIAL = "Rotor bar"
GROUPS = {"rotor": 1, "stator": 2, "coils": 3, "bars": 4}


# ----------------------------------------------------------------------------- pure helpers

def phase_currents(current: float) -> dict[str, complex]:
    """Balanced positive-sequence peak phasors I, I e^{-j120}, I e^{+j120} for circuits A, B, C."""
    return {"A": complex(current, 0.0), "B": cmath.rect(current, -2 * math.pi / 3),
            "C": cmath.rect(current, 2 * math.pi / 3)}


def rotor_checks(*, rotor_or: float, rotor_bars: int, bar_type: str, bridge: float, bar_w: float, bar_depth: float,
                 bar_open: float) -> list[tuple[str, str]]:
    """Problems of the cage rotor as (message, hint): parallel-sided bars of ``bar_w`` x ``bar_depth``
    whose top is ``bridge`` below the rotor surface; 'semi-closed' bars have an air opening of
    ``bar_open`` through the bridge."""
    out = []
    if bridge < MIN_FEATURE:
        # measured (FEMM 5, build 06Oct2026, default induction model): bridge 0.02 mm fails to mesh ("a region
        # has no material assigned") for closed and semi-closed bars, 0.05 mm meshes; MIN_FEATURE is the
        # smallest web the validators accept anywhere
        out.append((f"bridge {bridge} mm is thinner than {MIN_FEATURE} mm (the smallest web the templates draw; "
                    "FEMM fails to mesh bridges of a few hundredths of a millimetre)",
                    f"Use bridge >= {MIN_FEATURE} mm."))
    x_t = rotor_or - bridge
    x_b = x_t - bar_depth
    if x_b < MIN_CORE:
        out.append((f"bars reach the rotor centre: bar bottom radius {x_b:.3f} mm (rotor_or - bridge - bar_depth)",
                    "Reduce bar_depth or bridge, or increase rotor_or."))
        return out
    corner = math.hypot(x_t, bar_w / 2)      # the flat bar top is a chord: its corners are the outermost points
    if rotor_or - corner < MIN_WEB:
        out.append((f"bar corners reach radius {corner:.3f} mm, out of the rotor surface at {rotor_or} mm (bridge {bridge} "
                    f"mm is too thin for bar_w {bar_w} mm)", "Increase bridge or reduce bar_w."))
    tooth = 2 * math.pi * x_b / rotor_bars - bar_w
    if tooth < MIN_FEATURE:
        out.append((f"rotor teeth vanish: tooth width {tooth:.3f} mm at the bar bottom (radius {x_b:.3f} mm, "
                    f"{rotor_bars} bars of {bar_w} mm)", "Reduce bar_w, bar_depth or rotor_bars."))
    if bar_type == "semi-closed":
        if bar_open >= bar_w:
            out.append((f"bar_open {bar_open} mm must be narrower than the bar (bar_w {bar_w} mm)",
                        "Use bar_open < bar_w, or bar_type='closed'."))
        pitch = 2 * math.pi * rotor_or / rotor_bars
        if bar_open >= pitch - MIN_FEATURE:
            out.append((f"bar_open {bar_open} mm leaves no rotor tooth tip (bar pitch {pitch:.3f} mm at the surface)",
                        "Reduce bar_open or rotor_bars."))
    return out


def magnetising_inductance(*, radius_m: float, length_m: float, gap_eff_m: float, pole_pairs: int,
                           turns_per_phase: float, kw1: float) -> float:
    """Three-phase magnetising inductance (H, per phase, the rotating-field value):
    L_m = 3/2 * 4 mu0 R L (kw1 N)^2 / (pi g' p^2), ideal iron, effective gap g' = Carter x g. From the
    fundamental MMF of one phase (4/pi) kw1 N i / (2p), gap B = mu0 F / g' and the flux per pole 2 B R L / p."""
    return 1.5 * 4 * MU0 * radius_m * length_m * (kw1 * turns_per_phase) ** 2 / (math.pi * gap_eff_m * pole_pairs ** 2)


def rotor_referred_resistance(*, bars: int, turns_per_phase: float, kw1: float, bar_length_m: float,
                              bar_area_m2: float, sigma_S_per_m: float) -> tuple[float, float]:
    """(bar resistance R_bar, rotor resistance referred to a stator phase R_r') in ohm, ideal end rings:
    R_r' = 4 m (kw1 N)^2 / Q_r * R_bar with m = 3 (cage = Q_r phases of 1/2 turn, kw = 1)."""
    r_bar = bar_length_m / (sigma_S_per_m * bar_area_m2)
    return r_bar, 12.0 * (kw1 * turns_per_phase) ** 2 / bars * r_bar


# ----------------------------------------------------------------------------- drawing

def _draw_cage(link, *, rotor_or: float, rotor_bars: int, bar_type: str, bridge: float, bar_w: float,
               bar_depth: float, bar_open: float, mesh_bar: float) -> float:
    """Rotor surface, bars (labels 'Rotor bar', group 4, no circuit) and, for semi-closed bars, their
    openings (air, part of the air-gap region). Bar k is centred on k * 360 / rotor_bars deg.
    Returns the radius of the bar bottoms."""
    pitch = 360.0 / rotor_bars
    x_t = rotor_or - bridge
    x_b = x_t - bar_depth
    hw = bar_w / 2
    if bar_type == "semi-closed":
        ho = bar_open / 2
        xs = math.sqrt(rotor_or * rotor_or - ho * ho)
        local = [(xs, -ho), (x_t, -ho), (x_t, -hw), (x_b, -hw), (x_b, hw), (x_t, hw), (x_t, ho), (xs, ho)]
        edges = ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (1, 6))
        open_ang = 2 * math.degrees(math.asin(ho / rotor_or))
    else:
        local = [(x_t, -hw), (x_b, -hw), (x_b, hw), (x_t, hw)]
        edges = ((0, 1), (1, 2), (2, 3), (3, 0))
        _circle(link, rotor_or, maxseg=1)
    for k in range(rotor_bars):
        P = [_rot(q, k * pitch) for q in local]
        for q in P:
            link.call("mi_addnode", *q)
        for a, b in edges:
            link.call("mi_addsegment", *P[a], *P[b])
    if bar_type == "semi-closed":
        for k in range(rotor_bars):
            link.call("mi_addarc", *_rot(local[7], k * pitch), *_rot(local[0], (k + 1) * pitch), pitch - open_ang, 1)
    for k in range(rotor_bars):
        _label(link, *_rot(((x_t + x_b) / 2, 0.0), k * pitch), BAR_MATERIAL, group=GROUPS["bars"], meshsize=mesh_bar)
    return x_b


# ----------------------------------------------------------------------------- builder

def build_induction(link, path: str, *, slots: int = 36, poles: int | None = None, pole_pairs: int | None = None,
                    layers: int = 2, coil_span: int | None = None, rotor_bars: int = 28,
                    bar_type: str = "semi-closed", rotor_or: float = 44.5, gap: float = 0.5,
                    stator_or: float = 75.0, slot_open: float = 2.0, tip_h: float = 1.0, slot_w: float = 4.0,
                    slot_depth: float = 14.0, bar_w: float = 3.5, bar_depth: float = 9.0, bridge: float = 0.5,
                    bar_open: float = 1.0, depth: float = 80.0, turns_per_slot: int = 30,
                    bar_conductivity: float = 34.45, end_ring_factor: float = 0.0, frequency: float = 50.0,
                    slip: float = 0.05, current: float = 4.0, steel: str = "M-19 14 mil", mesh_gap: float = 0.15,
                    mesh_bar: float = 1.0, mesh_iron: float = 2.5, mesh_coil: float = 2.0, smartmesh: bool = False,
                    precision: float = 1e-8) -> dict[str, Any]:
    """Planar three-phase squirrel-cage induction machine, inner rotor (mm), full machine.

    Defaults: 36 slots, 4 poles, double-layer full-pitch winding (q = 3, kw1 0.960), 30 turns per slot,
    28 semi-closed aluminium bars (34.45 MS/m, FEMM's 'Aluminum, 1100') of 3.5 x 9 mm, 0.5 mm air gap,
    80 mm stack, M-19 14 mil, 4 A peak phase current at 50 Hz and slip 0.05.

    The model is time-harmonic at the slip frequency ``slip * frequency`` with the rotor at
    standstill (rotor frame); see the module docstring for how bars and end rings are modelled and
    what is neglected. ``slip = 0`` builds a magnetostatic problem (FEMM has no 0 Hz time-harmonic
    solve); :func:`femm_agent.experiments_induction.torque_vs_slip` handles slip 0 itself.
    Groups: rotor iron 1, stator iron 2, coils 3, bars 4; torque = WST block integral 22 on [1, 4]
    (steady-state = time-average), bar losses = block integral 4 on [4]. Circuits A, B, C (series)
    carry the balanced peak phasors of ``current``."""
    p = 2 if poles is None and pole_pairs is None else estimate.resolve_pole_pairs(poles, pole_pairs,
                                                                                    "build_induction")
    w = winding_for(slots, p, layers, coil_span)
    tpl = _turns_per_layer(turns_per_slot, layers)
    Rs = rotor_or + gap
    probs = rotor_checks(rotor_or=rotor_or, rotor_bars=rotor_bars, bar_type=bar_type, bridge=bridge, bar_w=bar_w,
                         bar_depth=bar_depth, bar_open=bar_open)
    probs += stator_checks(slots, Rs, slot_open, tip_h, slot_w, slot_depth, stator_or, False)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    sigma_eff = bar_conductivity / (1.0 + end_ring_factor)
    f_slip = slip * frequency
    link.call("newdocument", 0)
    link.call("mi_probdef", f_slip, "millimeters", "planar", precision, depth, 30)
    link.call("mi_smartmesh", 1 if smartmesh else 0)
    for m in ("Air", "Copper"):
        link.call("mi_getmaterial", m)
    steel = _material(link, steel)
    link.call("mi_addmaterial", BAR_MATERIAL, 1, 1, 0, 0, sigma_eff, 0, 0, 1, 0, 0, 0, 0, 0)
    link.call("mi_addboundprop", "A=0", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    cur = phase_currents(current)
    for ph in ("A", "B", "C"):
        link.call("mi_addcircprop", ph, cur[ph] if f_slip > 0 else cur[ph].real, 1)

    # ---- stator
    x_bot = _draw_slotted_stator(link, slots=slots, bore=Rs, slot_open=slot_open, tip_h=tip_h, slot_w=slot_w,
                                 slot_depth=slot_depth, offset=w["slot_offset_deg"], sides=w["layout"], turns=tpl,
                                 mesh_coil=mesh_coil)
    _circle(link, stator_or, maxseg=3, bdry="A=0", group=GROUPS["stator"])
    _label(link, (x_bot + stator_or) / 2, 0.0, steel, group=GROUPS["stator"], meshsize=mesh_iron)

    # ---- rotor
    x_b = _draw_cage(link, rotor_or=rotor_or, rotor_bars=rotor_bars, bar_type=bar_type, bridge=bridge, bar_w=bar_w,
                     bar_depth=bar_depth, bar_open=bar_open, mesh_bar=mesh_bar)
    _label(link, 0.0, 0.0, steel, group=GROUPS["rotor"], meshsize=mesh_iron)
    for mode in (0, 1, 3):              # rotor nodes, segments, arcs -> group 1 (bar labels stay in group 4)
        link.call("mi_clearselected")
        link.call("mi_selectcircle", 0, 0, rotor_or + gap / 4, mode)
        link.call("mi_setgroup", GROUPS["rotor"])
    link.call("mi_clearselected")
    _label(link, rotor_or + gap / 2, 0.0, "Air", meshsize=mesh_gap)
    _save(link, path)

    # ---- analytic reference
    n_ph = turns_per_slot * slots / 3 / 2
    kc_s = estimate.carter_coefficient(2 * math.pi * Rs / slots, slot_open, gap)
    kc_r = (estimate.carter_coefficient(2 * math.pi * rotor_or / rotor_bars, bar_open, gap)
            if bar_type == "semi-closed" else 1.0)
    g_eff = kc_s * kc_r * gap * 1e-3
    r_g = (rotor_or + gap / 2) * 1e-3
    lm = magnetising_inductance(radius_m=r_g, length_m=depth * 1e-3, gap_eff_m=g_eff, pole_pairs=p,
                                turns_per_phase=n_ph, kw1=w["kw1"])
    b1 = MU0 / g_eff * 1.5 * (4 / math.pi) * w["kw1"] * n_ph / (2 * p) * current
    r_bar, r_r = rotor_referred_resistance(bars=rotor_bars, turns_per_phase=n_ph, kw1=w["kw1"],
                                           bar_length_m=depth * 1e-3, bar_area_m2=bar_w * bar_depth * 1e-6,
                                           sigma_S_per_m=sigma_eff * 1e6)
    omega = 2 * math.pi * frequency
    s_max = r_r / (omega * lm)
    est = {"carter": kc_s * kc_r, "carter_stator": kc_s, "carter_rotor": kc_r, "turns_per_phase": n_ph,
           "winding_factor": w["kw1"], "magnetising_inductance_H": lm, "gap_B1_peak_T_at_s0": b1,
           "psi_phase_peak_Wb_at_s0": lm * current, "bar_resistance_ohm": r_bar, "rotor_resistance_referred_ohm": r_r,
           "slip_at_max_torque_current_fed": s_max, "torque_max_current_fed_upper_Nm": 0.75 * p * lm * current ** 2,
           "synchronous_speed_rpm": 60 * frequency / p,
           "tolerance": {"magnetising_inductance_H": 0.15, "psi_phase_peak_Wb_at_s0": 0.15},
           "notes": ("L_m from the fundamental gap MMF with ideal iron and the effective gap g' = kc_s kc_r g "
                     "(magnetising_inductance); FEM flux linkage at s -> 0 = L_m I plus stator slot / differential "
                     "leakage minus the iron MMF drop, hence the 15 % tolerance on L_m and psi. slip_at_max_torque "
                     "(R_r' / (omega L_m)) and torque_max (3/4 p L_m I^2, rotor leakage L_lr = 0) are upper-bound "
                     "orientation values without a tolerance: rotor slot leakage (bridge / opening), the deep-bar "
                     "effect and saturation are not in them")}
    return {
        "kind": "induction", "path": str(path), "units": "millimeters", "depth_mm": depth, "slots": slots,
        "pole_pairs": p, "poles": 2 * p, "circuits": ["A", "B", "C"], "turns_per_slot": turns_per_slot,
        "layers": w["layers"], "coil_span": w["coil_span"], "slot_phases": w["layout"],
        "slot_angles_deg": w["slot_angles_deg"],
        "winding": {k: w[k] for k in ("q", "q_fraction", "t", "method", "kw1", "kw", "slot_offset_deg")},
        "groups": dict(GROUPS), "rotor_groups": [1, 4], "torque_groups": [1, 4], "bar_groups": [4],
        "stator_groups": [2, 3], "center": [0.0, 0.0], "rotor_bars": rotor_bars, "bar_type": bar_type,
        "bar_material": BAR_MATERIAL, "bar_conductivity_MS_per_m": bar_conductivity,
        "bar_conductivity_effective_MS_per_m": sigma_eff, "end_ring_factor": end_ring_factor,
        "frequency_Hz": frequency, "slip": slip, "slip_frequency_Hz": f_slip, "current_A_peak": current,
        "phase_currents_A": {k: {"re": v.real, "im": v.imag} for k, v in cur.items()},
        "steel": steel, "radii_mm": {"rotor": rotor_or, "bar_top": rotor_or - bridge, "bar_bottom": x_b, "bore": Rs,
                                     "slot_bottom": x_bot, "outer": stator_or},
        "bar_pitch_deg": 360.0 / rotor_bars,
        "slip_test": {"frequency": frequency, "poles": 2 * p, "current": current, "circuits": ["A", "B", "C"],
                      "rotor_groups": [1, 4], "bar_groups": [4]},
        "rotor_angles_one_pitch": [k * 360.0 / rotor_bars / 4 for k in range(4)],
        "modelling": ("rotor frame at standstill, time-harmonic at the slip frequency; bars = solid conductors in no "
                      "circuit (zero voltage per bar = perfectly conducting end rings; end_ring_factor lumps a "
                      "referred end-ring resistance into the bar conductivity); skew, end-ring / end-winding leakage, "
                      "slot-harmonic torques and mechanical losses neglected; stator coils stranded"),
        "estimate": est,
    }
