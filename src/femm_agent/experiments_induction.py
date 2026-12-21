"""Induction-machine experiment: torque, rotor loss and stator quantities against slip at constant
stator current (pure Python over ``link.call``; same result shape as :mod:`femm_agent.experiments`).

The model is the rotor-frame, standstill, time-harmonic cage model of
:func:`femm_agent.templates_induction.build_induction` (any model drawn the same way works: three
series stator circuits, a rotor block group for the torque, the bar group for the rotor loss). Per
slip ``s`` the problem frequency is set to the slip frequency ``s f`` and the circuits carry the
balanced peak phasors ``I, I e^{-j120}, I e^{+j120}``; FEMM returns time-averaged torque (weighted
stress tensor, block integral 22) and losses (block integrals 4 / 6).

Three routes to the same air-gap power, ``omega_sync = 2 pi f / p``:

* torque route    ``P_ag = T omega_sync`` (WST torque on the rotor groups),
* loss route      ``P_ag = P_bar / s`` (rotor bar losses, block integral 4), the classical
  ``P_rotor_copper = s P_ag``; the check ``airgap_power_balance`` compares ``T omega_sync s`` with
  ``P_bar`` (5 %),
* flux route      ``P_ag = sum_k 1/2 Re(j omega psi_k conj(I_k))`` from the stator flux linkages
  (reported as ``torque_from_flux_linkage_Nm``, not checked).

Stator side at the supply frequency (end-winding leakage and end-ring effects are not in a 2D model):
``V_k = R I_k + j omega psi_k`` with ``R = Re((V_fem - j omega_s psi_fem) / I)`` from FEMM's circuit
voltage at the slip frequency, ``Z = V / I``, power factor ``cos(arg Z)``.

Slip 0 cannot be solved as a 0 Hz time-harmonic problem (FEMM switches to magnetostatics); it is
solved time-harmonic at ``SLIP_ZERO * f`` instead (row ``slip`` 0, ``slip_frequency_Hz`` the value
used) so that it is the same frozen-rotor, time-averaged quantity as the other rows. No bar current
flows there, so the torque left is the weighted-stress-tensor error of the air-gap mesh plus the
slot interaction of the frozen rotor position (measured on the induction template: 1.1 % of the peak
torque with a 0.2 mm gap mesh, 0.35 % with the default 0.15 mm, 0.05 % with 0.1 mm).
"""
from __future__ import annotations

import math
from typing import Any, Sequence

from . import estimate, health, plotting
from .experiments_core import (BI_LOSS_RES, BI_LOSS_TOTAL, BI_TORQUE, ExperimentInputError, Run, _named,
                               _restore_currents, as_float)
from .templates_induction import phase_currents

SLIP_ZERO = 1e-6          # slip used for a requested slip of 0 (FEMM: 0 Hz means magnetostatic)
DEFAULT_SLIPS = (0.0, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.5, 1.0)


def _check_slips(slips: Sequence[float] | None) -> list[float]:
    if slips is None:
        return list(DEFAULT_SLIPS)
    try:
        vals = [float(s) for s in slips]
    except (TypeError, ValueError):
        raise ExperimentInputError(f"slips must be numbers, got {slips!r}",
                                   "Pass slips as a list, e.g. [0, 0.01, 0.02, 0.05, 0.1, 0.5, 1].") from None
    if not vals:
        raise ExperimentInputError("slips is empty", "Pass at least one slip, e.g. [0, 0.02, 0.05, 1].")
    bad = [s for s in vals if not math.isfinite(s) or s < 0]
    if bad:
        raise ExperimentInputError(f"slips must be finite and >= 0, got {bad}",
                                   "Use 0 <= s (0 = synchronous, 1 = standstill, > 1 = plugging); the generating "
                                   "region s < 0 is not supported by this experiment.")
    if len(set(vals)) != len(vals):
        raise ExperimentInputError(f"slips must be distinct, got {vals}", "Remove the repeated values.")
    return vals


_ANGLES_HINT = ("Pass mechanical degrees, e.g. rotor_angles=[0, 3.214, 6.429, 9.643] (quarters of one bar pitch "
                "of 28 bars; the induction template returns rotor_angles_one_pitch).")


def _check_angles(angles: Sequence[float] | None) -> list[float]:
    if angles is None:
        return [0.0]
    try:
        vals = [float(a) for a in angles]
    except (TypeError, ValueError):
        raise ExperimentInputError(f"rotor_angles must be numbers, got {angles!r}", _ANGLES_HINT) from None
    if not vals or any(not math.isfinite(a) for a in vals) or len(set(vals)) != len(vals):
        raise ExperimentInputError(f"rotor_angles must be a non-empty list of distinct finite angles, got {vals}",
                                   _ANGLES_HINT)
    return vals


def single_maximum(slips: Sequence[float], torques: Sequence[float], rel_tol: float = 1e-3) -> dict:
    """Health rule (pure): over the motoring samples 0 < s <= 1 sorted by slip, the torque is positive
    and rises to one maximum, then falls (no second hump). Differences smaller than ``rel_tol`` x peak
    count as flat. Not applicable with fewer than three motoring samples."""
    name = "torque_slip_single_maximum"
    pts = sorted((s, t) for s, t in zip(slips, torques) if 0 < s <= 1)
    if len(pts) < 3:
        return health.not_applicable(name, "fewer than three slips in 0 < s <= 1")
    ts = [t for _, t in pts]
    peak = max(ts)
    k = ts.index(peak)
    eps = rel_tol * abs(peak)
    rises = all(ts[i + 1] >= ts[i] - eps for i in range(k))
    falls = all(ts[i + 1] <= ts[i] + eps for i in range(k, len(ts) - 1))
    positive = all(t > 0 for t in ts)
    ok = rises and falls and positive
    where = "inside" if 0 < k < len(ts) - 1 else ("at the smallest slip" if k == 0 else "at the largest slip")
    msg = (f"peak {peak:.6g} N*m at s = {pts[k][0]:g} ({where} the sampled range); "
           f"{'rises then falls' if rises and falls else 'more than one maximum'}"
           f"{'' if positive else '; torque not positive everywhere in 0 < s <= 1'}")
    if ok and where != "inside":
        msg += "; the maximum is at an end of the sample: add slips beyond it to locate it"
    return health._check(name, ok, pts[k][0], None, rel_tol, msg, peak_torque_Nm=peak)


FROZEN_POSITION_HINT = ("pass rotor_angles over one bar pitch (the induction template's rotor_angles_one_pitch, "
                        "e.g. [0, 3.214, 6.429, 9.643] deg for 28 bars) to average the rotor positions; the balance "
                        "is a hard check only then")


def flux_balance(psis: Sequence[complex], tolerance: float = 0.03, name: str = "three_phase_flux_balance",
                 averaged: bool = True) -> dict:
    """Health rule (pure): the stator flux-linkage magnitudes of a balanced current set agree:
    (max - min) / mean <= tolerance.

    ``averaged=False`` (one frozen rotor position): a spread above the tolerance is reported as
    informational (``ok = None``) with the value and :data:`FROZEN_POSITION_HINT`, not as a FAIL. At
    high slip the stator flux is mostly slot leakage, which depends on where the bars sit under each
    phase's slots (measured 4.9 / 12.6 / 18.5 % at s = 0.2 / 0.5 / 1 on 36 slots / 28 bars at one
    position, 0.3-0.7 % averaged over four positions, docs/femm5-facts.md)."""
    mags = [abs(complex(p)) for p in psis]
    mean = sum(mags) / len(mags) if mags else 0.0
    if mean == 0:
        return health.not_applicable(name, "no flux linkage")
    spread = (max(mags) - min(mags)) / mean
    ok = spread <= tolerance
    head = f"|psi| = {', '.join(f'{m:.6g}' for m in mags)} Wb, spread {spread:.2%} of the mean"
    if ok:
        return health._check(name, True, spread, 0.0, tolerance, head)
    if not averaged:
        return health._check(name, None, spread, 0.0, tolerance,
                             f"informational (one frozen rotor position): {head}, above {tolerance:.0%}. At high slip "
                             "the stator flux is mostly slot leakage and depends on the rotor position; "
                             + FROZEN_POSITION_HINT, hint=FROZEN_POSITION_HINT)
    return health._check(name, False, spread, 0.0, tolerance,
                         f"{head}; unbalanced winding or circuits, or too few rotor_angles across one bar pitch")


def torque_vs_slip(link, slips: Sequence[float] | None = None, *, frequency: float = 50.0,
                   current: float | None = None, poles: int | None = None, pole_pairs: int | None = None,
                   circuits: Sequence[str] = ("A", "B", "C"), rotor_groups: Sequence[int] = (1, 4),
                   bar_groups: Sequence[int] = (4,), rotor_angles: Sequence[float] | None = None,
                   center: Sequence[float] = (0.0, 0.0), out_dir=None, restore_path=None,
                   solve_timeout: float | None = 600.0, tag: str | None = None) -> dict:
    """Torque-slip curve of a cage induction machine at constant stator current (see the module doc).

    ``slips`` (default 0 ... 1, ten points) >= 0, ``frequency`` supply Hz, ``current`` peak phase
    current in A (None: the magnitude of the model's current in ``circuits[0]``), ``poles`` (2p,
    preferred) or ``pole_pairs`` (p), exactly one. ``rotor_groups``: rotor iron + bars (WST torque,
    rotor losses); ``bar_groups``: the bars (resistive loss). Defaults fit the ``induction`` template.

    ``rotor_angles`` (mechanical degrees, default [0] = as drawn): solve every slip at each rotor
    position (``rotor_groups`` rotated about ``center`` and re-meshed; all rotor geometry must be in
    those groups) and average torque, losses and circuit phasors. A frozen rotor sees the stator
    slots at one position only: at high slip, where the stator flux is mostly slot leakage, the
    three phase flux linkages then differ (measured 18 % at s = 1 on 36 slots / 28 bars, 0.7 % when
    averaged over four positions across one bar pitch, docs/femm5-facts.md); e.g.
    ``[0, 1/4, 1/2, 3/4] x 360 / rotor_bars``. Cost: len(rotor_angles) x len(slips) solves.

    Rows: slip, slip_frequency_Hz, torque_Nm (WST), torque_from_bar_loss_Nm (P_bar / (s omega_sync)),
    torque_from_flux_linkage_Nm, bar_loss_W, rotor_loss_W (block integral 6 on rotor_groups),
    psi_A/B/C_Wb (peak magnitudes), psi_per_A_H (|psi_A| / I), V_per_A_ohm (|Z| at the supply
    frequency), power_factor, R_phase_ohm. Checks per slip: airgap_power_balance (T omega_sync s vs
    P_bar, 5 %), three_phase_flux_balance (3 %; a hard check only with two or more ``rotor_angles``,
    informational with ``ok = None`` at a single frozen position, where slot leakage unbalances the
    phases at high slip); over the curve: torque_zero_at_synchronous (|T(0)| <= 1 % of the peak, when
    0 is in slips), torque_slip_single_maximum. Rotor position, frequency and currents are restored at
    the end.

    The air-gap power balance drifts negative with slip on the 36 / 28 default (+0.6 % at s = 0.05,
    -4.4 % at s = 1, inside the 5 % tolerance). A likely explanation, not verified: the frozen-rotor
    model solves every stator space harmonic at the fundamental's slip, so slot-harmonic rotor
    currents add bar loss without the matching fundamental torque. Supporting measurements
    (docs/femm5-facts.md): the gap grows with slip, depends on the bar shape (closed bars -1.9 % at
    s = 1) and bar count (30 bars -11.7 %), and hardly on gap mesh, rotor position or saturation."""
    vals = _check_slips(slips)
    angles = _check_angles(rotor_angles)
    if not (isinstance(frequency, (int, float)) and math.isfinite(frequency) and frequency > 0):
        raise ExperimentInputError(f"frequency must be a positive number of Hz, got {frequency!r}",
                                   "Pass the supply frequency, e.g. frequency=50.")
    try:
        p = estimate.resolve_pole_pairs(poles, pole_pairs, "torque_vs_slip")
    except estimate.EstimateInputError as e:
        raise ExperimentInputError(str(e), e.hint) from None
    circuits = list(circuits)
    if len(circuits) != 3:
        raise ExperimentInputError(f"circuits must name the three stator phases, got {circuits}",
                                   "Pass circuits=['A', 'B', 'C'] (positive sequence order).")
    run = Run(link, "torque_vs_slip", out_dir, restore_path, solve_timeout, tag)
    ops = run.ops
    if any(angles):
        run.refuse_rotate_on_sector(center)
    run.warn_sector(center)
    run.require_circuits(circuits)
    run.require_groups(rotor_groups, "rotor_groups", need_labels=True)
    run.require_groups(bar_groups, "bar_groups", need_labels=True)
    if current is None:
        current = abs(run.circuit_currents().get(circuits[0], 0j))
    if not (isinstance(current, (int, float)) and math.isfinite(current) and current > 0):
        raise ExperimentInputError(f"the stator current must be > 0 A, got {current!r}",
                                   "Pass current=<peak phase current in A>, or set the circuit currents in the model.")
    current = float(current)
    hdr = run.model.header
    units = run.model.units
    ptype = "axi" if run.model.problem_type == "axisymmetric" else "planar"
    prec = float(hdr.get("Precision", 1e-8))
    depth = float(hdr.get("Depth", 1))
    minang = float(hdr.get("MinAngle", 30))
    acs = int(hdr.get("ACSolver", 0) or 0)
    f0 = float(hdr.get("Frequency", 0) or 0)
    omega = 2 * math.pi * frequency
    w_sync = omega / p
    cur = dict(zip(circuits, phase_currents(current).values()))
    # per slip: sums over the rotor positions of torque, bar loss, rotor loss and the circuit phasors
    acc = [{"T": 0.0, "Pb": 0.0, "Pr": 0.0, "psi": dict.fromkeys(circuits, 0j), "V": dict.fromkeys(circuits, 0j)}
           for _ in vals]
    turned = 0.0
    cx, cy = center
    try:
        for c in circuits:
            ops.set_current(c, cur[c])
        for ang in angles:
            if ang != turned:
                ops.rotate_groups(rotor_groups, ang - turned, cx, cy)
                turned = ang
            for k, s in enumerate(vals):
                fs = (s if s > 0 else SLIP_ZERO) * frequency
                ops.call("mi_probdef", fs, units, ptype, prec, depth, minang, acs)
                ops.solve()
                a = acc[k]
                t_k = as_float(ops.block_integral(BI_TORQUE, rotor_groups))
                pb_k = as_float(ops.block_integral(BI_LOSS_RES, bar_groups))
                pr_k = as_float(ops.block_integral(BI_LOSS_TOTAL, rotor_groups))
                a["T"] += t_k
                a["Pb"] += pb_k
                a["Pr"] += pr_k
                psi_k = {}
                for c in circuits:
                    cp = ops.circuit(c)
                    psi_k[c] = cp["flux"]
                    a["psi"][c] += cp["flux"]
                    a["V"][c] += cp["voltage"]
                # progress: this solve (one slip at one rotor position), named like the result columns
                run.step({"slip": s, "slip_frequency_Hz": fs, "rotor_angle_deg": ang, "torque_Nm": t_k,
                          "torque_from_bar_loss_Nm": pb_k / (s * w_sync) if s > 0 else None, "bar_loss_W": pb_k,
                          "rotor_loss_W": pr_k, **{f"psi_{c}_Wb": abs(psi_k[c]) for c in circuits}},
                         len(angles) * len(vals))
    finally:
        if turned:
            ops.rotate_groups(rotor_groups, -turned, cx, cy)
        ops.call("mi_probdef", f0, units, ptype, prec, depth, minang, acs)
        _restore_currents(run)
    n = len(angles)
    rows: list[list] = []
    for s, a in zip(vals, acc):
        fs = (s if s > 0 else SLIP_ZERO) * frequency
        ws = 2 * math.pi * fs
        torque, p_bar, p_rot = a["T"] / n, a["Pb"] / n, a["Pr"] / n
        psi = {c: a["psi"][c] / n for c in circuits}
        volt = {c: a["V"][c] / n for c in circuits}
        p_ag_flux = sum(0.5 * (1j * omega * psi[c] * cur[c].conjugate()).real for c in circuits)
        c0 = circuits[0]
        r_ph = ((volt[c0] - 1j * ws * psi[c0]) / cur[c0]).real
        z = (r_ph * cur[c0] + 1j * omega * psi[c0]) / cur[c0]
        pf = math.cos(math.atan2(z.imag, z.real))
        t_loss = p_bar / (s * w_sync) if s > 0 else None
        rows.append([s, fs, torque, t_loss, p_ag_flux / w_sync, p_bar, p_rot] + [abs(psi[c]) for c in circuits]
                    + [abs(psi[c0]) / current, abs(z), pf, r_ph])
        tag_s = f"s={s:g}"
        run.checks.append(_named(flux_balance([psi[c] for c in circuits], averaged=n > 1),
                                 f"three_phase_flux_balance[{tag_s}]"))
        if s > 0:
            run.checks.append(health.force_consistency(torque * w_sync * s, p_bar, "T omega_sync s", "bar loss", 0.05,
                                                       name=f"airgap_power_balance[{tag_s}]"))
    torques = [r[2] for r in rows]
    peak = max(torques, key=abs)
    if 0.0 in vals:
        t0 = rows[vals.index(0.0)][2]
        rel = abs(t0) / abs(peak) if peak else 0.0
        run.checks.append(health._check("torque_zero_at_synchronous", rel <= 0.01, rel, 0.0, 0.01,
                                        f"|T(s=0)| = {abs(t0):.4g} N*m = {rel:.2%} of the peak {abs(peak):.4g} N*m "
                                        "(no bar current flows at s = 0: what is left is gap-mesh error of the stress "
                                        "tensor plus frozen-position slot interaction; refine mesh_gap)"))
    sm = single_maximum(vals, torques)
    run.checks.append(sm)
    cols = ["slip", "slip_frequency_Hz", "torque_Nm", "torque_from_bar_loss_Nm", "torque_from_flux_linkage_Nm",
            "bar_loss_W", "rotor_loss_W"] + [f"psi_{c}_Wb" for c in circuits] + [
            "psi_per_A_H", "V_per_A_ohm", "power_factor", "R_phase_ohm"]
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    k_pk = max(order, key=lambda i: torques[i])
    summary: dict[str, Any] = {
        "peak_torque_Nm": torques[k_pk], "slip_at_peak": vals[k_pk], "synchronous_speed_rpm": 60 * frequency / p,
        "omega_sync_rad_s": w_sync, "current_A_peak": current, "frequency_Hz": frequency, "pole_pairs": p,
        "slip_zero_solved_at": SLIP_ZERO if 0.0 in vals else None, "rotor_angles_deg": angles,
        "notes": ("frozen rotor, time-harmonic at the slip frequency; torque and losses are time averages"
                  + (f" and averages over {n} rotor positions" if n > 1 else " at one rotor position")
                  + "; stator voltage and power factor at the supply frequency without end-winding leakage")}
    xs = [vals[i] for i in order]
    plots = [("torque", lambda pth: plotting.plot_curves(
        pth, xs, {"WST torque": [torques[i] for i in order],
                  "bar loss / (s w_sync)": [rows[i][3] if rows[i][3] is not None else float("nan") for i in order]},
        title="Torque vs slip at constant current", xlabel="slip", ylabel="torque (N m)",
        dashed=("bar loss / (s w_sync)",)))]
    return run.finish({"slips": vals, "frequency": frequency, "current": current, "pole_pairs": p,
                       "circuits": circuits, "rotor_groups": list(rotor_groups), "bar_groups": list(bar_groups),
                       "rotor_angles": angles, "center": list(center)},
                      cols, rows, summary, plots)
