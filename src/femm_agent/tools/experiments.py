"""Experiment tools: standard magnetics tests run on the open model (each returns a table, files,
health checks and timings), plus benchmark-model builders for validation."""
from __future__ import annotations

import filecmp
import inspect
import time
from pathlib import Path
from typing import Annotated, Any, Callable

from pydantic import Field

from .. import benchmarks, experiments, experiments_core, experiments_dqmap, experiments_induction, templates
from ..sessions import Session
from ._common import ToolContext, ToolInputError, envelope, number, run_tool
from .document import overwrite_note, replaces_file, resolve_path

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


def _xy(v: Any, what: str = "center") -> tuple[float, float]:
    """An optional [x, y] argument (default the origin)."""
    if v is None:
        return 0.0, 0.0
    if len(v) != 2:
        raise ToolInputError(f"{what} must be [x, y], got {v!r}", f"Pass {what}=[x, y] in problem units, or leave it unset.")
    return number(v[0], what), number(v[1], what)


def _build(s: Session, path: str | None, stem: str, build: Callable[[str], dict]) -> dict:
    """Run a model builder (new magnetics document saved to the target) and make the session state truthful,
    also when the builder stops half way: FEMM's current document is then the unfinished new one, so the
    session must not keep the previous model's path (the next save would write over that file)."""
    target = resolve_path(s, path, default_stem=stem, physics="magnetics")
    replaced = replaces_file(s, target)
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    stats = getattr(s.link, "stats", None) or {}
    before = stats.get("calls")
    try:
        meta = build(target)
    except Exception:
        if before is None or stats.get("calls") != before:
            s.physics, s.document, s.solved = "magnetics", None, False
            s.notes.pop("axi", None)
        raise
    s.physics, s.document, s.solved = "magnetics", target, False
    s.notes.pop("axi", None)          # planar / axisymmetric is read again from the new model
    return {**meta, **overwrite_note(replaced, target)} if isinstance(meta, dict) else meta


def _compact(res: dict) -> dict:
    rows = res.get("rows") or []
    if len(rows) > MAX_ROWS_INLINE:
        step = -(-len(rows) // MAX_ROWS_INLINE)
        res = dict(res)
        res["rows"] = rows[::step]
        res["rows_note"] = f"{len(rows)} rows, every {step}th shown; full table in files.csv"
    return res


# --------------------------------------------------------------------------- parameter documentation
# Shared parameter descriptions (sent in each tool's input schema). Physics background lives in the
# femm-experiments skill; these say what to pass.

def _f(text: str) -> Any:
    return Field(description=text)


_ROTATE_GROUPS = "Rotor group numbers (femm_set_group)."
_CENTER = "Rotation centre [x, y], problem units; default [0, 0]."
_METHOD = ("'rotate': turn rotate_groups and re-mesh, WST torque; 'age': step gap_boundary, gap torque "
           "(the only route on a sector model).")
_GAP_BOUNDARY = "Air-gap boundary name for method='age' (templates: 'AGE')."
_GAP_SIDE = "'inner' rotor (default) or 'outer' rotor (templates return air_gap_rotor_side)."
_TORQUE_GROUPS = "WST torque groups, default rotate_groups (leave rotor-side air out)."
_POLES = "Poles 2p of the full machine; give exactly one of poles / pole_pairs."
_POLE_PAIRS = "Pole pairs p (alias of poles)."
_CIRCUITS = "Circuit names, default all."
_STEPS = "Samples, end point included."
_SLOTS = "Slots Q of the full machine."
_MAX_SOLVES = "Refused before any solve above this planned solve count (default 2000)."

def register(mcp: Any, ctx: ToolContext) -> None:

    @mcp.tool()
    def femm_experiment_force_vs_position(
            groups: Annotated[list[int], _f("Groups that move (their own group, air around them).")],
            dx: Annotated[float, _f("x step per sample, problem units (axisymmetric: r). dx and dy not both 0.")] = 0.0,
            dy: Annotated[float, _f("y step per sample, problem units (axisymmetric: z).")] = 0.0,
            steps: Annotated[int, _f(_STEPS + " >= 3 for the virtual-work check.")] = 11,
            force_groups: Annotated[list[int] | None, _f("Groups for the WST force (codes 18/19), default groups.")] = None,
            start_offset: Annotated[list[float] | None, _f("[ox, oy] added to the reported position, problem units.")] = None,
            session: str = "main") -> dict:
        """Force vs position: move `groups` by (dx, dy) per step, re-solve, record WST force, coenergy and
        circuit flux linkages; check WST force vs virtual work dW'/ds. `position` = distance moved from
        the model AS SAVED (+ start_offset), not a coordinate and not the gap (gap = g0 + position when
        the motion opens it). Needs a magnetics document. Geometry moved back and re-solved afterwards
        (`left_solved`; if false call `next`); session left unchecked. Returns rows [position, Fx, Fy,
        F_along_motion, F_virtual_work, coenergy, psi_*], checks and csv/json/png paths.
        Example: femm_experiment_force_vs_position(groups=[1], dy=0.25, steps=9)."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.force_vs_position, groups=groups, dx=dx, dy=dy,
                                                     steps=steps, force_groups=force_groups,
                                                     start_offset=_xy(start_offset, "start_offset")), need="document")

    @mcp.tool()
    def femm_experiment_torque_vs_angle(
            rotate_groups: Annotated[list[int], _f(_ROTATE_GROUPS)],
            start: Annotated[float, _f("First rotor angle, mechanical degrees.")] = 0.0,
            stop: Annotated[float, _f("Last rotor angle, mechanical degrees (included).")] = 90.0,
            steps: Annotated[int, _f(_STEPS)] = 19,
            angles: Annotated[list[float] | None, _f("Explicit rotor angles (mech deg); replaces start/stop/steps.")] = None,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            method: Annotated[str, _f(_METHOD)] = "rotate",
            gap_boundary: Annotated[str | None, _f(_GAP_BOUNDARY)] = None,
            torque_groups: Annotated[list[int] | None, _f(_TORQUE_GROUPS)] = None,
            drive: Annotated[dict | None, _f(
                'Currents that follow the rotor: {"circuits": ["A","B","C"], "poles": 4 (or "pole_pairs"), "id": 0, '
                '"iq": 10, "theta0_deg": 0}; amplitude-invariant dq, peak A, theta_e = p*angle + theta0; adds a '
                "mean-torque check against 3/2 p (psi_d iq - psi_q id).")] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            session: str = "main") -> dict:
        """Rotor torque vs mechanical angle (degrees). method='rotate' needs an air layer split by a
        circle in the gap so the rotor can turn; method='age' needs an air-gap boundary. Needs a
        magnetics document; model restored afterwards, session left unchecked. Returns rows [angle,
        torque, ...], harmonics, checks and file paths."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.torque_vs_angle, rotate_groups=rotate_groups,
                                                     angles=angles, start=start, stop=stop, steps=steps,
                                                     center=_xy(center), method=method,
                                                     gap_boundary=gap_boundary, torque_groups=torque_groups,
                                                     drive=drive, gap_side=gap_side), need="document")

    @mcp.tool()
    def femm_experiment_cogging(
            rotate_groups: Annotated[list[int], _f(_ROTATE_GROUPS)],
            slots: Annotated[int, _f(_SLOTS)],
            poles: Annotated[int | None, _f(_POLES)] = None,
            steps: Annotated[int, _f(_STEPS + " Use >= 13 per cogging period or the virtual-work check is too coarse.")] = 31,
            periods: Annotated[float, _f("Cogging periods to sweep (one period = 360/lcm(slots, poles) mech deg).")] = 1.0,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            method: Annotated[str, _f(_METHOD)] = "rotate",
            gap_boundary: Annotated[str | None, _f(_GAP_BOUNDARY)] = None,
            torque_groups: Annotated[list[int] | None, _f(_TORQUE_GROUPS)] = None,
            pole_pairs: Annotated[int | None, _f(_POLE_PAIRS)] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            session: str = "main") -> dict:
        """Cogging torque: every circuit current set to 0, torque over `periods` cogging periods and its
        harmonics. Checks: zero mean, periodic end points, WST vs virtual work (rotate route only).
        Needs a magnetics document; currents and geometry restored, session left unchecked."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.cogging, rotate_groups=rotate_groups, slots=slots,
                                                     poles=poles, pole_pairs=pole_pairs, steps=steps, periods=periods,
                                                     center=_xy(center), method=method,
                                                     gap_boundary=gap_boundary, torque_groups=torque_groups,
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_back_emf(
            rotate_groups: Annotated[list[int], _f(_ROTATE_GROUPS)],
            poles: Annotated[int | None, _f(_POLES)] = None,
            pole_pairs: Annotated[int | None, _f(_POLE_PAIRS)] = None,
            rpm: Annotated[float, _f("Speed for the EMF, rpm.")] = 1000.0,
            steps: Annotated[int, _f("Samples over one electrical period (720/poles mech deg).")] = 36,
            circuits: Annotated[list[str] | None, _f(_CIRCUITS)] = None,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            method: Annotated[str, _f(_METHOD)] = "rotate",
            gap_boundary: Annotated[str | None, _f(_GAP_BOUNDARY)] = None,
            psi_estimate: Annotated[float | None, _f("Analytic peak flux linkage (Wb) to compare with "
                                                     "(femm_estimate spm_flux_linkage_fundamental).")] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            session: str = "main") -> dict:
        """Open-circuit back-EMF: flux linkage per circuit over one electrical period, EMF = omega
        dpsi/dtheta, fundamental, THD, harmonics, line-line EMF, Ke. Currents zeroed and restored. On a
        1/N sector rows are as drawn and `full_machine` holds the full-machine values (x N). Needs a
        magnetics document; session left unchecked. Example: femm_experiment_back_emf(rotate_groups=[1, 10],
        poles=4, rpm=1500)."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.back_emf, rotate_groups=rotate_groups,
                                                     poles=poles, pole_pairs=pole_pairs, rpm=rpm, steps=steps,
                                                     circuits=circuits,
                                                     center=_xy(center), method=method,
                                                     gap_boundary=gap_boundary, psi_estimate=psi_estimate,
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_inductance(
            circuits: Annotated[list[str] | None, _f(_CIRCUITS)] = None,
            current: Annotated[float, _f("Test current per circuit, A (matrix mode).")] = 1.0,
            dq: Annotated[dict | None, _f(
                'dq mode at the present rotor position: {"circuits": ["A","B","C"], "poles": 4 (or "pole_pairs"), '
                '"theta0_deg": 0 (d-axis electrical angle from phase A), "id": 5, "iq": 5} -> psi_pm, Ld, Lq, '
                "saliency, dq torque vs FEM torque.")] = None,
            currents: Annotated[list[float] | None, _f(
                "L(I) mode: distinct non-zero currents in A, e.g. [1, 2, 5, 10]; each circuit alone at each current; "
                "rows [circuit, current_A, psi_Wb, L_secant_H, L_incremental_H].")] = None,
            torque_groups: Annotated[list[int] | None, _f("dq mode: groups for the WST torque.")] = None,
            gap_boundary: Annotated[str | None, _f("dq mode: air-gap boundary for the torque instead of WST.")] = None,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            session: str = "main") -> dict:
        """Inductance from flux linkage. Default: self/mutual matrix L_jk = (psi_j(I_k) - psi_j(0)) /
        I_k (the 0 A solve removes magnet flux); energy check for linear models; mutual reciprocity
        check (hard when the B-H data is linear). Modes: `currents` = L(I), `dq` = Ld/Lq. Needs a
        magnetics document; currents restored, session left unchecked; `full_machine` on a sector."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.inductance, circuits=circuits, current=current,
                                                     dq=dq, currents=currents, torque_groups=torque_groups,
                                                     gap_boundary=gap_boundary, center=_xy(center),
                                                     gap_side=gap_side),
                        need="document")

    @mcp.tool()
    def femm_experiment_ac_sweep(
            frequencies: Annotated[list[float], _f("Frequencies to solve, Hz.")],
            circuits: Annotated[list[str] | None, _f(_CIRCUITS)] = None,
            current: Annotated[float | None, _f("Overrides every swept circuit's current, A peak.")] = None,
            center: Annotated[list[float] | None, _f(_CENTER + " Sector: full_machine R, L x N.")] = None,
            session: str = "main") -> dict:
        """Time-harmonic frequency sweep: per frequency the circuit phasors (peak) -> Z = V/I, R(f),
        L(f) = Im Z / omega, losses (total / resistive / hysteresis); check 1/2 Re(V conj I) = total
        losses. Conductors need conductivity and a mesh that resolves the skin depth (femm_estimate
        skin_depth). Needs a magnetics document; frequency restored, session left unchecked."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.ac_sweep, frequencies=frequencies,
                                                     circuits=circuits, current=current,
                                                     center=_xy(center)), need="document")

    @mcp.tool()
    def femm_experiment_parametric(
            cases: Annotated[list[dict], _f(
                'Each {"name", "params": {...}, "commands": [{"command": "mi_modifycircprop", "args": ["A", 1, 5.0]}]}; '
                "commands are pre-processor only (mi_/ei_/hi_/ci_). mi_modifycircprop propnum: 0 name, 1 current (A), "
                "2 type (1 series, 0 parallel).")],
            outputs: Annotated[list[dict], _f(
                'Each {"name", "kind": "point", "x", "y", "quantity": "B|Bx|By|A|H|mu|J"} | {"kind": "block", '
                '"code": 22, "groups": [1]} | {"kind": "circuit", "circuit": "A", "quantity": "flux|current|voltage|L|R"} '
                '| {"kind": "gap", "boundary": "AGE", "code": 0} | {"kind": "line", "points": [[x,y],...], "code": 3} '
                '| {"kind": "expr", "expression": "..."}.')],
            template: Annotated[str | None, _f(
                "Multi-line MicroPython run per case after the commands, formatted with str.format(**params): double "
                "literal braces {{ }}, give every {name} a key in params (else that case fails with KeyError in "
                "summary.errors; the others still run).")] = None,
            session: str = "main") -> dict:
        """Generic sweep: each case re-opens the saved base model, applies its commands / template,
        solves and collects the outputs. Rows [case, params..., outputs...]; the plot x-axis is the first
        params key if numeric in every case. Needs a document; the model is reopened at the end and the
        session left unchecked."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.parametric, cases=cases, outputs=outputs,
                                                     template=template), need="document")

    @mcp.tool()
    def femm_experiment_bh_check(
            min_fraction: Annotated[float, _f("Flag demagnetisation risk when min B_m < min_fraction * Br.")] = 0.2,
            session: str = "main") -> dict:
        """Permanent-magnet operating points: solves, then per magnet block label the mean and minimum
        flux density along its magnetisation direction (B_m), H_m, permeance coefficient Pc and B_m/Br,
        with a demagnetisation flag. Labels with a magdir formula are skipped. Needs a magnetics
        document; session left unchecked."""
        return run_tool(ctx, session, lambda s: _run(s, experiments.bh_check, min_fraction=min_fraction),
                        need="document")

    @mcp.tool()
    def femm_experiment_torque_vs_slip(
            slips: Annotated[list[float] | None, _f(
                "Slips s >= 0, default [0, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.5, 1]; s = 0 is solved at "
                "1e-6 x frequency.")] = None,
            frequency: Annotated[float, _f("Supply frequency, Hz; each slip is solved at s * frequency.")] = 50.0,
            current: Annotated[float | None, _f("Balanced peak phase current, A; null = the model's |I| of the "
                                                "first circuit.")] = None,
            poles: Annotated[int | None, _f(_POLES)] = None,
            pole_pairs: Annotated[int | None, _f(_POLE_PAIRS)] = None,
            circuits: Annotated[list[str] | None, _f("Phase circuits, positive sequence, default ['A', 'B', 'C'].")] = None,
            rotor_groups: Annotated[list[int] | None, _f("Groups for the WST torque, default [1, 4] (rotor iron + "
                                                         "bars).")] = None,
            bar_groups: Annotated[list[int] | None, _f("Groups for the bar loss (block integral 4), default [4].")] = None,
            rotor_angles: Annotated[list[float] | None, _f(
                "Rotor positions (mech deg) to average every slip over, e.g. the template's rotor_angles_one_pitch "
                "(rotate-and-remesh about center); without it the three-phase flux balance is informational.")] = None,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            session: str = "main") -> dict:
        """Induction motor torque-slip curve at constant stator current on a rotor-frame cage model
        (femm_template_build("induction"); its `slip_test` holds these arguments). Per slip: torque
        (WST), torque from bar loss and from flux linkage, bar and rotor loss, phase psi, V/A, power
        factor, R. Checks: air-gap power balance, three-phase flux balance, zero torque at synchronism,
        single maximum. Needs a magnetics document; frequency and currents restored, session left
        unchecked. Example: femm_experiment_torque_vs_slip(poles=4, frequency=50, current=4)."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_induction.torque_vs_slip, slips=slips, frequency=frequency, current=current, poles=poles,
            pole_pairs=pole_pairs, circuits=tuple(circuits or ("A", "B", "C")),
            rotor_groups=tuple(rotor_groups or (1, 4)), bar_groups=tuple(bar_groups or (4,)), rotor_angles=rotor_angles,
            center=_xy(center)),
            need="document")

    @mcp.tool()
    def femm_experiment_dq_map(
            i_max: Annotated[float, _f("Largest current magnitude of the grid, A PEAK phase current.")],
            poles: Annotated[int | None, _f(_POLES)] = None,
            pole_pairs: Annotated[int | None, _f(_POLE_PAIRS)] = None,
            id_min: Annotated[float | None, _f("Most negative id, A peak; default -i_max (id runs id_min..0).")] = None,
            iq_max: Annotated[float | None, _f("Largest iq, A peak; default i_max (iq runs 0..iq_max).")] = None,
            n_id: int = 7, n_iq: int = 7, positions: int = 3,
            span_deg_elec: Annotated[float, _f("Electrical degrees spanned by the positions.")] = 60.0,
            method: Annotated[str, _f("'age' (default: step gap_boundary, gap torque) or 'rotate' (turn "
                                      "rotate_groups, WST torque on torque_groups).")] = "age",
            gap_boundary: Annotated[str | None, _f(_GAP_BOUNDARY)] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            rotate_groups: Annotated[list[int] | None, _f(_ROTATE_GROUPS + " Default [1].")] = None,
            torque_groups: Annotated[list[int] | None, _f(_TORQUE_GROUPS)] = None,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            circuits: Annotated[list[str] | None, _f("Phase circuits, default ['A', 'B', 'C'].")] = None,
            theta0_deg: Annotated[float, _f("d-axis electrical angle from phase A at rotor angle 0 (templates: 0).")] = 0.0,
            mirror: Annotated[bool, _f("Mirror iq < 0 (verified at 2 points); False solves both signs.")] = True,
            slots: Annotated[int | None, _f(_SLOTS)] = None,
            max_solves: Annotated[int | None, _f(_MAX_SOLVES)] = None,
            session: str = "main") -> dict:
        """Flux-linkage map of a 3-phase PM machine: psi_d(id, iq), psi_q(id, iq) and torque on an
        n_id x n_iq grid, each point the mean of `positions` rotor angles (amplitude-invariant dq,
        theta_e = p * rotor angle + theta0_deg). Checks:
        torque_dq_vs_fem, dq_symmetry_in_iq, dq_map_integrability. Cost n_id * n_iq * positions + 6
        solves (7 x 7: 153). Returns psi_pm, incremental Ld/Lq, MTPA torque at i_max, files.map_npz
        (reuse with femm_experiment_efficiency_map(map_path=...)) and plots. Needs a magnetics document;
        session left unchecked. Example: femm_experiment_dq_map(i_max=12, poles=4, gap_boundary="AGE", slots=24)."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_dqmap.dq_map, i_max=i_max, poles=poles, pole_pairs=pole_pairs, id_min=id_min,
            iq_max=iq_max, n_id=n_id, n_iq=n_iq, positions=positions, span_deg_elec=span_deg_elec, method=method,
            gap_boundary=gap_boundary, gap_side=gap_side, rotate_groups=tuple(rotate_groups or (1,)),
            torque_groups=torque_groups, center=_xy(center),
            circuits=tuple(circuits or ("A", "B", "C")), theta0_deg=theta0_deg, mirror=mirror, slots=slots,
            max_solves=max_solves),
            need="document")

    @mcp.tool()
    def femm_experiment_efficiency_map(
            i_max: Annotated[float, _f("Current limit, A peak phase current.")],
            v_dc: Annotated[float | None, _f("DC link voltage, V (v_max = v_dc / sqrt(3)); or give v_max.")] = None,
            v_max: Annotated[float | None, _f("Voltage limit, V peak phase voltage (instead of v_dc).")] = None,
            r_phase: Annotated[float | None, _f("Phase resistance, ohm (or give winding).")] = None,
            winding: Annotated[dict | None, _f(
                "Instead of r_phase: {turns_per_phase, slot_area_mm2, conductors_per_slot, stack_mm, "
                "end_length_mm (required), fill_factor?, temperature_c?} for a DC estimate.")] = None,
            speed_max_rpm: Annotated[float | None, _f("Top of the speed axis, rpm.")] = None,
            iron_loss: Annotated[str | dict | None, _f(
                "null (copper loss only), 'm19_femm_example' (FEMM 5 example's M-19 coefficients) or "
                "{kh, ke, kex, source} (W/m^3 units); needs method='age' and slots.")] = None,
            poles: Annotated[int | None, _f(_POLES)] = None,
            pole_pairs: Annotated[int | None, _f(_POLE_PAIRS)] = None,
            slots: Annotated[int | None, _f(_SLOTS + " Needed for iron loss.")] = None,
            n_speeds: int = 41, n_torques: int = 25,
            loss_grid: Annotated[int, _f("Iron loss at loss_grid x loss_grid (id, iq) points.")] = 3,
            loss_steps: Annotated[int | None, _f("Rotor positions per iron-loss period (default from slots).")] = None,
            mech_loss_W: float = 0.0, mech_loss_W_per_rpm: float = 0.0,
            map_path: Annotated[str | None, _f("A dq map to reuse (files.map_npz of femm_experiment_dq_map; same model only).")] = None,
            torque_source: Annotated[str, _f("'dq' (default) or 'fem' (interpolated FEM torque).")] = "dq",
            method: Annotated[str, _f("'age' (default, needed for iron loss) or 'rotate'.")] = "age",
            gap_boundary: Annotated[str | None, _f(_GAP_BOUNDARY)] = None,
            gap_side: Annotated[str, _f(_GAP_SIDE)] = "inner",
            rotate_groups: Annotated[list[int] | None, _f(_ROTATE_GROUPS + " Default [1].")] = None,
            n_id: int = 7, n_iq: int = 7, positions: int = 3,
            center: Annotated[list[float] | None, _f(_CENTER)] = None,
            theta0_deg: Annotated[float, _f("d-axis electrical angle from phase A at rotor angle 0 (templates: 0).")] = 0.0,
            max_solves: Annotated[int | None, _f(_MAX_SOLVES + " Counts map + iron-loss sweeps.")] = None,
            session: str = "main") -> dict:
        """Torque-speed envelope and efficiency ESTIMATE of a PM synchronous machine (motoring, steady
        state, sinusoidal currents) from a dq flux-linkage map, measured here (as femm_experiment_dq_map)
        or reused via map_path (dq grid n_id x n_iq, `positions` per point). Map n_speeds x n_torques;
        mechanical loss mech_loss_W + mech_loss_W_per_rpm * rpm. Each (speed, torque) takes the minimum-current point inside the current
        and voltage limits: MTPA, field weakening (FW), MTPV on the envelope. Returns rows per operating
        point (speed, torque, id, iq, |i|, |v|, pf, losses, efficiency, region), envelope, mtpa, summary,
        plots and `doubts`. The verdict is never PASS: report the efficiency with its doubts. Needs a
        magnetics document; session left unchecked. Example: femm_experiment_efficiency_map(i_max=12,
        v_dc=300, poles=4, slots=24, gap_boundary="AGE", r_phase=0.3, iron_loss="m19_femm_example")."""
        return run_tool(ctx, session, lambda s: _run(
            s, experiments_dqmap.efficiency_map, i_max=i_max, v_dc=v_dc, v_max=v_max, r_phase=r_phase,
            winding=winding, speed_max_rpm=speed_max_rpm, iron_loss=iron_loss, poles=poles, pole_pairs=pole_pairs,
            slots=slots, n_speeds=n_speeds, n_torques=n_torques, loss_grid=loss_grid, loss_steps=loss_steps,
            mech_loss_W=mech_loss_W, mech_loss_W_per_rpm=mech_loss_W_per_rpm, map_path=map_path,
            torque_source=torque_source, method=method, gap_boundary=gap_boundary, gap_side=gap_side,
            rotate_groups=tuple(rotate_groups or (1,)), n_id=n_id, n_iq=n_iq, positions=positions,
            center=_xy(center), theta0_deg=theta0_deg, max_solves=max_solves), need="document")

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
            builder = benchmarks.BUILDERS[kind]
            accepted = [k for k in inspect.signature(builder).parameters if k not in ("link", "path")]
            unknown = [k for k in (params or {}) if k not in accepted]
            if unknown and not any(p.kind is p.VAR_KEYWORD for p in inspect.signature(builder).parameters.values()):
                raise ToolInputError(f"{kind} has no parameter {', '.join(map(repr, unknown))}",
                                     f"Parameters of {kind}: {', '.join(accepted)}.")
            return _build(s, path, kind, lambda target: builder(s.link, target, **(params or {})))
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
        `parameters` used and `mesh_estimate` (element count; above 200k a `warning`: relay it before
        solving). Lengths are in the template's units (mm; coilgun inches).
        Example: femm_template_build("ipm", {"layout": "flat", "poles": 6, "slots": 36, "magnet_w": 10}).
        The model is not solved: femm_solve, then femm_health_check (for ipm pass no rotor groups:
        torque comes from the air-gap element, femm_gap_results / experiments method='age'; pass
        `health_not_applicable` as not_applicable=)."""
        pre = envelope(lambda: templates.validate(name, params))
        if not pre["ok"]:
            return {"ok": False, "session": session, **{k: v for k, v in pre.items() if k != "ok"}}
        full = pre["result"]

        def go(s: Session) -> Any:
            return _build(s, path, name, lambda target: templates.build(s.link, name, target, **full))
        return run_tool(ctx, session, go)
