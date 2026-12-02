"""Experiment tools: standard magnetics tests run on the open model (each returns a table, files,
health checks and timings), plus benchmark-model builders for validation."""
from __future__ import annotations

import filecmp
import time
from pathlib import Path
from typing import Any, Callable

from .. import benchmarks, experiments, experiments_core, experiments_dqmap, experiments_induction, templates
from ..sessions import Session
from ._common import ToolContext, ToolInputError, envelope, run_tool

MAX_ROWS_INLINE = 120


def _need_magnetics(s: Session) -> None:
    if s.physics not in (None, "magnetics"):
        raise ToolInputError(f"experiments need a magnetics model, this session has {s.physics}",
                             "Open or create a magnetics document (femm_new_document(physics='magnetics')).")
    if s.physics is None:
        raise ToolInputError("no document is open in this session",
                             "Call femm_new_document(physics='magnetics') or femm_open(path), or femm_build_benchmark(kind).")


def _run(s: Session, fn: Callable[..., dict], **kw: Any) -> dict:
    """Run one experiment and make the session state truthful afterwards: `solved` only when the
    experiment left a solution of the restored model loaded (``left_solved``; None = the
    experiment's own last solve is still loaded, e.g. bh_check), and `checked` False either way
    (an experiment's health_summary covers its own rules, not femm_health_check)."""
    _need_magnetics(s)
    was_checked = s.checked
    started = time.time()
    s.checked = False            # from here on FEMM solves other geometries / currents
    try:
        res = fn(s.link, out_dir=s.work_dir / "experiments", restore_path=s.document, **kw)
    except Exception as e:
        if getattr(e, "tool_input", False):
            s.checked = was_checked  # refused before any solve: the loaded solution is untouched
            problem = _point_back(s, started)
            if problem:
                try:
                    e.hint = f"{getattr(e, 'hint', None) or ''} Also: {problem}".strip()
                except AttributeError:
                    pass
        else:
            s.solved = False         # failed mid-sweep: what is loaded (if anything) is not the saved model
        raise
    s.document = res.get("document") or s.document
    s.solved = res.get("left_solved") is not False
    s.checked = False
    s.notes.setdefault("experiments", []).append(res["files"]["json"])
    out = _compact(res)
    if not s.solved:
        out = {**out, "next": f"femm_solve(session={s.name!r})  # the final re-solve failed; nothing is loaded"}
    return out


def _point_back(s: Session, started: float) -> str | None:
    """After a pre-flight refusal: the experiment had saved FEMM's document as a working copy, so
    FEMM's current file is that copy. Point it back at the session document without rewriting it
    when the document on disk equals the copy byte for byte (close, re-open, reload the solution if
    one was loaded); only when they differ (unsaved edits) save the edits to the session document,
    which is what the next femm_solve would do anyway. Caveat of the byte compare: a session
    document FEMM did not write itself (hand-written, or saved by another FEMM build) never equals
    FEMM's re-save, so it may be re-saved unedited - same model, FEMM's formatting.

    Returns None on success, or a message when pointing back failed: the failure is recorded in
    ``s.notes['point_back_error']``, and when FEMM may have no document open any more (``mi_close``
    went through) the session is marked so (``physics`` None, ``solved`` False; ``document`` kept)
    and the message says to femm_open it again."""
    run = experiments_core.Run.last
    if (not s.document or run is None or run.t0 < started or run.ops.link is not s.link
            or run.restore_path != s.document):
        return None                  # refused before this experiment saved a working copy
    doc = str(s.document).replace("\\", "/")
    closed = False
    try:
        same = Path(doc).is_file() and filecmp.cmp(run.model_path, doc, shallow=False)
    except OSError:
        same = False
    try:
        if same:
            s.link.call("mi_close")
            closed = True
            s.link.call("opendocument", doc)
            if s.solved:
                try:
                    s.link.call("mi_loadsolution")
                except Exception:
                    s.solved = False
        else:
            s.link.call("mi_saveas", doc)
    except Exception as e:
        msg = f"pointing FEMM back at {doc} after the refusal failed ({type(e).__name__}: {e})"
        if closed:
            s.physics = None
            s.solved = False
            msg += f"; FEMM may have no document open: call femm_open(path={doc!r}) before continuing"
        else:
            msg += f"; FEMM's current file may be the working copy {run.model_path}: call femm_open(path={doc!r})"
        s.notes["point_back_error"] = msg
        return msg
    return None


def _compact(res: dict) -> dict:
    rows = res.get("rows") or []
    if len(rows) > MAX_ROWS_INLINE:
        step = -(-len(rows) // MAX_ROWS_INLINE)
        res = dict(res)
        res["rows"] = rows[::step]
        res["rows_note"] = f"{len(rows)} rows, every {step}th shown; full table in files.csv"
    return res


def register(mcp: Any, ctx: ToolContext) -> None:

    @mcp.tool()
    def femm_experiment_force_vs_position(groups: list[int], dx: float = 0.0, dy: float = 0.0, steps: int = 11,
                                          force_groups: list[int] | None = None,
                                          start_offset: list[float] | None = None, session: str = "main") -> dict:
        """Move `groups` by (dx, dy) problem units per step (not both 0), re-solve, record WST force (codes 18/19 on
        `force_groups`, default `groups`), coenergy and circuit flux linkages; health: WST vs virtual work
        dW'/ds. `position` (problem units) = distance moved along (dx, dy) from the model AS SAVED plus
        `start_offset` [ox, oy]; it is not an absolute coordinate and not the gap: if the motion opens the gap,
        gap = g0 + position (g0 = gap in the saved model; a two-gap armature has total gap 2 (g0 + position)).
        Moving parts need air around them and their own group (femm_set_group); a group with no objects is
        refused before any solve, listing the groups present. Axisymmetric: x = r, y = z. Afterwards the geometry
        is moved back and the model re-solved at the saved position (verified on FEMM 5 build 06Oct2026: B and
        force identical to the pre-experiment solve); result `left_solved` is true, or false with `next:
        femm_solve(...)` if that last solve failed. The session is left unchecked.
        Example: femm_experiment_force_vs_position(groups=[1], dy=0.25, steps=9). Returns rows
        [position, Fx, Fy, F_along_motion, F_virtual_work, coenergy, psi_*] and csv/json/png paths."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.force_vs_position, groups=groups, dx=dx, dy=dy,
                                                     steps=steps, force_groups=force_groups,
                                                     start_offset=tuple(start_offset or (0.0, 0.0))), need="document")

    @mcp.tool()
    def femm_experiment_torque_vs_angle(rotate_groups: list[int], start: float = 0.0, stop: float = 90.0,
                                        steps: int = 19, angles: list[float] | None = None,
                                        center: list[float] | None = None, method: str = "rotate",
                                        gap_boundary: str | None = None, torque_groups: list[int] | None = None,
                                        drive: dict | None = None, gap_side: str = "inner",
                                        session: str = "main") -> dict:
        """Rotor torque vs mechanical angle (degrees, end point included).

        method='rotate': rotates `rotate_groups` about `center` (default [0, 0]) each step and re-meshes;
        torque = WST block integral on `torque_groups` (default rotate_groups; exclude a rotor-side air
        layer from torque_groups). Needs an air layer split by a circle in the gap so the rotor can turn.
        method='age': the model has a FEMM 5 'Periodic Air Gap' boundary (BdryFormat 6) named
        `gap_boundary`; its rotor side is stepped and torque = mo_gapintegral (mesh never changes).
        `gap_side`: 'inner' (default; inner rotor, inner angle stepped) or 'outer' (outer rotor: outer
        angle stepped, torque = -mo_gapintegral, which is the inner side's torque); templates return it
        as air_gap_rotor_side.
        `drive` = {"circuits": ["A","B","C"], "poles": 4, "id": 0, "iq": 10, "theta0_deg": 0} ("poles" = 2p
        preferred, "pole_pairs": p accepted, exactly one)
        makes the phase currents follow the rotor (amplitude-invariant dq; theta_e = p*angle + theta0)
        and adds a mean-torque check against 3/2 p (psi_d iq - psi_q id)."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.torque_vs_angle, rotate_groups=rotate_groups,
                                                     angles=angles, start=start, stop=stop, steps=steps,
                                                     center=tuple(center or (0.0, 0.0)), method=method,
                                                     gap_boundary=gap_boundary, torque_groups=torque_groups,
                                                     drive=drive, gap_side=gap_side), need="document")

    @mcp.tool()
    def femm_experiment_cogging(rotate_groups: list[int], slots: int, poles: int | None = None, steps: int = 31,
                                periods: float = 1.0, center: list[float] | None = None, method: str = "rotate",
                                gap_boundary: str | None = None, torque_groups: list[int] | None = None,
                                pole_pairs: int | None = None, gap_side: str = "inner",
                                session: str = "main") -> dict:
        """Cogging torque: all circuit currents set to 0, torque over `periods` cogging periods
        (360/lcm(slots, poles) mech deg, `steps` samples incl. end point) and its harmonics.
        Give exactly one of `poles` (number of poles, 2p; preferred) or `pole_pairs` (p). `slots`
        and `poles` are full-machine counts. Same rotor options as femm_experiment_torque_vs_angle
        (including `gap_side`). Checks: zero mean, periodic end points, WST vs virtual work (rotate).
        Use at least 13 samples per cogging period: below that the virtual-work check is too coarse
        and fails (a warning says so). Currents are restored."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.cogging, rotate_groups=rotate_groups, slots=slots,
                                                     poles=poles, pole_pairs=pole_pairs, steps=steps, periods=periods,
                                                     center=tuple(center or (0.0, 0.0)), method=method,
                                                     gap_boundary=gap_boundary, torque_groups=torque_groups,
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_back_emf(rotate_groups: list[int], poles: int | None = None, pole_pairs: int | None = None,
                                 rpm: float = 1000.0, steps: int = 36,
                                 circuits: list[str] | None = None, center: list[float] | None = None,
                                 method: str = "rotate", gap_boundary: str | None = None,
                                 psi_estimate: float | None = None, gap_side: str = "inner",
                                 session: str = "main") -> dict:
        """Open-circuit back-EMF: flux linkage of each circuit (default all) over one electrical period
        (720/poles mech deg, `steps` samples), EMF = omega * dpsi/dtheta (spectral derivative),
        fundamental / THD / harmonics / line-line EMF / Ke. Currents are zeroed and restored.
        Give exactly one of `poles` (number of magnet poles, 2p; preferred) or `pole_pairs` (p).
        Example: femm_experiment_back_emf(rotate_groups=[1, 10], poles=4, rpm=1500).
        `psi_estimate` (Wb, peak) adds an analytic comparison (femm_estimate spm_flux_linkage_fundamental).
        On a 1/N sector model (periodic boundaries) rows and summary are as drawn and `full_machine`
        gives the full-machine values (flux linkage and EMF x N, within 0.05 %, measured on build 06Oct2026).
        method='rotate' is refused on a sector (use method='age' with gap_boundary). `gap_side` as in
        femm_experiment_torque_vs_angle ('outer' for an outer rotor on an air-gap element).
        (Renamed from femm_experiment_backemf in 0.2.0.)"""
        return run_tool(ctx, session, lambda s: _run(s, experiments.back_emf, rotate_groups=rotate_groups,
                                                     poles=poles, pole_pairs=pole_pairs, rpm=rpm, steps=steps,
                                                     circuits=circuits,
                                                     center=tuple(center or (0.0, 0.0)), method=method,
                                                     gap_boundary=gap_boundary, psi_estimate=psi_estimate,
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_inductance(circuits: list[str] | None = None, current: float = 1.0, dq: dict | None = None,
                                   currents: list[float] | None = None,
                                   torque_groups: list[int] | None = None, gap_boundary: str | None = None,
                                   center: list[float] | None = None, gap_side: str = "inner",
                                   session: str = "main") -> dict:
        """Inductance from flux linkage. Default: self/mutual matrix L_jk = (psi_j(I_k=current) - psi_j(0)) / current
        for `circuits` (default all) - subtracting the zero-current solve removes magnet flux. Linear
        models get an energy check (W = 1/2 L I^2).
        L(I) mode: currents=[1, 2, 5, 10] (A) excites each circuit alone at each current and returns rows
        [circuit, current_A, psi_Wb, L_secant_H, L_incremental_H] (secant (psi(I)-psi(0))/I, incremental
        dpsi/dI by finite differences including the 0 A point) plus csv/json/png.
        dq mode: dq = {"circuits": ["A","B","C"], "poles": 4, "theta0_deg": 0, "id": 5, "iq": 5} ("poles"
        = 2p preferred, "pole_pairs" accepted)
        at the present rotor position (theta0 = electrical angle of the d-axis from phase A) gives
        psi_pm, Ld, Lq, saliency and the dq torque, checked against the FEM torque on `torque_groups`
        (WST) or `gap_boundary` (air-gap element; `gap_side`='outer' negates it for an outer rotor).
        `center` (default [0, 0]) is the rotation centre used to detect a 1/N sector model (then
        `full_machine` holds the full-machine values)."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.inductance, circuits=circuits, current=current,
                                                     dq=dq, currents=currents, torque_groups=torque_groups,
                                                     gap_boundary=gap_boundary, center=tuple(center or (0.0, 0.0)),
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_ac_sweep(frequencies: list[float], circuits: list[str] | None = None,
                                 current: float | None = None, center: list[float] | None = None,
                                 session: str = "main") -> dict:
        """Time-harmonic frequency sweep (Hz): per frequency, circuit phasors (peak amplitudes) ->
        Z = V/I, R(f), L(f) = Im Z / omega, and losses (total / resistive / hysteresis) over all blocks.
        Check: 1/2 Re(V conj I) equals total losses. Other probdef settings are kept and the original
        frequency restored. `current` overrides every swept circuit's current. Conductors must have
        conductivity and the mesh must resolve the skin depth (femm_estimate skin_depth). `center` (default
        [0, 0]) is the rotation centre used to detect a 1/N sector model (`full_machine`: R, L x N)."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.ac_sweep, frequencies=frequencies,
                                                     circuits=circuits, current=current,
                                                     center=tuple(center or (0.0, 0.0))), need="document")

    @mcp.tool()
    def femm_experiment_parametric(cases: list[dict], outputs: list[dict], template: str | None = None,
                                   session: str = "main") -> dict:
        """Generic sweep: each case re-opens the saved base model, applies its setup, solves, collects outputs.
        case = {"name", "params": {...}, "commands": [{"command": "mi_modifycircprop", "args": ["A", 1, 5.0]}]}
        (pre-processor mi_/ei_/hi_/ci_ only). mi_modifycircprop propnum: 0 name, 1 current (A), 2 type (1 series,
        0 parallel). `template`: multi-line MicroPython run per case after the commands, formatted in the server
        with str.format(**params): double every literal brace ({{ }}) and give every {name} a key in params - a
        single brace or a missing key fails that case with KeyError in summary.errors (verified); the other
        cases still run. outputs: {"name", "kind": "point", "x", "y", "quantity": "B|Bx|By|A|H|mu|J"} |
        {"kind": "block", "code": 22, "groups": [1]} | {"kind": "circuit", "circuit": "A", "quantity":
        "flux|current|voltage|L|R"} | {"kind": "gap", "boundary": "AGE", "code": 0} | {"kind": "line",
        "points": [[x,y],...], "code": 3} | {"kind": "expr", "expression": "..."}. Rows are [case, params...,
        outputs...]; the plot x-axis is the first params key if numeric in every case. The model is reopened at
        the end."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.parametric, cases=cases, outputs=outputs,
                                                     template=template), need="document")

    @mcp.tool()
    def femm_experiment_bh_check(min_fraction: float = 0.2, session: str = "main") -> dict:
        """Permanent-magnet operating points: solves, then per magnet block label the mean and minimum
        flux density along its magnetisation direction (B_m), H_m, permeance coefficient Pc and B_m/Br.
        Flags demagnetisation risk when min B_m < min_fraction * Br. Labels with a magdir formula are
        skipped."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.bh_check, min_fraction=min_fraction),
                        need="document")

    @mcp.tool()
    def femm_experiment_torque_vs_slip(slips: list[float] | None = None, frequency: float = 50.0,
                                       current: float | None = None, poles: int | None = None,
                                       pole_pairs: int | None = None, circuits: list[str] | None = None,
                                       rotor_groups: list[int] | None = None, bar_groups: list[int] | None = None,
                                       rotor_angles: list[float] | None = None, center: list[float] | None = None,
                                       session: str = "main") -> dict:
        """Induction motor torque-slip curve at constant stator current, on a rotor-frame cage model
        (femm_template_build("induction"); its result `slip_test` holds these arguments). Per slip s (default
        [0, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.5, 1]; s >= 0) the problem is solved time-harmonic at
        s * `frequency` (supply Hz) with balanced peak phasors of `current` (A; null = the model's |I| of the
        first circuit) in `circuits` (default ["A", "B", "C"], positive sequence). Give exactly one of `poles`
        (2p) or `pole_pairs`. Torque = WST block integral 22 on `rotor_groups` (default [1, 4]: rotor iron +
        bars), bar loss = block integral 4 on `bar_groups` (default [4]). Rows: slip, slip_frequency_Hz,
        torque_Nm, torque_from_bar_loss_Nm (P_bar / (s w_sync)), torque_from_flux_linkage_Nm, bar_loss_W,
        rotor_loss_W, psi_A/B/C_Wb, psi_per_A_H, V_per_A_ohm, power_factor, R_phase_ohm (stator side at the
        supply frequency, no end-winding leakage). Checks: airgap_power_balance per slip (T w_sync s = bar
        loss, 5 %), three_phase_flux_balance (3 %), torque_zero_at_synchronous (slip 0 is solved at 1e-6 x
        frequency), torque_slip_single_maximum. `rotor_angles` (mech deg, e.g. the template's
        rotor_angles_one_pitch) averages every slip over rotor positions (rotate-and-remesh about `center`):
        a single frozen position unbalances the phases at high slip (slot leakage; 18 % at s = 1 on the
        default), so without `rotor_angles` the flux balance is informational (ok null + hint) and it is a
        hard check only when averaged. Example:
        femm_experiment_torque_vs_slip(poles=4, frequency=50, current=4). Frequency and currents restored."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_induction.torque_vs_slip, slips=slips, frequency=frequency, current=current, poles=poles,
            pole_pairs=pole_pairs, circuits=tuple(circuits or ("A", "B", "C")),
            rotor_groups=tuple(rotor_groups or (1, 4)), bar_groups=tuple(bar_groups or (4,)), rotor_angles=rotor_angles,
            center=tuple(center or (0.0, 0.0))),
            need="document")

    @mcp.tool()
    def femm_experiment_dq_map(i_max: float, poles: int | None = None, pole_pairs: int | None = None,
                               id_min: float | None = None, iq_max: float | None = None, n_id: int = 7, n_iq: int = 7,
                               positions: int = 3, span_deg_elec: float = 60.0, method: str = "age",
                               gap_boundary: str | None = None, gap_side: str = "inner",
                               rotate_groups: list[int] | None = None, torque_groups: list[int] | None = None,
                               center: list[float] | None = None, circuits: list[str] | None = None,
                               theta0_deg: float = 0.0, mirror: bool = True, slots: int | None = None,
                               max_solves: int | None = None,
                               session: str = "main") -> dict:
        """Flux-linkage map of a 3-phase PM machine: psi_d(id, iq), psi_q(id, iq) and torque on an
        n_id x n_iq grid, id from id_min (default -i_max) to 0, iq from 0 to iq_max (default i_max); amperes
        are PEAK phase current, amplitude-invariant dq, theta_e = p * rotor angle + theta0_deg (templates: 0,
        d-axis on phase A). Each point = mean over `positions` rotor angles spread over `span_deg_elec`
        (default 3 over 60 deg elec, one period of the dq ripple; a single position can be 11 % off).
        method='age' (default) turns the rotor side of air-gap boundary `gap_boundary` ('AGE' on the
        templates; `gap_side`='outer' for spm_outer) and reads the gap torque; method='rotate' rotates
        `rotate_groups` (WST torque on `torque_groups`). Give exactly one of `poles` (2p) or `pole_pairs`.
        iq < 0 is mirrored (psi_d even, psi_q odd) and verified at 2 points (mirror=False solves both signs).
        Checks: torque_dq_vs_fem (3/2 p (psi_d iq - psi_q id) vs FEM, 2 %), dq_symmetry_in_iq (2 %),
        dq_map_integrability (d psi_d/d iq = d psi_q/d id, 5 %). Cost: n_id * n_iq * positions + 6 solves
        (7 x 7: 153; ~0.2-0.7 s each on the templates). Returns psi_pm, incremental Ld/Lq, MTPA torque at
        i_max, files.map_npz (reuse: femm_experiment_efficiency_map(map_path=...)), plots. Example:
        femm_experiment_dq_map(i_max=12, poles=4, gap_boundary="AGE", slots=24). The planned solve count is
        refused above `max_solves` (default 2000) before anything is solved; a reused map carries its model's
        signature, sector factor and circuits."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_dqmap.dq_map, i_max=i_max, poles=poles, pole_pairs=pole_pairs, id_min=id_min,
            iq_max=iq_max, n_id=n_id, n_iq=n_iq, positions=positions, span_deg_elec=span_deg_elec, method=method,
            gap_boundary=gap_boundary, gap_side=gap_side, rotate_groups=tuple(rotate_groups or (1,)),
            torque_groups=torque_groups, center=tuple(center or (0.0, 0.0)),
            circuits=tuple(circuits or ("A", "B", "C")), theta0_deg=theta0_deg, mirror=mirror, slots=slots,
            max_solves=max_solves),
            need="document")

    @mcp.tool()
    def femm_experiment_efficiency_map(i_max: float, v_dc: float | None = None, v_max: float | None = None,
                                       r_phase: float | None = None, winding: dict | None = None,
                                       speed_max_rpm: float | None = None, iron_loss: str | dict | None = None,
                                       poles: int | None = None, pole_pairs: int | None = None,
                                       slots: int | None = None, n_speeds: int = 41, n_torques: int = 25,
                                       loss_grid: int = 3, loss_steps: int | None = None, mech_loss_W: float = 0.0,
                                       mech_loss_W_per_rpm: float = 0.0, map_path: str | None = None,
                                       torque_source: str = "dq", method: str = "age",
                                       gap_boundary: str | None = None, gap_side: str = "inner",
                                       rotate_groups: list[int] | None = None, n_id: int = 7, n_iq: int = 7,
                                       positions: int = 3, center: list[float] | None = None,
                                       theta0_deg: float = 0.0, max_solves: int | None = None,
                                       session: str = "main") -> dict:
        """Torque-speed envelope and efficiency ESTIMATE of a PM synchronous machine (motoring, steady
        state, sinusoidal currents) from a flux-linkage map: measured here (same options as
        femm_experiment_dq_map) or reused with `map_path` (a dq_map result's files.map_npz). Limits: `i_max`
        (peak phase A) and `v_dc` (v_max = v_dc/sqrt(3), linear SVPWM) or `v_max` (peak phase V). Phase
        resistance: `r_phase` (ohm) or `winding` = {turns_per_phase, slot_area_mm2, conductors_per_slot,
        stack_mm, end_length_mm, fill_factor?, temperature_c?} (DC estimate; the 2D model has no end
        winding, so end_length_mm is required). Every (speed, torque) uses the minimum-current point inside
        both limits: MTPA below base speed, field weakening and MTPV above. `iron_loss`: null = copper-loss-
        only map (labelled so); 'm19_femm_example' = coefficients of the FEMM 5 core-loss example
        (examples/mySPMLossScriptAGB.py, M-19, ch 143, ce 0.53); or {kh, ke, kex, source} in W/m^3 units.
        Iron loss needs method='age': loss_grid^2 operating points each swept over one electrical period
        (loss_steps rotor positions, default >= 24 and >= 3 Q/p: give `slots`), element B harmonics ->
        (kh f + ke f^2) B^2, interpolated over id-iq. Optional mechanical loss mech_loss_W + mech_loss_W_per_rpm
        * rpm. Returns rows per operating point (speed, torque, id, iq, |i|, |v|, pf, losses, efficiency,
        region MTPA/FW/MTPV), `envelope`, `mtpa`, summary (base speed, max speed or unbounded, peak torque /
        power / efficiency, loss model), `doubts` (always: estimate, neglected magnet/PWM/AC/stray loss) and
        plots (envelope, efficiency, trajectory, flux). The verdict is never PASS (loss models unvalidated).
        Example: femm_experiment_efficiency_map(i_max=12, v_dc=300, poles=4, slots=24, gap_boundary="AGE",
        r_phase=0.3, iron_loss="m19_femm_example"). Iron loss needs `slots` (or `loss_steps`); a `map_path`
        measured on another model (signature, sector factor, circuits or poles differ) is refused. Planned solves
        (map + loss sweeps) are checked against `max_solves` (default 2000) first. Regions: partial-load rows
        MTPA or FW; MTPV only on the envelope. Operating points minimise current, not loss; motoring only."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_dqmap.efficiency_map, i_max=i_max, v_dc=v_dc, v_max=v_max, r_phase=r_phase,
            winding=winding, speed_max_rpm=speed_max_rpm, iron_loss=iron_loss, poles=poles, pole_pairs=pole_pairs,
            slots=slots, n_speeds=n_speeds, n_torques=n_torques, loss_grid=loss_grid, loss_steps=loss_steps,
            mech_loss_W=mech_loss_W, mech_loss_W_per_rpm=mech_loss_W_per_rpm, map_path=map_path,
            torque_source=torque_source, method=method, gap_boundary=gap_boundary, gap_side=gap_side,
            rotate_groups=tuple(rotate_groups or (1,)), n_id=n_id, n_iq=n_iq, positions=positions,
            center=tuple(center or (0.0, 0.0)), theta0_deg=theta0_deg, max_solves=max_solves), need="document")

    @mcp.tool()
    def femm_build_benchmark(kind: str, path: str | None = None, params: dict | None = None,
                             session: str = "main") -> dict:
        """Build a validated benchmark model from scratch (new magnetics document, saved to `path`,
        default <work_dir>/<kind>.fem) and return its groups, circuits and analytic estimates:
        'ccore' (planar U-core + armature, groups armature=1 core=2 coil=3, circuit 'coil'),
        'coilgun' (axisymmetric coil + iron slug group 1), 'spm' (12-slot 4-pole surface PM machine;
        params {"sector": N} draws 1/N of it with (anti)periodic cut lines and an air-gap element, AGE
        route only, result `scale_to_full_machine` = N;
        params rotor_method='rotate'|'age', rotor groups [1,10] or AGE boundary 'AGE', circuits A/B/C),
        'round_wire' (copper wire in an A=0 circle for AC sweeps). `params` are the builder keyword
        arguments (e.g. {"gap": 0.5, "turns": 100}); see femm_agent.benchmarks."""
        def go(s: Session) -> Any:
            if kind not in benchmarks.BUILDERS:
                raise ToolInputError(f"unknown benchmark {kind!r}", f"Use one of {sorted(benchmarks.BUILDERS)}.")
            p = Path(path) if path else s.work_dir / f"{kind}.fem"
            if not p.is_absolute():
                p = s.work_dir / p
            p.parent.mkdir(parents=True, exist_ok=True)
            meta = benchmarks.BUILDERS[kind](s.link, p.as_posix(), **(params or {}))
            s.physics = "magnetics"
            s.document = p.as_posix()
            s.solved = False
            return meta
        return run_tool(ctx, session, go)

    @mcp.tool()
    def femm_template_list() -> dict:
        """List the parametric model templates (offline, no FEMM needed): name, family ('pm-machine',
        'induction-machine', 'actuator', 'inductor', 'transformer', 'conductor'), title and a one-line
        summary. Templates: ccore, coilgun, spm, round_wire (the validated benchmarks), ipm (interior-PM,
        flat or V magnets), spm_outer (outer-rotor surface PM), induction (squirrel-cage motor, rotor frame
        at the slip frequency; femm_experiment_torque_vs_slip), inductor_ei (gapped EI core), transformer
        (shell or core type, two windings), solenoid (axisymmetric plunger with frame and stop). Next:
        femm_template_describe(name) for the parameters, then femm_template_build(name, params)."""
        return envelope(templates.list_templates)

    @mcp.tool()
    def femm_template_describe(name: str) -> dict:
        """Parameter schema of one template (offline): units of the model, and per parameter its name,
        type (float / int / str / choice / bool), unit (mm, in, deg, A, Hz; '1' = dimensionless or a
        count; '-' = name, choice or flag), default, min / max (inclusive unless exclusive_min) or
        choices, nullable (null allowed, meaning in the description), one-line description and display
        group (stator, rotor, magnets, winding, materials, mesh, ...). Also `aliases` (e.g. pole_pairs
        -> poles) and what the build returns. Pass only the parameters you want to change to
        femm_template_build; the rest keep their defaults."""
        return envelope(lambda: templates.describe(name))

    @mcp.tool()
    def femm_template_build(name: str, params: dict | None = None, path: str | None = None,
                            session: str = "main") -> dict:
        """Build a model from a template in a new magnetics document, save it to `path` (default
        <work_dir>/<name>.fem) and return its metadata: groups, circuits, rotate_groups / torque_groups,
        air_gap_boundary and rotor_method (use them in the experiments), radii, the winding (slot
        phases, kw1), d_axis_angle_deg / theta0_deg (0 for the machine templates: d-axis on phase A at
        rotor angle 0, so drive={"poles": 2p, "theta0_deg": 0, ...}) and analytic `estimate` values
        with their tolerance. `params` are checked first (unknown names, types, ranges, geometry that
        does not fit, infeasible windings) and refused without touching FEMM; the result echoes the full
        `parameters` used. Lengths are in the template's units (mm; coilgun inches).
        Example: femm_template_build("ipm", {"layout": "flat", "poles": 6, "slots": 36, "magnet_w": 10}).
        The model is not solved: femm_solve, then femm_health_check (for ipm pass no rotor groups:
        torque comes from the air-gap element, femm_gap_results / experiments method='age')."""
        pre = envelope(lambda: templates.validate(name, params))
        if not pre["ok"]:
            return {"ok": False, "session": session, **{k: v for k, v in pre.items() if k != "ok"}}
        full = pre["result"]

        def go(s: Session) -> Any:
            p = Path(path) if path else s.work_dir / f"{name}.fem"
            if not p.is_absolute():
                p = s.work_dir / p
            p.parent.mkdir(parents=True, exist_ok=True)
            meta = templates.build(s.link, name, p.as_posix(), **full)
            s.physics = "magnetics"
            s.document = p.as_posix()
            s.solved = False
            return meta
        return run_tool(ctx, session, go)
