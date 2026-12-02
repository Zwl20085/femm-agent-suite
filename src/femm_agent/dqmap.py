"""Flux-linkage (dq) maps of PM synchronous machines from magnetostatic solves, and the element
flux-density waveforms behind the iron-loss estimate. FEMM is reached only through
:class:`femm_agent.experiments_core.Run` / ``Ops`` (``link.call``); the map arithmetic, the
file format and the checks are pure.

Conventions (the experiments' and the templates'): amplitude-invariant dq (``estimate.park``,
``experiments.dq_currents``), theta_e = p * rotor angle + theta0, d-axis on phase A at rotor angle
0 for the templates (theta0 = 0); peak phase currents (A) and flux linkages (Wb-turn) of the FULL
machine (x N on a 1/N sector); torque in N m, counter-clockwise positive, motoring for iq > 0.

Rotor-position averaging (measured, docs/femm5-facts.md): the dq flux linkages and torque of a
balanced machine ripple with period 60 electrical degrees (6th harmonic), and the cogging torque of
the templates fits a whole number of times into it. Each grid point is therefore the mean over
``positions`` rotor angles equally spaced over ``span_deg_elec`` = 60 electrical degrees,
symmetric about the d-axis (3 positions: -20, 0, +20 deg elec), which cancels the 6th and 12th
harmonics exactly. On the templates the 3-position mean of the FEM torque is within 0.4 % of the
full-period mean (a single position is off by up to 11 %).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from . import estimate, femfile, performance
from .experiments_core import BI_TORQUE, ExperimentInputError, Run, as_float, check_gap_side

MAP_FORMAT = "femm-agent dq map 2"     # 2: identity (meta_json) inside the .npz; maps of format 1 are refused
DEFAULT_MAX_SOLVES = 2000
DEFAULT_POSITIONS = 3
DEFAULT_SPAN_ELEC = 60.0

# Tolerances fixed BEFORE the first measurement (see docs/femm5-facts.md for the measured values):
TORQUE_DQ_TOL = 0.02
"""RMS(T_dq - T_fem) / RMS(T_fem) over the measured points with iq != 0. Both are means over the same
rotor positions; the 3/2 p (psi_d iq - psi_q id) formula misses only the position derivative of the
coenergy, whose mean over a 60 deg elec span vanishes (the brief's acceptance level, 2 %)."""
SYMMETRY_TOL = 0.02
"""psi_d(id, -iq) = psi_d(id, iq), psi_q(id, -iq) = -psi_q(id, iq), T(id, -iq) = -T(id, iq) (mirror
about the d-axis with rotor positions symmetric about 0): relative to |psi| and |T| at the point. The
mirror is exact in the continuum; what remains is the mesh, which is not mirror-symmetric; 2 % is the
same level as the torque check."""
INTEGRABILITY_TOL = 0.05
"""RMS(d psi_d/d iq - d psi_q/d id) / mean self incremental inductance, at the interior grid points.
Reciprocity is exact for a lossless magnetic system; the derivatives come from a cubic spline through
FEM values carrying about 0.3 % position-averaging and mesh noise, which on a 7-point axis becomes
about 2 % in a derivative (noise / grid step). 5 % leaves room for that and still catches the errors
the check exists for: a wrong Park sign or frame, a d/q swap, or psi taken at the wrong rotor angle,
which all give errors of the order of the inductance itself (100 %)."""
PERIOD_MEAN_TOL = 0.02
"""Map value (3-position mean, spline) vs the mean over one full electrical period at the iron-loss
points, relative to |psi| and |T| at the point."""


# ============================================================================= rotor positions and motion

def positions_deg(pole_pairs: int, n: int = DEFAULT_POSITIONS, span_deg_elec: float = DEFAULT_SPAN_ELEC) -> list[float]:
    """``n`` mechanical rotor angles equally spaced over ``span_deg_elec`` electrical degrees,
    symmetric about 0 (n = 3, 60 deg elec: -20, 0, +20 deg elec / p)."""
    if n < 1:
        raise ExperimentInputError(f"positions must be >= 1, got {n}", "Use 3 (default) or more.")
    if not 0 < span_deg_elec <= 360:
        raise ExperimentInputError(f"span_deg_elec must be in (0, 360], got {span_deg_elec}",
                                   "60 deg elec is one period of the dq ripple (default).")
    step = span_deg_elec / n
    return [((k - (n - 1) / 2.0) * step) / pole_pairs for k in range(n)]


class Rotor:
    """Moves the rotor to absolute angles and reads its torque: ``method='age'`` turns one side of
    the air-gap element ``gap_boundary`` (``gap_side``), ``'rotate'`` rotates ``rotate_groups``
    about ``center`` (re-mesh) and reads the WST torque on ``torque_groups``."""

    def __init__(self, run: Run, method: str, gap_boundary: str | None, gap_side: str,
                 rotate_groups: Sequence[int], torque_groups: Sequence[int] | None, center: Sequence[float]):
        self.run, self.ops = run, run.ops
        self.method = method
        self.gap_boundary = gap_boundary
        self.gap_side = check_gap_side(gap_side)
        self.rotate_groups = list(rotate_groups)
        self.torque_groups = list(torque_groups or rotate_groups)
        self.cx, self.cy = (float(center[0]), float(center[1]))
        self.angle = 0.0
        self.gap0 = 0.0
        if method == "age":
            if not gap_boundary:
                raise ExperimentInputError("method='age' needs gap_boundary", "Pass gap_boundary='AGE' (templates: "
                                           "air_gap_boundary) or method='rotate'.")
            for b in run.model.boundaries():
                if b.get("BdryName") == gap_boundary:
                    if int(b.get("BdryType", 0)) not in (6, 7):
                        raise ExperimentInputError(f"boundary {gap_boundary!r} is not an air-gap element",
                                                   "Pass the periodic air-gap boundary (BdryFormat 6/7).")
                    self.gap0 = float(b.get("outerangle" if gap_side == "outer" else "innerangle") or 0)
                    break
            else:
                raise ExperimentInputError(f"no boundary named {gap_boundary!r} in the model",
                                           f"Boundaries: {[b.get('BdryName') for b in run.model.boundaries()]}.")
        elif method != "rotate":
            raise ExperimentInputError(f"method must be 'age' or 'rotate', got {method!r}",
                                       "Use method='age' with gap_boundary (templates) or 'rotate'.")

    def set(self, angle: float) -> None:
        if self.method == "age":
            self.ops.set_gap_angle(self.gap_boundary, self.gap0 + angle, self.gap_side)
        elif angle != self.angle:
            self.ops.rotate_groups(self.rotate_groups, angle - self.angle, self.cx, self.cy)
        self.angle = angle

    def restore(self) -> None:
        if self.method == "age":
            self.ops.set_gap_angle(self.gap_boundary, self.gap0, self.gap_side)
        elif self.angle:
            self.ops.rotate_groups(self.rotate_groups, -self.angle, self.cx, self.cy)
        self.angle = 0.0

    def torque(self) -> float:
        if self.method == "age":
            return self.ops.rotor_gap_torque(self.gap_boundary, self.gap_side)
        return as_float(self.ops.block_integral(BI_TORQUE, self.torque_groups))


def set_dq(run: Run, circuits: Sequence[str], pole_pairs: int, theta0_deg: float, i_d: float, i_q: float,
           angle: float) -> float:
    """Phase currents of (id, iq) at rotor angle ``angle``; returns theta_e in radians."""
    th = math.radians(pole_pairs * angle + theta0_deg)
    for name, i in zip(circuits, estimate.inverse_park(i_d, i_q, th)):
        run.ops.set_current(name, i)
    return th


def solve_dq(run: Run, rotor: Rotor, circuits: Sequence[str], pole_pairs: int, theta0_deg: float, i_d: float,
             i_q: float, flux_scale: float) -> dict[str, float]:
    """Set currents for (id, iq) at the rotor's present angle, solve, read torque and dq flux linkage."""
    th = set_dq(run, circuits, pole_pairs, theta0_deg, i_d, i_q, rotor.angle)
    run.ops.solve()
    t = rotor.torque()
    fl = [as_float(run.ops.circuit(c)["flux"]) * flux_scale for c in circuits]
    pd, pq = estimate.park(*fl, th)
    return {"torque": t, "psi_d": pd, "psi_q": pq}


# ============================================================================= map measurement

def grid_axes(i_max: float, id_min: float | None, iq_max: float | None, n_id: int, n_iq: int) -> tuple[np.ndarray, np.ndarray]:
    if not (isinstance(i_max, (int, float)) and i_max > 0):
        raise ExperimentInputError(f"i_max must be > 0 (peak phase current, A), got {i_max!r}",
                                   "Pass the inverter's peak current limit, e.g. i_max=15.")
    id_min = -float(i_max) if id_min is None else float(id_min)
    iq_max = float(i_max) if iq_max is None else float(iq_max)
    if id_min >= 0 or iq_max <= 0:
        raise ExperimentInputError(f"need id_min < 0 and iq_max > 0 (got {id_min}, {iq_max})",
                                   "The map spans id_min..0 (field weakening) and 0..iq_max (motoring).")
    if n_id < 2 or n_iq < 2 or n_id * n_iq > 2500:
        raise ExperimentInputError(f"grid {n_id} x {n_iq}: each axis needs >= 2 points and at most 2500 points in all",
                                   "Use 5-11 points per axis (default 7 x 7).")
    return np.linspace(id_min, 0.0, int(n_id)), np.linspace(0.0, iq_max, int(n_iq))


def measure_map(run: Run, rotor: Rotor, *, circuits: Sequence[str], pole_pairs: int, theta0_deg: float,
                id_axis: np.ndarray, iq_axis: np.ndarray, angles: Sequence[float], mirror: bool = True,
                symmetry_points: int = 2, total_steps: int | None = None) -> dict[str, Any]:
    """Measure psi_d, psi_q and the FEM torque on the grid (iq >= 0 when ``mirror``, else iq from
    -iq_max to iq_max), each the mean over the rotor ``angles``. With ``mirror`` the iq < 0 half is
    filled by symmetry (psi_d even, psi_q and T odd in iq) and ``symmetry_points`` grid points are
    also solved at -iq to verify it. Loops rotor angle outermost (one move per angle)."""
    flux_scale = run.flux_scale
    iq_meas = iq_axis if mirror else np.concatenate([-iq_axis[:0:-1], iq_axis])
    pts = [(float(a), float(b)) for a in id_axis for b in iq_meas]
    sym: list[tuple[float, float]] = []
    if mirror and symmetry_points:
        cand = [(float(id_axis[len(id_axis) // 2]), float(iq_axis[-1])),
                (float(id_axis[0]), float(iq_axis[len(iq_axis) // 2]))]
        sym = [(a, -b) for a, b in cand[:symmetry_points] if b > 0]
    all_pts = pts + sym
    na = len(angles)
    acc = {pt: {"torque": [], "psi_d": [], "psi_q": []} for pt in all_pts}
    total = total_steps or len(all_pts) * na
    try:
        for ang in angles:
            rotor.set(ang)
            for (i_d, i_q) in all_pts:
                r = solve_dq(run, rotor, circuits, pole_pairs, theta0_deg, i_d, i_q, flux_scale)
                for k in acc[(i_d, i_q)]:
                    acc[(i_d, i_q)][k].append(r[k])
                run.step({"solve": run.ops.solves, "id_A": i_d, "iq_A": i_q, "angle_deg": ang, "torque_Nm": r["torque"],
                          "psi_d_Wb": r["psi_d"], "psi_q_Wb": r["psi_q"]}, total)
    finally:
        rotor.restore()
    mean = {pt: {k: float(np.mean(v)) for k, v in d.items()} for pt, d in acc.items()}
    shape = (len(id_axis), len(iq_meas))
    PD, PQ, TF = (np.zeros(shape) for _ in range(3))
    for i, a in enumerate(id_axis):
        for j, b in enumerate(iq_meas):
            m = mean[(float(a), float(b))]
            PD[i, j], PQ[i, j], TF[i, j] = m["psi_d"], m["psi_q"], m["torque"]
    if mirror:
        iq_full = np.concatenate([-iq_axis[:0:-1], iq_axis])
        PD = np.concatenate([PD[:, :0:-1], PD], axis=1)
        PQ = np.concatenate([-PQ[:, :0:-1], PQ], axis=1)
        TF = np.concatenate([-TF[:, :0:-1], TF], axis=1)
    else:
        iq_full = iq_meas
    sym_rows = []
    for (a, b) in sym:
        neg, pos = mean[(a, b)], mean[(a, -b)]
        sym_rows.append({"id_A": a, "iq_A": b, "psi_d_Wb": neg["psi_d"], "psi_q_Wb": neg["psi_q"],
                         "torque_fem_Nm": neg["torque"], "mirror_psi_d_Wb": pos["psi_d"],
                         "mirror_psi_q_Wb": -pos["psi_q"], "mirror_torque_Nm": -pos["torque"]})
    return {"id_A": np.asarray(id_axis, float), "iq_A": iq_full, "psi_d_Wb": PD, "psi_q_Wb": PQ,
            "torque_fem_Nm": TF, "torque_dq_Nm": performance.dq_torque_grid(PD, PQ, id_axis, iq_full, pole_pairs),
            "pole_pairs": int(pole_pairs), "angles_deg": [float(a) for a in angles], "mirrored": bool(mirror),
            "measured_iq_A": np.asarray(iq_meas, float), "symmetry": sym_rows,
            "per_position": {f"{a:.6g},{b:.6g}": acc[(a, b)] for (a, b) in all_pts}}


# ============================================================================= checks (pure)

def _chk(name: str, ok: bool | None, value: Any, tol: Any, message: str, **kw: Any) -> dict:
    d = {"name": name, "ok": None if ok is None else bool(ok), "value": value, "expected": 0.0, "tolerance": tol,
         "message": message}
    d.update(kw)
    return d


def check_torque(m: dict) -> dict:
    """dq-formula torque vs FEM torque at the measured points with iq != 0 (TORQUE_DQ_TOL)."""
    iq = m["iq_A"]
    mask = np.abs(iq) > 0
    tf = m["torque_fem_Nm"][:, mask]
    td = m["torque_dq_Nm"][:, mask]
    if tf.size == 0:
        return _chk("torque_dq_vs_fem", None, None, TORQUE_DQ_TOL, "not applicable: no point with iq != 0")
    rms_f = float(np.sqrt(np.mean(tf ** 2)))
    err = float(np.sqrt(np.mean((td - tf) ** 2))) / rms_f if rms_f > 0 else float("inf")
    worst = float(np.max(np.abs(td - tf)))
    return _chk("torque_dq_vs_fem", err <= TORQUE_DQ_TOL, err, TORQUE_DQ_TOL,
                f"RMS(T_dq - T_fem) / RMS(T_fem) = {err:.2%} over {tf.size} grid points (worst |diff| "
                f"{worst:.4g} N m); T_dq = 3/2 p (psi_d iq - psi_q id), T_fem from the "
                "air-gap element / WST, both means over the same rotor positions", rms_fem_Nm=rms_f)


def check_symmetry(m: dict) -> dict:
    rows = m.get("symmetry") or []
    if not rows:
        return _chk("dq_symmetry_in_iq", None, None, SYMMETRY_TOL,
                    "not applicable: map measured without mirroring (both iq signs solved)")
    errs = []
    for r in rows:
        mag = math.hypot(r["mirror_psi_d_Wb"], r["mirror_psi_q_Wb"]) or 1.0
        e_psi = max(abs(r["psi_d_Wb"] - r["mirror_psi_d_Wb"]), abs(r["psi_q_Wb"] - r["mirror_psi_q_Wb"])) / mag
        e_t = abs(r["torque_fem_Nm"] - r["mirror_torque_Nm"]) / (abs(r["mirror_torque_Nm"]) or 1.0)
        r["error_psi"], r["error_torque"] = e_psi, e_t
        errs.append(max(e_psi, e_t))
    worst = max(errs)
    return _chk("dq_symmetry_in_iq", worst <= SYMMETRY_TOL, worst, SYMMETRY_TOL,
                f"solved at -iq at {len(rows)} points: psi_d even, psi_q and torque odd in iq within {worst:.2%} "
                "(relative to |psi| and |T| at the point); the iq < 0 half of the map is the mirror image"
                + ("" if worst <= SYMMETRY_TOL else ": NOT symmetric, re-measure with mirror=False"),
                points=[{k: r[k] for k in ("id_A", "iq_A", "error_psi", "error_torque")} for r in rows])


def check_integrability(fmap: performance.FluxMap) -> dict:
    r = performance.integrability(fmap)
    if r["points"] == 0:
        return _chk("dq_map_integrability", None, None, INTEGRABILITY_TOL, "not applicable: grid too small")
    return _chk("dq_map_integrability", r["ratio"] <= INTEGRABILITY_TOL, r["ratio"], INTEGRABILITY_TOL,
                f"RMS(d psi_d/d iq - d psi_q/d id) = {r['rms_H'] * 1e3:.4g} mH = {r['ratio']:.2%} of the mean self "
                f"incremental inductance {r['reference_H'] * 1e3:.4g} mH ({r['points']} interior grid points; "
                "reciprocity of a lossless magnetic system)", rms_H=r["rms_H"], reference_H=r["reference_H"])


def summary_numbers(m: dict, fmap: performance.FluxMap, i_max: float) -> dict[str, Any]:
    """psi_pm, Ld / Lq (incremental at the origin), saliency, MTPA torque at i_max."""
    pd0 = float(fmap.sd(0.0, 0.0))
    ld = float(fmap.sd(0.0, 0.0, dx=True))
    lq = float(fmap.sq(0.0, 0.0, dy=True))
    out: dict[str, Any] = {"psi_pm_Wb": pd0, "Ld_incremental_at_0_H": ld, "Lq_incremental_at_0_H": lq,
                           "saliency_Lq_over_Ld": lq / ld if ld else None,
                           "characteristic_current_A": pd0 / ld if ld > 0 else None,
                           "grid": [len(m["id_A"]), len(m["measured_iq_A"])], "positions": len(m["angles_deg"])}
    try:
        drive = performance.Drive(fmap, i_max=i_max, v_max=1e12, n_fine=101)
        mt = drive.mtpa(i_max)
        out.update({"mtpa_torque_at_i_max_Nm": mt["torque"], "mtpa_gamma_deg_at_i_max": mt["gamma_deg"],
                    "mtpa_id_at_i_max_A": mt["id"], "mtpa_iq_at_i_max_A": mt["iq"]})
    except Exception as e:      # a map that does not reach i_max: summary without MTPA
        out["mtpa_note"] = f"{type(e).__name__}: {e}"
    return out


# ============================================================================= file format

def save_map(m: dict, npz_path: Path, meta: dict) -> dict[str, str]:
    """Write the map as .npz (arrays + its identity and conventions as ``meta_json``, so the .npz alone
    can be validated on reuse) + .json (the same metadata, human readable)."""
    doc = {"format": MAP_FORMAT, "arrays": str(npz_path.name),
           "conventions": {"dq": "amplitude-invariant (estimate.park); peak phase current and flux linkage",
                           "angle": "theta_e = p * rotor_angle + theta0_deg; d-axis at theta_e = 0",
                           "indexing": "psi[i, j] at (id_A[i], iq_A[j])", "machine": "full machine",
                           "torque": "N m, counter-clockwise positive (motoring for iq > 0)",
                           "averaging": "mean over angles_deg (rotor, mechanical degrees)"},
           **meta}
    text = json.dumps(doc, indent=1, default=float)
    np.savez_compressed(npz_path, id_A=m["id_A"], iq_A=m["iq_A"], psi_d_Wb=m["psi_d_Wb"], psi_q_Wb=m["psi_q_Wb"],
                        torque_fem_Nm=m["torque_fem_Nm"], torque_dq_Nm=m["torque_dq_Nm"],
                        pole_pairs=np.int64(m["pole_pairs"]), angles_deg=np.asarray(m["angles_deg"], float),
                        measured_iq_A=m["measured_iq_A"], meta_json=np.asarray(text))
    js = npz_path.with_suffix(".json")
    js.write_text(text, encoding="utf-8")
    return {"map_npz": str(npz_path), "map_json": str(js)}


def load_map(path: str | Path) -> dict[str, Any]:
    """Read a map written by :func:`save_map` (``.npz`` or its ``.json``). ``meta`` comes from the
    .npz (``meta_json``); a map without it (format 1) gets ``meta = {}`` and is refused on reuse."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        p = p.with_suffix(".npz")
    if not p.is_file():
        raise ExperimentInputError(f"no dq map at {p}", "Pass the files.map_npz path of a dq_map / efficiency_map "
                                                        "result, or leave map_path out to measure a new map.")
    with np.load(p, allow_pickle=False) as z:
        m = {k: z[k] for k in z.files}
    m["pole_pairs"] = int(m["pole_pairs"])
    meta_text = m.pop("meta_json", None)
    m["meta"] = json.loads(str(meta_text)) if meta_text is not None else {}
    return m


def model_signature(model: Any) -> str:
    """SHA-256 of what decides the flux linkage of a model: problem header (depth, units, type,
    precision ...), materials, block labels (material, circuit, turns, magnetisation, position),
    boundaries, circuit names and types, and the geometry points. Circuit CURRENTS are left out (the
    experiments set them), so the same model saved with other currents keeps its signature."""
    import hashlib

    circuits = [{k: v for k, v in c.items() if not str(k).startswith("TotalAmps")} for c in model.circuits()]
    geometry = getattr(model, "geometry", None) or {"points": list(model.points())}   # nodes, segments, arcs, labels
    doc = {"header": model.header, "materials": model.materials(), "labels": model.block_labels(),
           "boundaries": model.boundaries(), "circuits": circuits, "geometry": geometry}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def check_reuse(m: dict, *, i_max: float, pole_pairs: int, flux_scale: int, circuits: Sequence[str],
                model_signature: str) -> list[str]:
    """Refuse a map that does not belong to this model (ExperimentInputError with a hint): format,
    pole pairs, sector factor, circuits, model signature. Returns warnings for what is usable but
    limited (i_max beyond the map's current range)."""
    meta = m.get("meta") or {}
    hint = "Measure a new map on this model (leave map_path out, or femm_experiment_dq_map), then reuse that one."
    if meta.get("format") != MAP_FORMAT:
        raise ExperimentInputError(f"map format {meta.get('format')!r} is not {MAP_FORMAT!r} (no identity stored)",
                                   hint)
    bad = []
    if int(m["pole_pairs"]) != int(pole_pairs):
        bad.append(f"pole pairs {m['pole_pairs']} vs {pole_pairs}")
    if int(meta.get("flux_scale_to_full_machine") or 1) != int(flux_scale or 1):
        bad.append(f"sector factor {meta.get('flux_scale_to_full_machine')} vs {flux_scale}")
    if list(meta.get("circuits") or []) != list(circuits):
        bad.append(f"circuits {meta.get('circuits')} vs {list(circuits)}")
    if meta.get("model_signature") != model_signature:
        bad.append("the model differs (geometry, materials, turns, boundaries or problem definition)")
    if bad:
        raise ExperimentInputError("the map was measured on another machine: " + "; ".join(bad), hint)
    warn = []
    lo, hi = float(np.min(m["id_A"])), float(np.max(m["iq_A"]))
    if i_max > min(-lo, hi) * (1 + 1e-9):
        warn.append(f"i_max {i_max:g} A exceeds the map's current range (id from {lo:g} A, iq to {hi:g} A): operating "
                    "points are limited to the map")
    return warn


# ============================================================================= iron-loss waveforms

def _iron_elements(run: Run) -> tuple[np.ndarray, np.ndarray]:
    """(is_iron, lamination fill) per element of the present solution: iron = a material with a B-H
    curve or mu_r >= 50 and no coercivity; fill = LamFill for laminated-in-plane steel (LamType 0)."""
    ans = femfile.parse_file(femfile.solution_path(run.model_path))
    labels = ans.block_labels()
    mats = {mt.get("BlockName"): mt for mt in ans.materials()}
    lab_iron, lab_fill = [], []
    for lab in labels:
        mt = mats.get(lab.get("material")) or {}
        bh = mt.get("BHPoints_data") or []
        mu = float(mt.get("Mu_x") or 1.0)
        iron = (bool(bh) or mu >= 50) and float(mt.get("H_c") or 0) <= 0
        fill = float(mt.get("LamFill") or 1.0)
        if int(float(mt.get("LamType") or 0)) != 0 or not 0 < fill <= 1:
            fill = 1.0
        lab_iron.append(iron)
        lab_fill.append(fill)
    idx = ans.element_labels()
    ok = (idx >= 0) & (idx < len(labels))
    is_iron = np.zeros(len(idx), dtype=bool)
    fill = np.ones(len(idx))
    is_iron[ok] = np.asarray(lab_iron)[idx[ok]]
    fill[ok] = np.asarray(lab_fill)[idx[ok]]
    return is_iron, fill


def element_volumes(area: Any, depth: float, unit_m: float, flux_scale: float = 1) -> np.ndarray:
    """Element volumes in m^3 of the FULL machine: area (problem units^2) x depth (problem units) x
    unit^3, times N on a 1/N sector, so the iron-loss sums are on the same footing as the flux
    linkage (x N) and the air-gap torque (full machine already)."""
    return np.asarray(area, dtype=float) * float(depth) * unit_m ** 3 * float(flux_scale)


def resolved_orders(steps: int, slots: int | None, pole_pairs: int) -> str:
    """Which harmonic orders of the electrical frequency a sweep of ``steps`` positions per period
    resolves, and whether the stator slot harmonics Q/p +- 1 are among them (else they alias onto
    lower orders and their eddy loss is undercounted)."""
    top = (steps - 1) // 2
    s = f"{steps} positions per electrical period resolve orders 1..{top}"
    if slots:
        qp = slots / pole_pairs
        orders = [o for o in (qp - 1, qp + 1) if o > 0 and abs(o - round(o)) < 1e-9]
        if orders:
            hi = [int(round(o)) for o in orders]
            if max(hi) <= top:
                s += f"; the slot harmonics {hi[0]} and {hi[-1]} (Q/p -+ 1) are resolved"
            else:
                s += (f"; the slot harmonics {', '.join(map(str, hi))} (Q/p -+ 1) are NOT all resolved (they alias "
                      f"onto lower orders): use loss_steps >= {2 * max(hi) + 2}")
        else:
            s += f"; Q/p = {qp:.4g} is fractional: slot harmonics per order not checked"
    return s


def planned_solves(n_id: int, n_iq: int, positions: int, mirror: bool = True) -> int:
    """Solves of a dq map: grid points (iq >= 0 when mirrored, else both signs) x positions, plus the two
    symmetry points at -iq when mirrored."""
    n_q = n_iq if mirror else 2 * n_iq - 1
    return n_id * n_q * positions + (2 * positions if mirror else 0)


def loss_steps_default(slots: int | None, pole_pairs: int) -> int:
    """Rotor positions per electrical period for the iron-loss sweep: at least 24 and at least
    3 x slots per pole pair (so the slot harmonics Q/p +- 1 lie below Nyquist), a multiple of 6."""
    n = 24
    if slots:
        n = max(n, 3 * math.ceil(slots / pole_pairs))
    return int(6 * math.ceil(n / 6))


def waveform_sums(run: Run, rotor: Rotor, *, circuits: Sequence[str], pole_pairs: int, theta0_deg: float,
                  points: Sequence[tuple[float, float]], steps: int, rotor_groups: Sequence[int],
                  total_steps: int | None = None) -> dict[str, Any]:
    """For each (id, iq) in ``points``: turn the rotor over one electrical period in ``steps``
    positions with the currents following it, read every element's B (``mo_getallb``), and reduce
    the waveforms to the loss sums of :func:`performance.harmonic_sums` for the stator and rotor
    iron (rotor = elements in ``rotor_groups``). The mesh must not change between positions, so only
    ``method='age'`` is accepted. Also returns the period means of torque and dq flux linkage."""
    if rotor.method != "age":
        raise ExperimentInputError("the iron-loss estimate needs the air-gap element (method='age')",
                                   "Element waveforms need a mesh that does not change with rotor angle: build the "
                                   "model with an air-gap element (templates: rotor_method='age'), or leave "
                                   "iron_loss out for a copper-loss-only map.")
    ops = run.ops
    angles = [k * 360.0 / (pole_pairs * steps) for k in range(steps)]
    geo = None
    out: dict[str, Any] = {"points": [], "angles_deg": angles}
    try:
        for (i_d, i_q) in points:
            bx = by = None
            tq, pds, pqs = [], [], []
            for s, ang in enumerate(angles):
                rotor.set(ang)
                r = solve_dq(run, rotor, circuits, pole_pairs, theta0_deg, i_d, i_q, run.flux_scale)
                if geo is None:
                    el = ops.real_array("mo_getallelements").reshape(-1, 7)
                    is_iron, fill = _iron_elements(run)
                    if len(is_iron) != len(el):
                        raise ExperimentInputError("element count mismatch between the .ans file and the live mesh",
                                                   "Re-run; the solution file must belong to the loaded mesh.")
                    depth = float(run.model.header.get("Depth") or 1.0)
                    geo = {"centroid": el[:, 3:5],
                           "volume": element_volumes(el[:, 5], depth, run.unit_m, run.flux_scale),
                           "group": el[:, 6].astype(int), "iron": is_iron, "fill": fill}
                    geo["rotor"] = np.isin(geo["group"], list(rotor_groups))
                    out["geometry"] = geo
                b = ops.real_array("mo_getallb").reshape(-1, 2)     # real part, as as_complex(x).real was
                if bx is None:
                    bx = np.zeros((len(b), steps))
                    by = np.zeros((len(b), steps))
                bx[:, s], by[:, s] = b[:, 0], b[:, 1]
                tq.append(r["torque"])
                pds.append(r["psi_d"])
                pqs.append(r["psi_q"])
                run.step({"solve": run.ops.solves, "loss_point_id_A": i_d, "loss_point_iq_A": i_q, "angle_deg": ang, "torque_Nm": r["torque"],
                          "psi_d_Wb": r["psi_d"], "psi_q_Wb": r["psi_q"]}, total_steps)
            rec: dict[str, Any] = {"id_A": i_d, "iq_A": i_q, "torque_mean_Nm": float(np.mean(tq)),
                                   "torque_pp_Nm": float(np.ptp(tq)), "psi_d_mean_Wb": float(np.mean(pds)),
                                   "psi_q_mean_Wb": float(np.mean(pqs))}
            # one transform of every element's waveform, shared by the loss sums and B1 below
            fx_all, fy_all = np.fft.rfft(bx, axis=1), np.fft.rfft(by, axis=1)
            for part, sel in (("stator", geo["iron"] & ~geo["rotor"]), ("rotor", geo["iron"] & geo["rotor"])):
                if not sel.any():
                    rec[part] = {"H": 0.0, "E": 0.0, "X": 0.0, "per_order": [], "volume_m3": 0.0}
                    continue
                s = performance.harmonic_sums(bx[sel], by[sel], geo["volume"][sel], geo["fill"][sel],
                                              spectra=(fx_all[sel], fy_all[sel]))
                rec[part] = {"H": s["H"], "E": s["E"], "X": s["X"], "per_order": s["per_order"].tolist(),
                             "volume_m3": float(np.sum(geo["volume"][sel]))}
            # fundamental amplitude and peak |B| per iron element (for maps and hand estimates)
            f1 = fx_all[:, 1] * 2 / steps, fy_all[:, 1] * 2 / steps
            rec["B1_element"] = np.hypot(np.abs(f1[0]), np.abs(f1[1]))
            rec["Bpeak_element"] = np.max(np.hypot(bx, by), axis=1)
            out["points"].append(rec)
    finally:
        rotor.restore()
    return out


def check_period_mean(fmap: performance.FluxMap, wf: dict) -> dict:
    """Map (spline of the position-averaged grid) vs the full-period means of the loss sweeps."""
    errs = []
    for r in wf.get("points") or []:
        pd, pq = (float(x) for x in fmap.psi(r["id_A"], r["iq_A"]))
        mag = math.hypot(r["psi_d_mean_Wb"], r["psi_q_mean_Wb"]) or 1.0
        e = max(abs(pd - r["psi_d_mean_Wb"]), abs(pq - r["psi_q_mean_Wb"])) / mag
        errs.append(e)
        r["map_error_psi"] = e
    if not errs:
        return _chk("dq_map_vs_period_mean", None, None, PERIOD_MEAN_TOL, "not applicable: no full-period sweep")
    worst = max(errs)
    return _chk("dq_map_vs_period_mean", worst <= PERIOD_MEAN_TOL, worst, PERIOD_MEAN_TOL,
                f"interpolated psi_d, psi_q vs their mean over one electrical period at {len(errs)} iron-loss points: "
                f"worst {worst:.2%} of |psi|")


def iron_model(wf: dict, id_axis: np.ndarray, iq_axis: np.ndarray, coeffs: dict) -> performance.IronLossModel:
    """IronLossModel from the loss sweeps on the coarse grid id_axis x iq_axis (points ordered id-major)."""
    sums = {part: {k: np.zeros((len(id_axis), len(iq_axis))) for k in ("H", "E", "X")} for part in ("stator", "rotor")}
    it = iter(wf["points"])
    for i in range(len(id_axis)):
        for j in range(len(iq_axis)):
            r = next(it)
            for part in ("stator", "rotor"):
                for k in ("H", "E", "X"):
                    sums[part][k][i, j] = r[part][k]
    return performance.IronLossModel(id_axis, iq_axis, sums, coeffs)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


ProgressValues = Callable[[dict], dict]
