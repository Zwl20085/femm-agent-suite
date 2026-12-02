"""Which experiments the Studio offers for a built model, their options, how to run them, how to
reproduce them in Python, and which numbers to headline (pure; FEMM only inside :func:`run_offer`).

The offer list is derived from the template builder's metadata keys, never from template names, so
templates added to the registry appear with the right experiments without a Studio change:

* a rotating machine (``rotate_groups`` and ``poles``): cogging (needs ``slots``), back-EMF (needs
  ``circuits``), torque vs angle and dq inductance (three circuits), rotation animation; an air-gap
  element with ``air_gap_rotor_side = 'outer'`` runs them with ``gap_side='outer'``; with three
  circuits and a ``magnet`` (a PM machine) also the flux-linkage map and the torque-speed /
  efficiency map (iron loss offered only with an air-gap element, whose mesh does not change);
* a cage induction machine (``slip_test``, the arguments of torque_vs_slip): torque vs slip, with
  rotor-position averaging offered when ``rotor_angles_one_pitch`` is present;
* a part that moves (``motion`` = {groups, direction, step?, steps?}): force vs position;
* an inductance test (``inductance_test`` = {circuits, currents} for L(I), {circuits, current} for
  the matrix): inductance vs current when it lists ``currents``; the inductance matrix whenever
  there are ``circuits`` and a ``motion`` or ``inductance_test`` key;
* every model: the health check and the |B| field map (always run, not optional).
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable

STEP_LIMIT = 361          # solves per experiment the page may request
# Rotation animation: every frame is one solve, and its mesh arrays (about 27 bytes per element, measured) plus a
# paletted image (about 0.3 MB) stay in memory until the GIF is written (animation.rotation_frames):
# about 0.8 MB per frame for a 20 000-element mesh. 72 frames (5 degrees electrical per frame over one
# period) keep that near 60 MB; the earlier limit of 361 allowed about 300 MB and 361 solves.
ANIMATION_FRAME_LIMIT = 72
COGGING_MIN_STEPS = 13    # experiments.COGGING_MIN_STEPS_PER_PERIOD: samples per cogging period
COGGING_STEPS_HINT = ("at least 13 samples per cogging period, i.e. steps >= 12 x periods + 1 (13 for one period, "
                      "49 for four): with fewer the check of the torque against "
                      "virtual work (dW'/dtheta from coenergy differences) is too coarse and fails "
                      "(measured on the SPM benchmark: 9 steps FAIL, 13 and 31 PASS by rotate-and-remesh; "
                      "the air-gap-element route there needs more: 13 FAIL, 31 PASS)")


def cogging_min_steps(periods: float) -> int:
    """Fewest cogging steps for ``periods`` cogging periods: 13 samples per period (end point included,
    as experiments.cogging counts them), never fewer than 13."""
    return max(COGGING_MIN_STEPS, math.ceil((COGGING_MIN_STEPS - 1) * periods - 1e-9) + 1)


# cogging_min_steps as data for the page (static/js/offers.js dynMin): min = max(floor, ceil(per x <option> - 1e-9) + plus)
COGGING_MIN_RULE = {"option": "periods", "per": COGGING_MIN_STEPS - 1, "plus": 1, "floor": COGGING_MIN_STEPS}


class OptionError(ValueError):
    """Bad experiment option from the page (shown next to the option)."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None, field: str | None = None):
        super().__init__(message)
        self.hint = hint
        self.field = field


def _opt(name: str, label: str, type_: str, default: Any, unit: str = "-", **kw: Any) -> dict[str, Any]:
    d = {"name": name, "label": label, "type": type_, "default": default, "unit": unit}
    d.update(kw)
    return d


def rotor_method(meta: dict) -> str:
    m = meta.get("rotor_method")
    if m in ("rotate", "age"):
        return m
    return "age" if meta.get("air_gap_boundary") else "rotate"


def _gap_side_kw(meta: dict) -> dict[str, Any]:
    """``gap_side`` for the experiments when the metadata puts the rotor on the OUTER side of the
    air-gap element (``air_gap_rotor_side``); the experiments' default is 'inner'."""
    return {"gap_side": "outer"} if meta.get("air_gap_rotor_side") == "outer" else {}


def _rotation_kw(meta: dict) -> dict[str, Any]:
    method = rotor_method(meta)
    kw: dict[str, Any] = {"method": method, "center": tuple(meta.get("center") or (0.0, 0.0))}
    if method == "age":
        kw["gap_boundary"] = meta.get("air_gap_boundary")
        kw.update(_gap_side_kw(meta))
    elif meta.get("torque_groups"):
        kw["torque_groups"] = list(meta["torque_groups"])
    return kw


def _drive(meta: dict, i_d: float, i_q: float) -> dict[str, Any]:
    base = dict(meta.get("drive") or {})
    base.setdefault("circuits", list(meta.get("circuits") or ["A", "B", "C"]))
    base["poles"] = int(base.get("poles") or meta["poles"])
    base.pop("pole_pairs", None)
    base.setdefault("theta0_deg", float(meta.get("theta0_deg", 0.0) or 0.0))
    base.update({"id": float(i_d), "iq": float(i_q)})
    return base


def _moving_groups(meta: dict) -> list[tuple[str, int]]:
    g = meta.get("groups")
    if not isinstance(g, dict):
        return []
    out = []
    for k, v in g.items():
        try:
            out.append((str(k), int(v)))
        except (TypeError, ValueError):
            continue
    return sorted(out, key=lambda kv: kv[1])


def offers(meta: dict, group_bbox: dict[int, float] | None = None) -> list[dict[str, Any]]:
    """Experiments offered for a model with builder metadata ``meta``. ``group_bbox`` maps a group
    number to the smaller side of its bounding box (problem units), used for the default step of
    force vs position. Each offer: {id, title, description, options [...], chart {x, y, xlabel,
    ylabel}, default (pre-selected)}."""
    out: list[dict[str, Any]] = []
    circuits = list(meta.get("circuits") or [])
    poles = meta.get("poles")
    units = {"millimeters": "mm", "inches": "in"}.get(str(meta.get("units")), str(meta.get("units") or ""))
    if meta.get("rotate_groups") and poles:
        period_e = 360.0 / (int(poles) / 2)
        if meta.get("slots"):
            out.append({"id": "cogging", "title": "Cogging torque",
                        "description": "Zero-current torque over one cogging period with its harmonics.",
                        "options": [_opt("steps", "steps", "int", 31, "1", min=COGGING_MIN_STEPS, max=STEP_LIMIT,
                                         hint=COGGING_STEPS_HINT, min_rule=COGGING_MIN_RULE),
                                    _opt("periods", "periods", "float", 1.0, "1", min=0.25, max=4.0)],
                        "chart": {"x": "angle_deg", "y": "cogging_torque_Nm", "xlabel": "rotor angle (deg mech)",
                                  "ylabel": "cogging torque (N*m)"}, "default": True})
        if circuits:
            out.append({"id": "back_emf", "title": "Back-EMF",
                        "description": "Open-circuit flux linkage over one electrical period, EMF and THD.",
                        "options": [_opt("rpm", "speed", "float", 1000.0, "rpm", min=1.0, max=200000.0),
                                    _opt("steps", "steps", "int", 36, "1", min=6, max=STEP_LIMIT)],
                        "chart": {"x": "angle_deg_mech", "y": f"psi_{circuits[0]}_Wb",
                                  "xlabel": "rotor angle (deg mech)", "ylabel": f"flux linkage {circuits[0]} (Wb)"},
                        "default": False})
        if len(circuits) == 3:
            out.append({"id": "torque_vs_angle", "title": "Torque vs angle (dq drive)",
                        "description": "Phase currents follow the rotor at a dq operating point; mean torque "
                                       "checked against 3/2 p (psi_d i_q - psi_q i_d).",
                        "options": [_opt("iq", "i_q", "float", 10.0, "A", min=-1e5, max=1e5),
                                    _opt("id", "i_d", "float", 0.0, "A", min=-1e5, max=1e5),
                                    _opt("stop", "sweep", "float", round(period_e, 6), "deg", min=0.1, max=360.0),
                                    _opt("steps", "steps", "int", 13, "1", min=2, max=STEP_LIMIT)],
                        "chart": {"x": "angle_deg", "y": "torque_Nm", "xlabel": "rotor angle (deg mech)",
                                  "ylabel": "torque (N*m)"}, "default": False})
            out.append({"id": "inductance_dq", "title": "Inductance Ld / Lq",
                        "description": "d- and q-axis currents at the present rotor position: psi_pm, Ld, Lq.",
                        "options": [_opt("id", "i_d", "float", 5.0, "A", min=-1e5, max=1e5),
                                    _opt("iq", "i_q", "float", 5.0, "A", min=-1e5, max=1e5)],
                        "chart": {"x": "id_A", "y": "psi_d_Wb", "xlabel": "i_d (A)", "ylabel": "psi_d (Wb)"},
                        "default": False})
        if len(circuits) == 3 and meta.get("magnet"):
            out.extend(_pm_drive_offers(meta))
        out.append({"id": "animation", "title": "Rotation animation",
                    "description": "|B| and flux lines over one electrical period as a GIF (static solves).",
                    "options": [_opt("steps", "frames", "int", 24, "1", min=2, max=ANIMATION_FRAME_LIMIT,
                                     hint=f"at most {ANIMATION_FRAME_LIMIT}: each frame is one solve, and every "
                                          "frame's mesh data and image stay in memory until the GIF is written "
                                          "(about 0.8 MB per frame for a 20 000-element mesh)"),
                                _opt("stop", "sweep", "float", round(period_e, 6), "deg", min=0.1, max=360.0),
                                _opt("zero_currents", "open circuit", "bool", True)],
                    "chart": {"x": "angle_deg", "y": "torque_Nm", "xlabel": "rotor angle (deg mech)",
                              "ylabel": "torque (N*m)"}, "default": False})
    elif isinstance(meta.get("slip_test"), dict):
        st = meta["slip_test"]
        avg = meta.get("rotor_angles_one_pitch")
        opts = [_opt("slip_max", "largest slip", "float", 1.0, "1", min=0.001, max=2.0),
                _opt("points", "slips", "int", len(SLIP_FRACTIONS) + 1, "1", min=3, max=40)]
        if isinstance(avg, list) and avg:
            opts.append(_opt("average_positions", f"average {len(avg)} rotor positions", "bool", False))
        out.append({"id": "torque_vs_slip", "title": "Torque vs slip",
                    "description": (f"Frozen-rotor time-harmonic solve per slip at constant current "
                                    f"({_fmt_num(st.get('current'))} A peak, {_fmt_num(st.get('frequency'))} Hz): "
                                    "torque, bar loss, flux linkage, power factor; air-gap power balance checked. "
                                    "Averaging over rotor positions balances the phases at high slip "
                                    f"({len(avg) if isinstance(avg, list) else 1} x the solves)."),
                    "options": opts,
                    "chart": {"x": "slip", "y": "torque_Nm", "xlabel": "slip", "ylabel": "torque (N*m)"},
                    "default": True})
    else:
        motion = meta.get("motion") if isinstance(meta.get("motion"), dict) else None
        it = meta.get("inductance_test") if isinstance(meta.get("inductance_test"), dict) else None
        groups = _moving_groups(meta)
        mgroups = [int(g) for g in (motion or {}).get("groups") or [] if isinstance(g, (int, float))]
        if motion is not None and mgroups:
            names = {g: n for n, g in groups}
            g0 = mgroups[0]
            ux, uy = _unit((motion.get("direction") or [0.0, 1.0]))
            if isinstance(motion.get("step"), (int, float)) and motion["step"] > 0:
                step = float(motion["step"])
            else:
                side = (group_bbox or {}).get(g0)
                step = float(f"{0.25 * side:.2g}") if side else 0.25
            nsteps = int(motion.get("steps") or 9)
            out.append({"id": "force_vs_position", "title": "Force vs position",
                        "description": "Move one group step by step and re-solve: WST force checked against "
                                       "virtual work dW'/ds.",
                        "options": [_opt("group", "moving group", "choice", g0, "-", choices=mgroups,
                                         labels=[f"{names.get(g, 'group')} ({g})" for g in mgroups]),
                                    _opt("dx", "step x", "float", _round(ux * step), units, min=-1e4, max=1e4),
                                    _opt("dy", "step y", "float", _round(uy * step), units, min=-1e4, max=1e4),
                                    _opt("steps", "steps", "int", nsteps, "1", min=2, max=STEP_LIMIT)],
                        "chart": {"x": "position", "y": "F_along_motion_N", "xlabel": f"displacement ({units})",
                                  "ylabel": "force along motion (N)"}, "default": True})
        lofi = it is not None and isinstance(it.get("currents"), list) and it["currents"]
        if lofi:
            cs = [float(c) for c in it["currents"] if isinstance(c, (int, float))]
            c0 = (list(it.get("circuits") or circuits) or ["?"])[0]
            out.append({"id": "inductance_vs_current", "title": "Inductance vs current L(I)",
                        "description": f"Excite {c0} alone at evenly spaced currents up to the largest one: secant "
                                       "and incremental inductance; saturation shows as a falling L.",
                        "options": [_opt("i_max", "largest current", "float", max(cs), "A", min=1e-6, max=1e5),
                                    _opt("points", "currents", "int", len(cs), "1", min=2, max=40)],
                        "chart": {"x": "current_A", "y": "L_secant_H", "xlabel": "current (A)",
                                  "ylabel": f"secant inductance {c0} (H)"}, "default": motion is None})
        if circuits and (motion is not None or it is not None):
            cur = (it or {}).get("current")
            cur = float(cur) if isinstance(cur, (int, float)) and cur > 0 else float(meta.get("current") or 1.0) or 1.0
            out.append({"id": "inductance", "title": "Inductance matrix",
                        "description": "Self and mutual inductance by flux-linkage differences (one test current "
                                       "in each circuit in turn).",
                        "options": [_opt("current", "test current", "float", cur, "A", min=1e-6, max=1e5)],
                        "chart": {"x": "current_A", "y": f"psi_{circuits[0]}_per_A", "xlabel": "current (A)",
                                  "ylabel": "psi per A (H)"},
                        "default": motion is None})
    return out


IRON_LOSS_CHOICES = ("m19_femm_example", "none")


def _sig2(v: float) -> float:
    return float(f"{v:.2g}")


def pm_drive_defaults(meta: dict) -> dict[str, Any]:
    """Default drive limits for the dq map / efficiency map offers of a PM machine template:
    i_max = peak of 6 A/mm^2 RMS in a conductor of 0.45 x slot_w x slot_depth / turns_per_slot (else
    10 A); v_dc such that the no-load EMF (template estimate psi_pm_peak_Wb) at 3000 rpm is 1/1.3 of
    the phase-voltage limit v_dc / sqrt(3); iron loss on (the FEMM 5 example's M-19 coefficients) when
    the steel is M-19 and the rotor moves through an air-gap element (fixed mesh), else off."""
    par = meta.get("parameters") or {}
    try:
        a = 0.45 * float(par["slot_w"]) * float(par["slot_depth"]) / float(meta["turns_per_slot"])
        i_max = _sig2(math.sqrt(2) * 6.0 * a)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        i_max = 10.0
    psi = (meta.get("estimate") or {}).get("psi_pm_peak_Wb")
    psi = float(psi) if isinstance(psi, (int, float)) and psi > 0 else 0.1
    p = int(meta.get("poles") or 4) // 2
    v_dc = _sig2(math.sqrt(3) * 1.3 * 2 * math.pi * p * 3000 / 60 * psi)
    age = rotor_method(meta) == "age"
    iron = "m19_femm_example" if age and str(meta.get("steel") or "").upper().startswith("M-19") else "none"
    return {"i_max": i_max, "v_dc": v_dc, "iron_loss": iron, "age": age}


DQ_SOLVE_LIMIT = 1000
"""Solves one dq-map / efficiency-map job may request: the map takes 3 grid^2 + 7, the iron-loss sweeps
9 x the positions per electrical period (36 on the 24-slot 4-pole ipm). The ipm default is 478 solves in
6.3 min (0.8 s per solve with the bulk reads, measured); 1000 keeps a job near 15 min. The general
STEP_LIMIT (361) is a per-sweep step count and would forbid the default ipm efficiency map."""


def dq_map_solves(grid: int, iron_solves: int = 0) -> int:
    return 3 * grid * grid + 7 + iron_solves


def _pm_drive_offers(meta: dict) -> list[dict[str, Any]]:
    from ..dqmap import loss_steps_default

    d = pm_drive_defaults(meta)
    grid = _opt("grid", "grid points per axis", "int", 7, "1", min=4, max=15,
                hint=f"the map is grid x grid points (id from -i_max to 0, iq from 0 to i_max), each the mean of 3 rotor "
                     f"positions over 60 deg elec: 3 grid^2 + 7 solves; at most {DQ_SOLVE_LIMIT} solves per job "
                     "including the iron-loss sweeps")
    p = int(meta.get("poles") or 4) // 2
    iron_solves = 9 * loss_steps_default(meta.get("slots"), p)
    imax = _opt("i_max", "current limit (peak)", "float", d["i_max"], "A", min=0.01, max=1e5)
    # live view: the (id, iq) grid filling in, each point coloured by its torque (mean over the rotor
    # positions solved so far); the iron-loss sweeps send loss_point_* columns and are not drawn
    chart = {"kind": "grid", "x": "id_A", "y": "iq_A", "z": "torque_Nm", "xlabel": "i_d (A)", "ylabel": "i_q (A)",
             "zlabel": "torque (N*m)"}
    iron_choices = list(IRON_LOSS_CHOICES) if d["age"] else ["none"]
    return [
        {"id": "dq_map", "title": "Flux-linkage map (dq)",
         "description": "psi_d, psi_q and torque over an id-iq grid (static solves averaged over rotor positions); "
                        "checks the dq torque against the FEM torque, the iq symmetry and integrability.",
         "options": [imax, grid], "chart": chart, "default": False},
        {"id": "efficiency_map", "title": "Torque-speed and efficiency map",
         "description": "Envelope (MTPA, field weakening, MTPV) and an efficiency ESTIMATE over speed and torque from "
                        "a flux-linkage map: copper loss from an estimated DC resistance (end turns assumed), iron "
                        "loss optional (FEMM 5 example coefficients for M-19). Never graded PASS. Cost at grid 7: "
                        f"{dq_map_solves(7)} solves for the map"
                        + (f" + {iron_solves} for the iron loss (9 operating points x one electrical period)"
                           if d["age"] else "") + ".",
         "options": [imax,
                     _opt("v_dc", "DC link voltage", "float", d["v_dc"], "V", min=0.1, max=1e5,
                          hint="phase-voltage limit v_dc / sqrt(3) (linear SVPWM)"),
                     _opt("speed_max_rpm", "top speed (0 = auto)", "float", 0.0, "rpm", min=0.0, max=200000.0,
                          hint="0: 3 x base speed, or just past the largest reachable speed"),
                     _opt("iron_loss", "iron loss", "choice", d["iron_loss"], "-", choices=iron_choices,
                          labels=[{"m19_femm_example": "M-19, FEMM 5 example coefficients",
                                   "none": "none (copper loss only)"}[c] for c in iron_choices]),
                     _opt("fill_factor", "slot fill factor", "float", 0.45, "1", min=0.05, max=0.9,
                          hint="copper share of the slot area for the resistance estimate"),
                     _opt("temperature_c", "winding temperature", "float", 20.0, "degC", min=-40.0, max=220.0,
                          hint="copper resistivity temperature for the resistance estimate (20 C is optimistic: at "
                               "100-120 C copper loss is 1.31-1.39 x higher)"),
                     grid],
         "chart": chart, "default": False, "iron_solves": iron_solves},
    ]


# torque_vs_slip: slips = [0] + points - 1 log-spaced up to slip_max (same spread as the default sweep)
SLIP_FRACTIONS = (0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.5, 1.0)


def slips_for(slip_max: float, points: int) -> list[float]:
    """0 plus ``points - 1`` slips spaced logarithmically from slip_max / 200 to slip_max (the
    experiment's default spread: dense near the breakdown slip)."""
    n = int(points) - 1
    if n == 1:
        return [0.0, float(slip_max)]
    lo = math.log10(slip_max / 200.0)
    hi = math.log10(slip_max)
    return [0.0] + [float(f"{10 ** (lo + (hi - lo) * k / (n - 1)):.4g}") for k in range(n)]


def _unit(v: Any) -> tuple[float, float]:
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError, IndexError):
        return 0.0, 1.0
    n = math.hypot(x, y)
    return (x / n, y / n) if n > 0 else (0.0, 1.0)


def _round(v: float) -> float:
    return 0.0 if abs(v) < 1e-12 else float(f"{v:.4g}")


def _fmt_num(v: Any) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) else "?"


def clean_options(offer: dict, opts: dict | None) -> dict[str, Any]:
    """Options of one offer, coerced and range-checked; unknown keys are refused."""
    opts = dict(opts or {})
    spec = {o["name"]: o for o in offer["options"]}
    unknown = [k for k in opts if k not in spec]
    if unknown:
        raise OptionError(f"unknown option(s) for {offer['id']}: {unknown}", f"Options: {list(spec)}.", unknown[0])
    out = {}
    for name, o in spec.items():
        v = opts.get(name, o["default"])
        t = o["type"]
        if t == "bool":
            if not isinstance(v, bool):
                raise OptionError(f"{offer['id']}.{name} must be true or false", None, name)
        elif t == "choice":
            if v not in o["choices"]:
                raise OptionError(f"{offer['id']}.{name} = {v!r} is not one of {o['choices']}",
                                  f"Use one of {o['choices']}.", name)
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                raise OptionError(f"{offer['id']}.{name} must be a number", f"{o['label']} in {o['unit']}.", name)
            if t == "int":
                if float(v) != int(v):
                    raise OptionError(f"{offer['id']}.{name} must be a whole number", None, name)
                v = int(v)
            else:
                v = float(v)
            if ("min" in o and v < o["min"]) or ("max" in o and v > o["max"]):
                raise OptionError(f"{offer['id']}.{name} = {v} is outside {o.get('min')} .. {o.get('max')} {o['unit']}",
                                  f"{o['label']}: {o.get('min')} to {o.get('max')} {o['unit']}.", name)
        out[name] = v
    if offer["id"] == "cogging":
        need = cogging_min_steps(out["periods"])
        if out["steps"] < need:
            raise OptionError(f"cogging.steps = {out['steps']} is below {need} for {out['periods']:g} period(s): "
                              f"{COGGING_MIN_STEPS} samples per cogging period need steps >= 12 x periods + 1",
                              f"Use steps >= {need}, or fewer periods. {COGGING_STEPS_HINT}.", "steps")
    if offer["id"] in ("dq_map", "efficiency_map"):
        iron = offer.get("iron_solves", 0) if out.get("iron_loss", "none") != "none" else 0
        n = dq_map_solves(out["grid"], iron)
        if n > DQ_SOLVE_LIMIT:
            g = max(4, int(math.floor(math.sqrt(max(DQ_SOLVE_LIMIT - 7 - iron, 0) / 3))))
            raise OptionError(f"{offer['id']}: grid {out['grid']} needs {n} solves"
                              + (f" ({iron} of them for the iron loss)" if iron else "")
                              + f", above the limit of {DQ_SOLVE_LIMIT} per job",
                              f"Use grid <= {g}" + (" or iron loss 'none'" if iron else "") + ".", "grid")
    if offer["id"] == "force_vs_position" and out["dx"] == 0 and out["dy"] == 0:
        raise OptionError("force_vs_position: step x and step y cannot both be zero", "Give a non-zero step.", "dy")
    return out


# ----------------------------------------------------------------------------- calls

def call_spec(offer_id: str, opts: dict, meta: dict) -> tuple[str, list, dict]:
    """(function name, positional args after link, keyword args) for one offer; the same spec runs
    the experiment and writes the reproducing Python snippet."""
    circuits = list(meta.get("circuits") or [])
    if offer_id == "cogging":
        kw = {"slots": int(meta["slots"]), "poles": int(meta["poles"]), "steps": opts["steps"],
              "periods": opts["periods"], **_rotation_kw(meta)}
        return "experiments.cogging", [list(meta["rotate_groups"])], kw
    if offer_id == "back_emf":
        kw = {"poles": int(meta["poles"]), "rpm": opts["rpm"], "steps": opts["steps"], **_rotation_kw(meta)}
        kw.pop("torque_groups", None)
        est = (meta.get("estimate") or {}).get("psi_pm_peak_Wb")
        if isinstance(est, (int, float)):
            kw["psi_estimate"] = float(est)
        return "experiments.back_emf", [list(meta["rotate_groups"])], kw
    if offer_id == "torque_vs_angle":
        kw = {"start": 0.0, "stop": opts["stop"], "steps": opts["steps"],
              "drive": _drive(meta, opts["id"], opts["iq"]), **_rotation_kw(meta)}
        return "experiments.torque_vs_angle", [list(meta["rotate_groups"])], kw
    if offer_id == "inductance_dq":
        kw: dict[str, Any] = {"dq": _drive(meta, opts["id"], opts["iq"]),
                              "center": tuple(meta.get("center") or (0.0, 0.0))}
        if rotor_method(meta) == "age":
            kw["gap_boundary"] = meta.get("air_gap_boundary")
            kw.update(_gap_side_kw(meta))
        elif meta.get("torque_groups"):
            kw["torque_groups"] = list(meta["torque_groups"])
        return "experiments.inductance", [], kw
    if offer_id == "animation":
        n = opts["steps"]
        angles = [round(opts["stop"] * k / n, 9) for k in range(n)]
        kw = {"zero_currents": opts["zero_currents"], **_rotation_kw(meta)}
        return "animation.animate_rotation", [angles, list(meta["rotate_groups"])], kw
    if offer_id == "force_vs_position":
        return "experiments.force_vs_position", [[opts["group"]]], {"dx": opts["dx"], "dy": opts["dy"],
                                                                    "steps": opts["steps"]}
    if offer_id == "inductance":
        it = meta.get("inductance_test") if isinstance(meta.get("inductance_test"), dict) else {}
        return "experiments.inductance", [], {"circuits": list(it.get("circuits") or circuits),
                                              "current": opts["current"]}
    if offer_id == "inductance_vs_current":
        it = meta.get("inductance_test") or {}
        n = opts["points"]
        cur = [float(f"{opts['i_max'] * k / n:.6g}") for k in range(1, n + 1)]
        return "experiments.inductance", [], {"circuits": list(it.get("circuits") or circuits[:1]), "currents": cur}
    if offer_id in ("dq_map", "efficiency_map"):
        kw = {"i_max": opts["i_max"], "poles": int(meta["poles"]), "n_id": opts["grid"], "n_iq": opts["grid"],
              "rotate_groups": list(meta["rotate_groups"]), **_rotation_kw(meta)}
        if meta.get("slots"):
            kw["slots"] = int(meta["slots"])
        kw["theta0_deg"] = float(meta.get("theta0_deg", 0.0) or 0.0)
        if offer_id == "dq_map":
            return "experiments_dqmap.dq_map", [], kw
        from .. import experiments_dqmap

        kw.update({"v_dc": opts["v_dc"], "speed_max_rpm": opts["speed_max_rpm"] or None,
                   "iron_loss": None if opts["iron_loss"] == "none" else opts["iron_loss"],
                   "winding": experiments_dqmap.winding_from_template(meta, fill_factor=opts["fill_factor"],
                                                                     temperature_c=opts["temperature_c"])})
        return "experiments_dqmap.efficiency_map", [], kw
    if offer_id == "torque_vs_slip":
        kw = dict(meta["slip_test"])
        kw["circuits"] = list(kw.get("circuits") or circuits)
        if opts.get("average_positions") and meta.get("rotor_angles_one_pitch"):
            kw["rotor_angles"] = [float(a) for a in meta["rotor_angles_one_pitch"]]
        if meta.get("center"):
            kw.setdefault("center", tuple(meta["center"]))
        return "experiments_induction.torque_vs_slip", [slips_for(opts["slip_max"], opts["points"])], kw
    raise OptionError(f"unknown experiment {offer_id!r}")


def resolve(name: str) -> Callable[..., dict]:
    from .. import animation, experiments, experiments_dqmap, experiments_induction

    mod, fn = name.split(".")
    return getattr({"experiments": experiments, "animation": animation, "experiments_dqmap": experiments_dqmap,
                    "experiments_induction": experiments_induction}[mod], fn)


def run_offer(link, offer_id: str, opts: dict, meta: dict, out_dir, restore_path: str) -> dict:
    name, args, kw = call_spec(offer_id, opts, meta)
    return resolve(name)(link, *args, out_dir=out_dir, restore_path=restore_path, **kw)


def _py(v: Any) -> str:
    if isinstance(v, tuple):
        v = list(v)
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return repr(v)
    return repr(v)


def call_line(offer_id: str, opts: dict, meta: dict) -> str:
    name, args, kw = call_spec(offer_id, opts, meta)
    parts = ["link"] + [_py(a) for a in args] + [f"{k}={_py(v)}" for k, v in kw.items()]
    parts += ["out_dir=out", "restore_path=model"]
    return f"{name}({', '.join(parts)})"


def snippet(template: str, params: dict, chosen: list[tuple[str, dict]], meta: dict, version: str,
            job_id: str) -> str:
    """Python that reproduces a Studio job with the package API (build, solve, health, experiments)."""
    plist = ",\n".join(f"        {k!r}: {_py(v)}" for k, v in params.items())
    lines = [f'"""Reproduces FEMM Studio job {job_id} with the Python API (femm-studio {version}, pip install femm-studio)."""',
             "from pathlib import Path", "",
             "from femm_agent import animation, diagnostics, experiments, experiments_dqmap, experiments_induction, ipc, "
             "templates", "",
             'out = Path("femm-studio-run").resolve()     # any folder', "out.mkdir(exist_ok=True)",
             f'model = (out / "{template}.fem").as_posix()',
             "link = ipc.launch(port=ipc.pick_free_port())", "try:",
             f"    meta = templates.build(link, {template!r}, model, **{{", plist, "    })",
             '    link.call("mi_analyze", 1)', '    link.call("mi_loadsolution")',
             "    health = diagnostics.run(link, model, not_applicable=meta.get('health_not_applicable'))",
             '    print("health", health["summary"]["verdict"])',
             '    experiments.field_snapshot(link, out / "field_B.png")']
    for oid, opts in chosen:
        lines.append(f"    r = {call_line(oid, opts, meta)}")
        lines.append(f'    print({oid!r}, r["health_summary"]["verdict"], r["summary"])')
    lines += ["finally:", "    link.close()", ""]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- headline numbers

_HEADLINES: dict[str, list[tuple[str, str, str, float]]] = {
    # offer: (label, summary key, unit, display factor); "{c}" = first circuit
    "cogging": [("cogging torque, peak to peak", "peak_to_peak_Nm", "N*m", 1.0), ("cogging torque, RMS", "rms_Nm", "N*m", 1.0),
                ("cogging period", "period_deg", "deg", 1.0)],
    "back_emf": [("EMF fundamental, peak, {c}", "emf_fundamental_peak_V.{c}", "V", 1.0),
                 ("EMF THD, {c}", "emf_thd.{c}", "%", 100.0),
                 ("flux linkage fundamental, {c}", "psi_fundamental_Wb.{c}", "Wb", 1.0),
                 ("line-line EMF fundamental, peak", "emf_line_line_fundamental_V", "V", 1.0),
                 ("electrical frequency", "electrical_frequency_Hz", "Hz", 1.0)],
    "torque_vs_angle": [("mean torque", "mean_torque_Nm", "N*m", 1.0), ("torque ripple, peak to peak", "peak_to_peak_Nm", "N*m", 1.0)],
    "inductance_dq": [("PM flux linkage psi_pm", "psi_pm_Wb", "Wb", 1.0), ("Ld", "Ld_H", "mH", 1e3), ("Lq", "Lq_H", "mH", 1e3),
                      ("saliency Lq/Ld", "saliency_Lq_over_Ld", "1", 1.0)],
    "inductance": [("self inductance, {c}", "self_H.{c}", "mH", 1e3)],
    "inductance_vs_current": [("L secant at the smallest current, {c}", "L_secant_H.{c}.0", "mH", 1e3),
                              ("L secant at the largest current, {c}", "L_secant_H.{c}.-1", "mH", 1e3)],
    "torque_vs_slip": [("peak torque", "peak_torque_Nm", "N*m", 1.0), ("slip at peak torque", "slip_at_peak", "1", 1.0),
                       ("synchronous speed", "synchronous_speed_rpm", "rpm", 1.0)],
    "force_vs_position": [("force at start", "force_at_start_N", "N", 1.0), ("max |force|", "max_abs_force_N", "N", 1.0)],
    "dq_map": [("PM flux linkage psi_pm (map)", "psi_pm_Wb", "Wb", 1.0),
               ("Ld incremental at 0 A", "Ld_incremental_at_0_H", "mH", 1e3),
               ("Lq incremental at 0 A", "Lq_incremental_at_0_H", "mH", 1e3),
               ("MTPA torque at i_max", "mtpa_torque_at_i_max_Nm", "N*m", 1.0)],
    "efficiency_map": [("peak torque", "peak_torque_Nm", "N*m", 1.0), ("base speed", "base_speed_rpm", "rpm", 1.0),
                       ("max power on the envelope", "max_power_W", "kW", 1e-3),
                       ("max speed (omitted when unbounded)", "max_speed_rpm", "rpm", 1.0),
                       ("peak efficiency (estimate)", "peak_efficiency", "%", 100.0)],
    "animation": [("|B| max over frames", "B_max_T", "T", 1.0),
                  ("mean torque over frames", "torque_mean_Nm", "N*m", 1.0)],
}


def _dig(d: Any, path: str) -> Any:
    """``a.b.c`` into nested dicts; a part that is an integer (``0``, ``-1``) indexes a list."""
    for part in path.split("."):
        if isinstance(d, list) and re.fullmatch(r"-?\d+", part):
            i = int(part)
            if not -len(d) <= i < len(d):
                return None
            d = d[i]
        elif isinstance(d, dict) and part in d:
            d = d[part]
        else:
            return None
    return d


def headline(offer_id: str, res: dict, meta: dict) -> list[dict[str, Any]]:
    """Headline numbers of one experiment result, each with the experiment's health verdict. On a
    1/N sector the full-machine value is used when the experiment provides one."""
    c = (list(meta.get("circuits") or []) or ["A"])[0]
    verdict = (res.get("health_summary") or {}).get("verdict", "CHECK")
    full = (res.get("full_machine") or {}).get("summary") or {}
    out = []
    for label, key, unit, factor in _HEADLINES.get(offer_id, []):
        key = key.format(c=c)
        v = _dig(full, key)
        footing = "full machine" if v is not None else "as drawn"
        if v is None:
            v = _dig(res.get("summary") or {}, key)
        if isinstance(v, dict) and "re" in v:
            v = v["re"]
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        out.append({"label": label.format(c=c), "value": float(v) * factor, "unit": unit, "verdict": verdict,
                    "source": offer_id, "footing": footing if res.get("full_machine") else None})
    return out


# ----------------------------------------------------------------------------- analytic estimates vs FEM

def _first_row(res: dict, column: str) -> float | None:
    cols = res.get("columns") or []
    rows = res.get("rows") or []
    if column in cols and rows:
        v = rows[0][cols.index(column)]
        return float(v) if isinstance(v, (int, float)) else None
    return None


# estimate key -> (offer, how to get the FEM value, unused, label, unit). Only meta['estimate']['tolerance'][key]
# (a fraction stated by the template for that estimate) grades a row PASS / CHECK / FAIL; without it the row is
# informational (verdict "INFO": FEM, estimate, ratio), since a tolerance borrowed from another formula would
# grade the wrong thing.
ESTIMATE_LINKS: dict[str, tuple[str, Callable[[dict, dict, str], float | None], float, str, str]] = {
    "psi_pm_peak_Wb": ("back_emf", lambda r, o, c: _dig((r.get("full_machine") or {}).get("summary") or {},
                                                          f"psi_fundamental_Wb.{c}")
                       or _dig(r.get("summary") or {}, f"psi_fundamental_Wb.{c}"), 20.0,
                       "PM flux linkage, fundamental peak", "Wb"),
    "emf_peak_V_at_1000rpm": ("back_emf", lambda r, o, c: (lambda e: e * 1000.0 / o["rpm"] if e else None)(
        _dig((r.get("full_machine") or {}).get("summary") or {}, f"emf_fundamental_peak_V.{c}")
        or _dig(r.get("summary") or {}, f"emf_fundamental_peak_V.{c}")), 20.0, "EMF peak at 1000 rpm", "V"),
    "force_N": ("force_vs_position", lambda r, o, c: _first_row(r, "F_along_motion_N"), 15.0,
                "force at the built position", "N"),
    "inductance_H": ("inductance", lambda r, o, c: _dig(r.get("summary") or {}, f"self_H.{c}"), 60.0,
                     "self inductance", "H"),
    "psi_phase_peak_Wb_at_s0": ("torque_vs_slip", lambda r, o, c: _row_at(r, "slip", 0.0, f"psi_{c}_Wb"), 15.0,
                                "phase flux linkage at s -> 0 (magnetising)", "Wb"),
}


def _row_at(res: dict, key_col: str, key: float, column: str) -> float | None:
    cols = res.get("columns") or []
    if key_col not in cols or column not in cols:
        return None
    for row in res.get("rows") or []:
        if row[cols.index(key_col)] == key:
            v = row[cols.index(column)]
            return float(v) if isinstance(v, (int, float)) else None
    return None


def estimate_rows(meta: dict, results: dict[str, dict], options: dict[str, dict],
                  probe: dict | None = None) -> list[dict[str, Any]]:
    """Analytic estimate vs FEM for every estimate in ``meta['estimate']`` that a run experiment (or
    the gap probe of the solve stage) measures. With a tolerance stated in ``meta.estimate.tolerance``
    the row gets the PASS / CHECK / FAIL verdict of estimate_meta.verdict; without one it is
    informational (verdict "INFO", ``tolerance_pct`` None, FEM / estimate ``ratio``), never graded."""
    from .. import estimate_meta

    est = meta.get("estimate") or {}
    tol_map = est.get("tolerance") if isinstance(est.get("tolerance"), dict) else {}
    c = (list(meta.get("circuits") or []) or ["A"])[0]
    out = []
    pending: list[tuple[str, float | None, float, str, str, str]] = []
    for key, (oid, get, tol, label, unit) in ESTIMATE_LINKS.items():
        if key in est and oid in results and results[oid] is not None:
            try:
                fem = get(results[oid], options.get(oid) or {}, c)
            except Exception:
                fem = None
            pending.append((key, fem, tol, label, unit, oid))
    if probe and "gap_B_T" in est and probe.get("B_T") is not None:
        pending.append(("gap_B_T", probe["B_T"], 2.0, "gap flux density at the probe point", "T", "solve"))
    for key, fem, _tol, label, unit, oid in pending:
        ref = est.get(key)
        if not isinstance(ref, (int, float)) or fem is None:
            continue
        row = {"key": key, "label": label, "unit": unit, "analytic": float(ref), "fem": float(fem),
               "ratio": float(fem) / float(ref) if ref else None, "source": oid, "notes": est.get("notes")}
        if isinstance(tol_map.get(key), (int, float)):
            tol_pct = 100.0 * float(tol_map[key])
            v = estimate_meta.verdict(fem, float(ref), tol_pct)
            row.update({"diff_pct": v["diff_pct"], "tolerance_pct": tol_pct, "verdict": v["verdict"],
                        "message": v.get("message")})
        else:
            # a tolerance borrowed from another formula must not grade this one: informational only
            diff = 100.0 * (float(fem) - float(ref)) / abs(float(ref)) if ref else None
            row.update({"diff_pct": abs(diff) if diff is not None else None, "tolerance_pct": None,
                        "verdict": "INFO", "message": "no tolerance stated by the template: informational, not graded"})
        out.append(row)
    return out


_SAFE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
