"""Registry of parametric model templates (pure: no mcp import, FEMM only inside :func:`build`).

A template is a builder function (``builder(link, path, **params) -> metadata``) plus a parameter
schema: name, type, unit, default, bounds or choices, one-line description and a display group per
parameter. The schema is JSON-serialisable (:func:`describe`) so it can drive documentation tables,
GUI forms and agent tools alike; :func:`validate` checks unknown keys, types, ranges and each
template's own geometry rules before FEMM is touched; :func:`build` validates, builds and returns the
builder's metadata with ``template`` and ``parameters`` (the full, normalised parameter set) added.

Bad input raises :class:`TemplateInputError` (a ``ValueError`` with ``tool_input = True`` and a
``hint``), which the MCP envelope reports as ``ok: false`` with the hint.

Schema conventions: ``type`` is ``float``, ``int``, ``str``, ``choice`` or ``bool``; ``min`` / ``max``
are inclusive unless ``exclusive_min`` is true; ``nullable`` parameters accept ``None`` (its meaning
is in the description); ``unit`` is ``mm``, ``in``, ``deg``, ``A``, ``Hz``, ``MS/m``, ``1`` (dimensionless
numbers and counts) or ``-`` (names, choices and flags). Lengths are in the template's problem
``units``.
"""
from __future__ import annotations

import difflib
import math
from dataclasses import dataclass, field
from typing import Any, Callable

from . import benchmarks, estimate, templates_devices, templates_induction, templates_pm, winding

TYPES = ("float", "int", "str", "choice", "bool")
# Upper bounds of the count parameters. Slots, poles, rotor bars, coil span and sector: 1000 is
# above the largest machines drawn in 2D (large hydro generators have a few hundred slots and up to
# about 100 poles) and keeps validation cheap (winding.design is linear in the slot count: 3e6 slots
# took 16 s, 1000 take milliseconds), which matters because the Studio validates on every keystroke.
# Turns cost nothing to compute; 1e6 is above any wound component and only stops typos.
MAX_COUNT = 1000
MAX_TURNS = 1_000_000
GROUPS = ("geometry", "stator", "rotor", "magnets", "winding", "excitation", "materials", "domain", "mesh", "solver")


class TemplateInputError(ValueError):
    """Bad template name or parameters; the tool envelope shows ``ok: false`` with ``hint``."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class Param:
    name: str
    type: str
    unit: str
    default: Any
    description: str
    group: str
    min: float | None = None
    max: float | None = None
    exclusive_min: bool = False
    choices: tuple | None = None
    nullable: bool = False

    def schema(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "type": self.type, "unit": self.unit, "default": self.default,
                             "description": self.description, "group": self.group}
        if self.min is not None:
            d["min"] = self.min
            if self.exclusive_min:
                d["exclusive_min"] = True
        if self.max is not None:
            d["max"] = self.max
        if self.choices is not None:
            d["choices"] = list(self.choices)
        if self.nullable:
            d["nullable"] = True
        return d


@dataclass(frozen=True)
class Template:
    name: str
    family: str
    title: str
    description: str
    units: str
    params: tuple[Param, ...]
    builder: Callable[..., dict]
    check: Callable[[dict], list[tuple[str, str]]] | None = None
    aliases: dict = field(default_factory=dict)       # alias -> (target, converter(value) -> target value)
    returns: str = ""

    @property
    def summary(self) -> str:
        return self.description.split(". ")[0].rstrip(".") + "."


# ----------------------------------------------------------------------------- spec helpers

def _len(name, default, desc, group, unit="mm", min=0.0, exclusive_min=True, max=None, nullable=False):
    return Param(name, "float", unit, default, desc, group, min=min, max=max, exclusive_min=exclusive_min,
                 nullable=nullable)


def _mesh(name, default, what, unit="mm"):
    return Param(name, "float", unit, default, f"maximum element size in {what} ({unit}, FEMM block mesh size)",
                 "mesh", min=0.0, exclusive_min=True)


PRECISION = Param("precision", "float", "1", 1e-8, "solver precision (relative residual, mi_probdef)", "solver",
                  min=0.0, max=1e-3, exclusive_min=True)
SMARTMESH = Param("smartmesh", "bool", "-", False, "FEMM smart mesh (finer automatic mesh, about 3x the elements)",
                  "mesh")
STEEL = Param("steel", "str", "-", "M-19 14 mil", "FEMM 5 library name of the lamination steel", "materials")
MAGNET = Param("magnet", "str", "-", "N42", "FEMM 5 library name of the magnet grade", "materials")
DEPTH = _len("depth", 50.0, "stack length (out of plane)", "geometry")


def _poles_alias(v: Any) -> int:
    return 2 * estimate.resolve_pole_pairs(None, v, "pole_pairs")


POLES_ALIAS = {"pole_pairs": ("poles", _poles_alias)}


def _poles(default: int) -> Param:
    return Param("poles", "int", "1", default, "number of magnet poles 2p (even); pole_pairs = p is accepted instead",
                 "rotor", min=2, max=MAX_COUNT)


def _slots(default: int) -> Param:
    return Param("slots", "int", "1", default, "number of stator slots Q", "stator", min=3, max=MAX_COUNT)


def _stator_common(slot_open, tip_h, slot_w, slot_depth) -> tuple[Param, ...]:
    return (
        _len("slot_open", slot_open, "slot opening width at the bore", "stator"),
        _len("tip_h", tip_h, "radial height of the tooth tips (slot opening depth)", "stator"),
        _len("slot_w", slot_w, "slot width (parallel-sided slots)", "stator"),
        _len("slot_depth", slot_depth, "radial depth of the slot below the tooth tips", "stator"),
    )


def _material_ok(name: str, what: str) -> list[tuple[str, str]]:
    if not isinstance(name, str) or not name.strip():
        return [(f"{what} must be a material name", "Use a FEMM 5 library name (femm_material_search).")]
    return []


def _linear_or_library(v: str, what: str) -> list[tuple[str, str]]:
    if v.startswith("linear:"):
        try:
            mu = float(v.split(":", 1)[1])
        except ValueError:
            mu = float("nan")
        if not (math.isfinite(mu) and mu > 0):
            return [(f"{what}={v!r}: 'linear:<mu_r>' needs a positive number", "Use e.g. 'linear:2000'.")]
        return []
    return _material_ok(v, what)


# ----------------------------------------------------------------------------- cross-parameter checks

def _check_ccore(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["iron"], "iron")
    x0, w, H = p["outer_w"] / 2, p["core_width"], p["outer_h"]
    if x0 - w - 2 <= 0:
        out.append((f"no room for the coil inside the U: outer_w/2 - core_width - 2 = {x0 - w - 2:.3f} mm "
                    "(the coil is 2 mm clear of each leg)", "Increase outer_w or reduce core_width."))
    if H - w - 4 <= 0:
        out.append((f"no room for the coil: outer_h - core_width - 4 = {H - w - 4:.3f} mm (the coil needs 1 mm "
                    "clearance below and 3 mm above it)", "Increase outer_h or reduce core_width."))
    if p["abc_radius"] is not None:
        size = max(p["outer_w"], H + p["gap"] + p["armature_h"])
        if p["abc_radius"] <= 0.75 * size:
            out.append((f"abc_radius {p['abc_radius']} mm does not enclose the model (size {size} mm)",
                        "Use abc_radius >= 1.5 x the model size, or null for 3 x."))
        elif not out:
            # the coil under the base reaches below y = 0 (benchmarks.build_ccore)
            top, ci, ch = H + p["gap"] + p["armature_h"], x0 - w - 2, min(8.0, H - w - 4)
            ext = templates_devices._farthest((0.0, top / 2), [(x0, 0.0), (x0, top), (ci, -1.0 - ch)])
            out += templates_devices.abc_problem(p["abc_radius"], ext)
    return out


def _check_coilgun(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["slug_material"], "slug_material")
    ri, ro, L, R, z, D = p["coil_ri"], p["coil_ro"], p["coil_len"], p["slug_radius"], p["slug_z"], p["domain_radius"]
    if ro <= ri:
        out.append((f"coil_ro {ro} in <= coil_ri {ri} in", "Use coil_ro > coil_ri."))
    dx = max(ri - 0.0, 0.0)
    dz = max(abs(z) - L / 2, 0.0)
    if math.hypot(dx, dz) <= R:
        out.append((f"the slug (radius {R} in at z = {z} in) overlaps the coil (inner radius {ri} in, length {L} in)",
                    "Use slug_radius < coil_ri, or move the slug outside the coil with slug_z."))
    corner = math.hypot(ro + 0.5, L)
    if max(math.hypot(ro, L / 2), abs(z) + R, corner) >= D:
        out.append((f"domain_radius {D} in does not enclose the coil, slug and the air label at "
                    f"({ro + 0.5}, {L}) in", "Increase domain_radius (about 3x the coil size)."))
    return out


def _spm_balance(slots: int, p: int) -> list[tuple[str, str]]:
    off = 180.0 / slots
    sides = [[list(s)] for s in benchmarks.spm_slot_phases(slots, p, off)]
    res = winding.analyse(sides, [off + k * 360.0 / slots for k in range(slots)], p)
    if not res["balanced"]:
        return [(f"the spm benchmark's single-layer winding (benchmarks.spm_slot_phases) is not balanced for "
                 f"{slots} slots / {2 * p} poles: {res['reason']}",
                 "Use a combination with whole slots per pole per phase (e.g. 12/4, 24/4, 36/6, 18/6) or the "
                 "ipm / spm_outer templates, whose winding comes from the star of slots (winding.design).")]
    return []


def _check_spm(p: dict) -> list[tuple[str, str]]:
    from . import benchmarks_sector as bs

    out = _material_ok(p["steel"], "steel") + _material_ok(p["magnet"], "magnet")
    pp = p["poles"] // 2
    Rs = p["rotor_r"] + p["magnet_t"] + p["gap"]
    out += templates_pm.stator_checks(p["slots"], Rs, p["slot_open"], p["tip_h"], p["slot_w"], p["slot_depth"],
                                      p["stator_or"], False)
    out += _spm_balance(p["slots"], pp)
    if not out:
        try:
            n = bs.resolve_sector(p["sector"], p["slots"], p["poles"],
                                  benchmarks.spm_slot_phases(p["slots"], pp, 180.0 / p["slots"]))
        except bs.SectorError as e:
            out.append((str(e), e.hint or ""))
            n = None
        if n and p["rotor_method"] not in (None, "age"):
            out.append((f"rotor_method={p['rotor_method']!r} cannot run on a sector",
                        "Use rotor_method='age' (or null) with a sector."))
    return out


def _check_round_wire(p: dict) -> list[tuple[str, str]]:
    if p["boundary_radius"] <= p["radius"]:
        return [(f"boundary_radius {p['boundary_radius']} mm <= wire radius {p['radius']} mm",
                 "Use boundary_radius > radius (10x is typical).")]
    # measured (FEMM 5, build 06Oct2026): an air annulus of 0.02 % of the radius fails to mesh ("a region
    # has no material assigned"), 0.1 % meshes; 1 % keeps a margin
    if p["boundary_radius"] < 1.01 * p["radius"]:
        return [(f"boundary_radius {p['boundary_radius']} mm leaves an air annulus thinner than 1 % of the wire radius "
                 f"{p['radius']} mm (FEMM cannot mesh it)", "Use boundary_radius >= 1.01 x radius (10x is typical).")]
    return []


def _winding_checks(p: dict) -> list[tuple[str, str]]:
    out = []
    if p["layers"] == 1 and p["coil_span"] is not None:
        out.append(("coil_span applies to double-layer windings only",
                    "Leave coil_span null for layers=1, or use layers=2."))
        return out
    if p["coil_span"] is not None and p["coil_span"] >= p["slots"]:
        out.append((f"coil_span {p['coil_span']} >= slots {p['slots']}", "Use 1 <= coil_span < slots."))
        return out
    w = winding.design(p["slots"], poles=p["poles"], layers=p["layers"], coil_span=p["coil_span"])
    if not w["feasible"]:
        out.append((f"no balanced 3-phase winding for {p['slots']} slots / {p['poles']} poles / {p['layers']} "
                    f"layer(s): {w['reason']}", "Pick another slot/pole/layer combination: Q must be a multiple of "
                                                "3 t with t = gcd(Q, p); a single layer needs an even Q."))
    if p["layers"] == 2 and p["turns_per_slot"] % 2:
        out.append((f"turns_per_slot={p['turns_per_slot']} must be even for a double-layer winding (each layer "
                    "gets half)", "Use an even turns_per_slot, or layers=1."))
    return out


def _check_ipm(p: dict) -> list[tuple[str, str]]:
    # cheap geometry first, the star-of-slots winding (winding.design) last
    out = _material_ok(p["steel"], "steel") + _material_ok(p["magnet"], "magnet")
    geo = templates_pm.ipm_pole_geometry(layout=p["layout"], rotor_or=p["rotor_or"], bridge=p["bridge"],
                                         magnet_w=p["magnet_w"], magnet_t=p["magnet_t"], pocket_len=p["pocket_len"],
                                         rib=p["rib"], v_angle=p["v_angle"], poles=p["poles"])
    out += geo["problems"]
    out += templates_pm.stator_checks(p["slots"], p["rotor_or"] + p["gap"], p["slot_open"], p["tip_h"], p["slot_w"],
                                      p["slot_depth"], p["stator_or"], False)
    return out + _winding_checks(p)


def _check_induction(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["steel"], "steel")
    out += templates_induction.rotor_checks(rotor_or=p["rotor_or"], rotor_bars=p["rotor_bars"], bar_type=p["bar_type"],
                                            bridge=p["bridge"], bar_w=p["bar_w"], bar_depth=p["bar_depth"],
                                            bar_open=p["bar_open"])
    out += templates_pm.stator_checks(p["slots"], p["rotor_or"] + p["gap"], p["slot_open"], p["tip_h"], p["slot_w"],
                                      p["slot_depth"], p["stator_or"], False)
    if p["rotor_bars"] == p["slots"]:
        out.append((f"rotor_bars = slots = {p['slots']}: the rotor locks (cogging at standstill, cusps in the torque)",
                    "Use a rotor bar count different from the slot count (e.g. 36 slots / 28 bars)."))
    return out + _winding_checks(p)


def _check_inductor_ei(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["core"], "core")
    out += templates_devices.inductor_ei_checks(**{k: p[k] for k in (
        "center_w", "outer_w", "window_w", "window_h", "yoke", "i_h", "gap", "gap_location", "coil_clearance")})
    return out + templates_devices.abc_problem(p["abc_radius"], templates_devices.inductor_ei_abc_extent(**p))


def _check_transformer(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["core"], "core")
    out += templates_devices.transformer_checks(**{k: p[k] for k in (
        "core_type", "leg_w", "outer_w", "window_w", "window_h", "leg_clearance", "primary_build", "duct",
        "secondary_build", "winding_h")})
    return out + templates_devices.abc_problem(p["abc_radius"], templates_devices.transformer_abc_extent(**p))


def _check_solenoid(p: dict) -> list[tuple[str, str]]:
    out = _linear_or_library(p["steel"], "steel")
    out += templates_devices.solenoid_checks(**{k: p[k] for k in (
        "frame_or", "frame_h", "shell_t", "plate_t", "hole_r", "plunger_r", "plunger_len", "stop_len", "gap",
        "coil_ri", "coil_clearance")})
    return out + templates_devices.abc_problem(p["abc_radius"], templates_devices.solenoid_abc_extent(**p))


def _check_spm_outer(p: dict) -> list[tuple[str, str]]:
    out = _material_ok(p["steel"], "steel") + _material_ok(p["magnet"], "magnet")
    out += templates_pm.spm_outer_checks(stator_ir=p["stator_ir"], stator_or=p["stator_or"], gap=p["gap"],
                                         magnet_t=p["magnet_t"], rotor_or=p["rotor_or"], magnet_arc=p["magnet_arc"])
    out += templates_pm.stator_checks(p["slots"], p["stator_or"], p["slot_open"], p["tip_h"], p["slot_w"],
                                      p["slot_depth"], p["stator_ir"], True)
    return out + _winding_checks(p)


# ----------------------------------------------------------------------------- registry

_WINDING = (
    Param("layers", "int", "1", 1, "winding layers: 1 (single) or 2 (double, coil sides side by side)", "winding",
          min=1, max=2),
    Param("coil_span", "int", "1", None, "coil span in slot pitches (double layer only); null = floor(Q / 2p), "
                                         "at least 1", "winding", min=1, max=MAX_COUNT, nullable=True),
)

_MACHINE_RETURNS = ("metadata: groups (rotor 1, stator iron 2, coils 3), circuits A/B/C, rotate_groups, torque_groups, "
                    "air_gap_boundary, air_gap_rotor_side (the experiments' gap_side), rotor_method, slot_phases (per slot, per layer [phase, sign]), winding "
                    "(q, t, kw1, kw), radii_mm, d_axis_angle_deg and theta0_deg (0: d-axis on phase A at rotor angle "
                    "0), drive (template for experiments' drive/dq dicts), estimate {gap_B_T, gap_B1_peak_T, "
                    "psi_pm_peak_Wb, cogging_period_deg, tolerance, notes}")

TEMPLATES: dict[str, Template] = {}


def _register(t: Template) -> None:
    names = [q.name for q in t.params]
    assert len(names) == len(set(names)), t.name
    for q in t.params:
        assert q.type in TYPES and q.group in GROUPS and q.unit and q.description, (t.name, q)
        assert q.type != "int" or q.max is not None, f"{t.name}.{q.name}: every count needs a maximum"
    TEMPLATES[t.name] = t


_register(Template(
    name="ccore", family="actuator", title="C-core actuator (U-core + armature)",
    description=("Planar U-core with legs up, an I-armature above it across two equal air gaps and a coil around "
                 "the base, closed by an mi_makeABC open boundary. Validation model for gap flux density, "
                 "inductance and force against the magnetic-circuit formulas (the formulas ignore fringing)."),
    units="millimeters",
    params=(
        _len("gap", 1.0, "air gap between each leg and the armature (each of the two gaps)", "geometry"),
        _len("core_width", 10.0, "width of the legs and of the base", "geometry"),
        _len("outer_w", 60.0, "outer width of the U-core", "geometry"),
        _len("outer_h", 40.0, "outer height of the U-core (bottom of the base to the pole faces)", "geometry"),
        _len("armature_h", 10.0, "thickness of the armature bar", "geometry"),
        _len("depth", 20.0, "stack depth (out of plane)", "geometry"),
        Param("turns", "int", "1", 200, "turns of each coil side (circuit 'coil', +turns above and -turns below the "
                                        "base, in series)", "winding", min=1, max=MAX_TURNS),
        Param("current", "float", "A", 2.0, "DC current of circuit 'coil' (current per turn)", "excitation"),
        Param("iron", "str", "-", "linear:2000", "core and armature material: a FEMM 5 library name or "
                                                  "'linear:<mu_r>'", "materials"),
        Param("abc_radius", "float", "mm", None, "radius of the mi_makeABC open boundary; null = 3 x the larger "
                                                  "model dimension", "domain", min=0.0, exclusive_min=True,
              nullable=True),
        PRECISION,
    ),
    builder=benchmarks.build_ccore, check=_check_ccore,
    returns="metadata: groups {armature 1, core 2, coil 3}, circuits ['coil'], probe_gap_point, estimate "
            "{gap_B_T, inductance_H, force_N, notes}"))

_register(Template(
    name="coilgun", family="actuator", title="Axisymmetric coil and iron slug (coilgun)",
    description=("Axisymmetric coil with a spherical iron slug on the axis, in inches, like FEMM's coilgun.fem but "
                 "with a circuit (flux linkage available) and an mi_makeABC open boundary. Slug = group 1, moved "
                 "along z (dy) for force vs position; the defaults give 10 A/mm^2 in the coil."),
    units="inches",
    params=(
        _len("slug_radius", 0.15625, "radius of the spherical slug", "geometry", unit="in"),
        Param("slug_z", "float", "in", 0.0, "axial position of the slug centre (coil centre at z = 0)", "geometry"),
        _len("coil_ri", 0.25, "coil inner radius", "geometry", unit="in"),
        _len("coil_ro", 1.25, "coil outer radius", "geometry", unit="in"),
        _len("coil_len", 1.5, "coil length (axial)", "geometry", unit="in"),
        Param("turns", "int", "1", 1000, "coil turns (circuit 'coil')", "winding", min=1, max=MAX_TURNS),
        Param("current", "float", "A", 9.677, "DC current of circuit 'coil' (current per turn)", "excitation"),
        Param("slug_material", "str", "-", "linear:2500", "slug material: a FEMM 5 library name or 'linear:<mu_r>'",
              "materials"),
        _len("domain_radius", 4.0, "radius of the mi_makeABC open boundary", "domain", unit="in"),
        PRECISION,
    ),
    builder=benchmarks.build_coilgun, check=_check_coilgun,
    returns="metadata: groups {slug 1, coil 3}, circuits ['coil'], J_A_per_mm2, estimate {B_center_no_slug_T}"))

_register(Template(
    name="spm", family="pm-machine", title="Inner-rotor surface-PM machine (validated benchmark)",
    description=("Planar inner-rotor surface-PM machine with a single-layer distributed winding, the validated SPM "
                 "benchmark (default 12 slots / 4 poles, N42, M-19 14 mil, about 10k elements). Rotor by "
                 "rotate-and-remesh or a periodic air-gap element; sector=N draws 1/N of it."),
    units="millimeters",
    params=(
        _slots(12), _poles(4),
        _len("rotor_r", 20.0, "rotor iron radius (under the magnets)", "rotor"),
        _len("magnet_t", 3.0, "radial magnet thickness", "magnets"),
        _len("gap", 1.5, "mechanical air gap (magnet surface to bore)", "rotor"),
        _len("stator_or", 50.0, "stator outer radius", "stator"),
        *_stator_common(2.0, 1.0, 5.0, 12.0),
        DEPTH,
        Param("turns_per_slot", "int", "1", 20, "turns of the coil side in each slot (series circuits A, B, C)",
              "winding", min=1, max=MAX_TURNS),
        STEEL, MAGNET,
        Param("rotor_method", "choice", "-", None, "rotor motion: 'rotate' (rotate groups [1, 10] and re-mesh) or "
                                                   "'age' (periodic air-gap element 'AGE'); null = 'rotate' for the "
                                                   "full machine, 'age' for a sector", "rotor",
              choices=("rotate", "age"), nullable=True),
        Param("sector", "int", "1", None, "draw 1/N of the machine with (anti)periodic cut lines (null or 1 = full "
                                          "machine; N must divide slots, poles and the winding)", "geometry", min=1,
              max=MAX_COUNT, nullable=True),
        _mesh("mesh_gap", 0.5, "the air gap"), _mesh("mesh_magnet", 1.5, "the magnets"),
        _mesh("mesh_iron", 2.5, "rotor and stator iron"), _mesh("mesh_coil", 2.5, "the coils"),
        SMARTMESH, PRECISION,
    ),
    builder=benchmarks.build_spm, check=_check_spm, aliases=POLES_ALIAS,
    returns="metadata: groups (rotor 1, rotor-side air 10 with rotate, stator 2, coils 3), circuits A/B/C, "
            "rotate_groups, torque_groups, air_gap_boundary, slot_phases, radii_mm, estimate {gap_B_T, "
            "psi_pm_peak_Wb, cogging_period_deg, emf_peak_V_at_1000rpm}; sector keys with sector=N"))

_register(Template(
    name="round_wire", family="conductor", title="Round copper wire in an A = 0 circle",
    description=("Planar round copper wire inside an A = 0 circle (the return path), 1 m deep by default. "
                 "Validation model for DC and AC resistance and inductance against the exact Bessel internal "
                 "impedance (estimate.round_wire_internal_impedance)."),
    units="millimeters",
    params=(
        _len("radius", 5.0, "wire radius", "geometry"),
        _len("boundary_radius", 50.0, "radius of the A = 0 circle (return path)", "domain"),
        _len("depth", 1000.0, "wire length (out of plane)", "geometry"),
        Param("current", "float", "A", 1.0, "current of circuit 'wire'; with frequency > 0 the peak amplitude of "
                                            "the phasor", "excitation"),
        Param("frequency", "float", "Hz", 50.0, "frequency of the time-harmonic solve (0 = magnetostatic)",
              "excitation", min=0.0),
        _mesh("mesh_wire", 0.25, "the wire (resolve the skin depth at the highest frequency)"),
        PRECISION,
    ),
    builder=benchmarks.build_round_wire, check=_check_round_wire,
    returns="metadata: circuits ['wire'], sigma_S_per_m, estimate {R_dc_ohm, L_dc_H, L_external_H}"))

_register(Template(
    name="ipm", family="pm-machine", title="Inner-rotor interior-PM machine (flat or V magnets)",
    description=("Planar inner-rotor interior-PM machine with one magnet bar per pole (layout 'flat') or two magnets "
                 "in a V (layout 'v'), air pockets from the magnet ends to bridges under the rotor surface, and the "
                 "SPM benchmark's parallel-slot stator with a star-of-slots winding. The rotor moves through a "
                 "periodic air-gap element 'AGE'; full machine only (no sector)."),
    units="millimeters",
    params=(
        _slots(24), _poles(4), *_WINDING,
        Param("layout", "choice", "-", "v", "magnet arrangement per pole: 'flat' (one bar) or 'v' (two magnets)",
              "magnets", choices=("flat", "v")),
        _len("rotor_or", 35.0, "rotor outer radius", "rotor"),
        _len("gap", 1.0, "mechanical air gap", "rotor"),
        _len("stator_or", 65.0, "stator outer radius", "stator"),
        *_stator_common(2.0, 1.0, 4.5, 14.0),
        _len("magnet_w", 18.0, "magnet width (flat: the bar; v: each of the two magnets)", "magnets"),
        _len("magnet_t", 3.5, "magnet thickness (along the magnetisation)", "magnets"),
        Param("v_angle", "float", "deg", 120.0, "included angle between the two magnets of a V pole, opening "
                                                "towards the air gap (layout 'v' only)", "magnets", min=40.0,
              max=170.0),
        _len("rib", 1.5, "width of the centre rib between the two magnets of a V pole (layout 'v' only)", "rotor"),
        _len("bridge", 1.0, "bridge thickness between the air pockets and the rotor surface", "rotor"),
        _len("pocket_len", 2.0, "length of the air pocket beyond the pole-side corner of each magnet end, along the "
                                "magnet up to the bridge", "rotor"),
        DEPTH,
        Param("turns_per_slot", "int", "1", 20, "turns per slot (all coil sides; a double layer gets half per layer)",
              "winding", min=1, max=MAX_TURNS),
        STEEL, MAGNET,
        _mesh("mesh_gap", 0.35, "the air-gap layers"), _mesh("mesh_magnet", 1.0, "magnets and air pockets"),
        _mesh("mesh_iron", 2.5, "rotor and stator iron"), _mesh("mesh_coil", 2.0, "the coils"),
        SMARTMESH, PRECISION,
    ),
    builder=templates_pm.build_ipm, check=_check_ipm, aliases=POLES_ALIAS,
    returns=_MACHINE_RETURNS + "; layout, pole_geometry"))

_register(Template(
    name="spm_outer", family="pm-machine", title="Outer-rotor surface-PM machine",
    description=("Planar outer-rotor surface-PM machine: slotted stator inside with a star-of-slots winding (default "
                 "12 slots / 10 poles, double-layer tooth coils), magnets on the inner surface of the rotor "
                 "back-iron outside. The rotor moves through a periodic air-gap element 'AGE' whose OUTER side is "
                 "the rotor (experiments: gap_side='outer'), or by rotate-and-remesh (groups 1 and 10) with "
                 "rotor_method='rotate'; full machine only (no sector)."),
    units="millimeters",
    params=(
        _slots(12), _poles(10),
        Param("layers", "int", "1", 2, "winding layers: 1 (single) or 2 (double, coil sides side by side)", "winding",
              min=1, max=2),
        _WINDING[1],
        _len("stator_ir", 15.0, "stator yoke inner radius (air hub inside; 0 = solid)", "stator", exclusive_min=False),
        _len("stator_or", 40.0, "stator outer radius (the bore, at the air gap)", "stator"),
        _len("gap", 1.0, "mechanical air gap (stator to magnet surface)", "rotor"),
        _len("magnet_t", 3.0, "radial magnet thickness", "magnets"),
        Param("magnet_arc", "float", "1", 0.9, "magnet arc as a fraction of the pole pitch (1 = magnets touch)",
              "magnets", min=0.0, max=1.0, exclusive_min=True),
        _len("rotor_or", 52.0, "rotor outer radius (A = 0 on this surface)", "rotor"),
        *_stator_common(2.0, 1.5, 4.5, 7.0),
        DEPTH,
        Param("turns_per_slot", "int", "1", 40, "turns per slot (all coil sides; a double layer gets half per layer)",
              "winding", min=1, max=MAX_TURNS),
        STEEL, MAGNET,
        Param("rotor_method", "choice", "-", "age", "rotor motion: 'age' (periodic air-gap element 'AGE', rotor on "
                                                    "its outer side, mesh unchanged between steps) or 'rotate' "
                                                    "(rotate groups [1, 10] and re-mesh)", "rotor",
              choices=("age", "rotate")),
        _mesh("mesh_gap", 0.35, "the air gap"), _mesh("mesh_magnet", 1.0, "the magnets"),
        _mesh("mesh_iron", 2.5, "rotor and stator iron"), _mesh("mesh_coil", 2.0, "the coils"),
        SMARTMESH, PRECISION,
    ),
    builder=templates_pm.build_spm_outer, check=_check_spm_outer, aliases=POLES_ALIAS,
    returns=_MACHINE_RETURNS + "; magnet_arc"))

_register(Template(
    name="induction", family="induction-machine", title="Three-phase squirrel-cage induction motor (inner rotor)",
    description=("Planar three-phase squirrel-cage induction motor: the PM templates' parallel-slot stator with a "
                 "star-of-slots winding, a cage rotor of closed or semi-closed bars. Time-harmonic at the slip "
                 "frequency with the rotor at standstill (rotor frame); each bar is a solid conductor in no circuit, "
                 "i.e. shorted by ideal end rings (end_ring_factor lumps an end-ring resistance into the bars), skew "
                 "and end leakage neglected. Current-fed: balanced peak phasors in circuits A, B, C. "
                 "femm_experiment_torque_vs_slip sweeps the slip."),
    units="millimeters",
    params=(
        _slots(36), _poles(4),
        Param("layers", "int", "1", 2, "winding layers: 1 (single) or 2 (double, coil sides side by side)", "winding",
              min=1, max=2),
        _WINDING[1],
        Param("rotor_bars", "int", "1", 28, "number of rotor bars (must differ from slots)", "rotor", min=4,
              max=MAX_COUNT),
        Param("bar_type", "choice", "-", "semi-closed", "rotor slots: 'closed' (an iron bridge of thickness `bridge` "
                                                         "over each bar) or 'semi-closed' (an air opening of width "
                                                         "`bar_open` through it)", "rotor",
              choices=("closed", "semi-closed")),
        _len("rotor_or", 44.5, "rotor outer radius", "rotor"),
        _len("gap", 0.5, "mechanical air gap", "rotor"),
        _len("stator_or", 75.0, "stator outer radius", "stator"),
        *_stator_common(2.0, 1.0, 4.0, 14.0),
        _len("bar_w", 3.5, "rotor bar width (parallel-sided bars)", "rotor"),
        _len("bar_depth", 9.0, "radial depth of a rotor bar", "rotor"),
        _len("bridge", 0.5, "iron bridge (closed) or opening depth (semi-closed) between bar top and rotor surface",
             "rotor"),
        _len("bar_open", 1.0, "width of the bar opening at the rotor surface (semi-closed only)", "rotor"),
        _len("depth", 80.0, "stack length (out of plane)", "geometry"),
        Param("turns_per_slot", "int", "1", 30, "turns per slot (all coil sides; a double layer gets half per layer)",
              "winding", min=1, max=MAX_TURNS),
        Param("bar_conductivity", "float", "MS/m", 34.45, "bar conductivity (34.45 = FEMM's 'Aluminum, 1100'; "
                                                          "copper 58)", "materials", min=0.0, exclusive_min=True),
        Param("end_ring_factor", "float", "1", 0.0, "referred end-ring resistance / bar resistance, lumped into the "
                                                    "bars as conductivity / (1 + factor); 0 = ideal end rings",
              "rotor", min=0.0),
        Param("frequency", "float", "Hz", 50.0, "supply frequency", "excitation", min=0.0, exclusive_min=True),
        Param("slip", "float", "1", 0.05, "slip s; the model is solved at the slip frequency s x frequency (0 builds a "
                                          "magnetostatic problem)", "excitation", min=0.0),
        Param("current", "float", "A", 4.0, "peak phase current (balanced phasors I, I/-120, I/+120 in A, B, C)",
              "excitation", min=0.0),
        Param("steel", "str", "-", "M-19 14 mil", "stator and rotor steel: a FEMM 5 library name or 'linear:<mu_r>'",
              "materials"),
        _mesh("mesh_gap", 0.15, "the air gap and the slot openings"), _mesh("mesh_bar", 1.0, "the rotor bars"),
        _mesh("mesh_iron", 2.5, "rotor and stator iron"), _mesh("mesh_coil", 2.0, "the stator coils"),
        SMARTMESH, PRECISION,
    ),
    builder=templates_induction.build_induction, check=_check_induction, aliases=POLES_ALIAS,
    returns=("metadata: groups {rotor 1, stator 2, coils 3, bars 4}, circuits A/B/C, rotor_groups / torque_groups "
             "[1, 4], bar_groups [4], slot_phases, winding (q, kw1), slip, slip_frequency_Hz, phase_currents_A, "
             "slip_test (arguments for femm_experiment_torque_vs_slip), bar_pitch_deg, rotor_angles_one_pitch "
             "(rotor_angles for position averaging), modelling (what is neglected), estimate "
             "{magnetising_inductance_H, psi_phase_peak_Wb_at_s0, gap_B1_peak_T_at_s0, rotor_resistance_referred_ohm, "
             "slip_at_max_torque_current_fed, torque_max_current_fed_upper_Nm, tolerance, notes}")))

_LIN_LIB = "a FEMM 5 library name or 'linear:<mu_r>'"

_register(Template(
    name="inductor_ei", family="inductor", title="Gapped EI-core inductor (planar)",
    description=("Planar EI-core inductor: E-core with legs up, I-bar on top, a coil around the centre leg filling "
                 "both windows, an air gap in the centre leg only or in all three legs, closed by an mi_makeABC open "
                 "boundary. Inductance from flux linkage against a 2D reluctance estimate with Roters fringing and "
                 "window leakage; L(I) with a library steel shows saturation."),
    units="millimeters",
    params=(
        _len("gap", 1.0, "air gap length (centre leg, or each leg with gap_location='all')", "geometry"),
        Param("gap_location", "choice", "-", "center", "'center' (centre leg shortened, outer legs touch the I-bar) "
                                                       "or 'all' (I-bar lifted by gap over all three legs)",
              "geometry", choices=("center", "all")),
        _len("center_w", 20.0, "centre leg width", "geometry"),
        _len("outer_w", 10.0, "outer leg width", "geometry"),
        _len("window_w", 10.0, "width of each winding window", "geometry"),
        _len("window_h", 30.0, "height of the winding windows (E-core leg length above the back)", "geometry"),
        _len("yoke", 10.0, "thickness of the E-core back", "geometry"),
        _len("i_h", 10.0, "thickness of the I-bar", "geometry"),
        _len("depth", 20.0, "stack depth (out of plane)", "geometry"),
        _len("coil_clearance", 1.0, "clearance between the coil and the core on every side", "winding"),
        Param("turns", "int", "1", 100, "coil turns (circuit 'coil': +turns in the left window, -turns in the right)",
              "winding", min=1, max=MAX_TURNS),
        Param("current", "float", "A", 1.0, "DC current of circuit 'coil'", "excitation"),
        Param("core", "str", "-", "M-19 14 mil", f"core material: {_LIN_LIB}", "materials"),
        Param("abc_radius", "float", "mm", None, "radius of the mi_makeABC open boundary; null = 3 x the larger core "
                                                  "dimension", "domain", min=0.0, exclusive_min=True, nullable=True),
        _mesh("mesh_gap", 0.25, "along the gap faces (segment size)"), _mesh("mesh_core", 2.0, "the core"),
        _mesh("mesh_coil", 1.5, "the coil"), PRECISION,
    ),
    builder=templates_devices.build_inductor_ei, check=_check_inductor_ei,
    returns=("metadata: groups {i_bar 1, core 2, coil 3}, circuits ['coil'], probe_gap_point, J_A_per_mm2, estimate "
             "{inductance_H (gap with fringing + window leakage), inductance_no_fringing_H, flux_linkage_Wb, "
             "tolerance, notes}")))

_register(Template(
    name="transformer", family="transformer", title="Single-phase two-winding transformer (planar, shell or core type)",
    description=("Planar single-phase transformer with concentric primary (inner) and secondary windings: shell type "
                 "(windings on the centre leg, two windows) or core type (windings on one leg, one side in the window "
                 "and one outside), closed by an mi_makeABC open boundary. Open-circuit turns ratio, mutual "
                 "inductances and the leakage inductance against the classical window formula."),
    units="millimeters",
    params=(
        Param("core_type", "choice", "-", "shell", "'shell' (centre-leg windings, two windows) or 'core' (windings on "
                                                   "the left leg, one window)", "geometry", choices=("shell", "core")),
        _len("leg_w", 20.0, "width of the wound leg (shell: centre leg; core: both legs)", "geometry"),
        _len("outer_w", 10.0, "outer leg width (shell type only)", "geometry"),
        _len("window_w", 15.0, "window width", "geometry"),
        _len("window_h", 40.0, "window height", "geometry"),
        _len("yoke", 10.0, "yoke thickness (top and bottom)", "geometry"),
        _len("depth", 40.0, "stack depth (out of plane)", "geometry"),
        _len("leg_clearance", 1.0, "clearance between the wound leg and the primary", "winding"),
        _len("primary_build", 4.0, "radial build (width) of the primary winding", "winding"),
        _len("duct", 2.0, "duct between primary and secondary", "winding"),
        _len("secondary_build", 4.0, "radial build (width) of the secondary winding", "winding"),
        _len("winding_h", 36.0, "height of both windings (centred in the window)", "winding"),
        Param("turns_primary", "int", "1", 100, "primary turns N1 (circuit 'primary')", "winding", min=1,
              max=MAX_TURNS),
        Param("turns_secondary", "int", "1", 50, "secondary turns N2 (circuit 'secondary')", "winding", min=1,
              max=MAX_TURNS),
        Param("current_primary", "float", "A", 0.2, "DC current of circuit 'primary' (0.2 A: about 1 T in the wound "
                                                    "leg of the default M-19 core, open circuit)", "excitation"),
        Param("current_secondary", "float", "A", 0.0, "DC current of circuit 'secondary' (0 = open circuit; "
                                                      "-(N1/N2) I1 = ampere-turn balance)", "excitation"),
        Param("core", "str", "-", "M-19 14 mil", f"core material: {_LIN_LIB}", "materials"),
        Param("abc_radius", "float", "mm", None, "radius of the mi_makeABC open boundary; null = 3 x the larger core "
                                                  "dimension", "domain", min=0.0, exclusive_min=True, nullable=True),
        _mesh("mesh_core", 2.0, "the core"), _mesh("mesh_coil", 1.0, "the windings"),
        _mesh("mesh_window", 1.0, "the window air"), PRECISION,
    ),
    builder=templates_devices.build_transformer, check=_check_transformer,
    returns=("metadata: groups {core 2, primary 3, secondary 4}, circuits ['primary', 'secondary'], "
             "short_circuit_secondary_current, estimate {turns_ratio, leakage_inductance_H, rogowski_factor, "
             "magnetising_inductance_H (linear core), tolerance, notes}")))

_register(Template(
    name="solenoid", family="actuator", title="Axisymmetric plunger solenoid with steel frame and stop",
    description=("Axisymmetric plunger solenoid: steel frame (shell, bottom plate with a hole, top plate with a stop), "
                 "coil, and a plunger through the bottom plate whose top is `gap` below the stop. Plunger = group 1, "
                 "moved along +y to close the gap (femm_experiment_force_vs_position); pull force against the "
                 "magnetic-circuit estimate."),
    units="millimeters",
    params=(
        _len("gap", 2.0, "working (stroke) gap between the plunger top and the stop face", "geometry"),
        _len("plunger_r", 6.0, "plunger and stop radius", "geometry"),
        _len("plunger_len", 40.0, "plunger length", "geometry"),
        _len("hole_r", 6.3, "radius of the hole in the bottom plate (radial sleeve gap = hole_r - plunger_r)",
             "geometry"),
        _len("stop_len", 8.0, "length of the stop below the top plate", "geometry"),
        _len("frame_or", 20.0, "frame outer radius", "geometry"),
        _len("frame_h", 40.0, "frame height (bottom of the bottom plate to top of the top plate)", "geometry"),
        _len("shell_t", 2.5, "thickness of the cylindrical shell", "geometry"),
        _len("plate_t", 4.0, "thickness of the top and bottom plates", "geometry"),
        _len("coil_ri", 7.5, "coil inner radius", "winding"),
        _len("coil_clearance", 0.5, "clearance between the coil and the shell / plates", "winding"),
        Param("turns", "int", "1", 400, "coil turns (circuit 'coil')", "winding", min=1, max=MAX_TURNS),
        Param("current", "float", "A", 1.0, "DC current of circuit 'coil'", "excitation"),
        Param("steel", "str", "-", "1010 Steel (hot rolled)", f"frame, stop and plunger material: {_LIN_LIB}",
              "materials"),
        Param("abc_radius", "float", "mm", None, "radius of the mi_makeABC open boundary; null = 3 x the model size",
              "domain", min=0.0, exclusive_min=True, nullable=True),
        _mesh("mesh_gap", 0.2, "along the plunger, stop and hole faces (segment size)"),
        _mesh("mesh_iron", 1.5, "frame and plunger"), _mesh("mesh_coil", 1.5, "the coil"), PRECISION,
    ),
    builder=templates_devices.build_solenoid, check=_check_solenoid,
    returns=("metadata: groups {plunger 1, frame 2, coil 3}, circuits ['coil'], motion (groups [1], +y closes the "
             "gap), z_mm (plunger, stop), probe_gap_point, J_A_per_mm2, estimate {gap_B_T, flux_Wb, force_N, "
             "tolerance, notes}")))


# ----------------------------------------------------------------------------- public API

def _get(name: Any) -> Template:
    if not isinstance(name, str) or name not in TEMPLATES:
        near = difflib.get_close_matches(str(name), list(TEMPLATES), n=1)
        raise TemplateInputError(f"unknown template {name!r}",
                                 (f"Did you mean {near[0]!r}? " if near else "")
                                 + f"Use one of {sorted(TEMPLATES)} (femm_template_list).")
    return TEMPLATES[name]


def list_templates() -> list[dict[str, str]]:
    """Name, family, title and a one-line summary of every registered template."""
    return [{"name": t.name, "family": t.family, "title": t.title, "summary": t.summary} for t in TEMPLATES.values()]


def describe(name: str) -> dict[str, Any]:
    """JSON-serialisable schema of one template: name, family, title, description, units, parameters
    (in display order), parameter groups in use, aliases and what the builder returns."""
    t = _get(name)
    groups = []
    for q in t.params:
        if q.group not in groups:
            groups.append(q.group)
    return {"name": t.name, "family": t.family, "title": t.title, "description": t.description, "units": t.units,
            "parameters": [q.schema() for q in t.params], "groups": groups,
            "aliases": {a: target for a, (target, _) in t.aliases.items()}, "returns": t.returns}


MAX_NAME_LEN = 100
_NAME_FORBIDDEN = "\"'\\"


def _checked_name(t: Template, q: Param, v: str) -> str:
    """Allow-list for string parameters (material names, 'linear:<mu_r>'): printable characters only,
    no quotes or backslashes, at most MAX_NAME_LEN characters. Every FEMM 5 library name passes (none
    contains a quote, a backslash or a control character); anything else is refused here, before FEMM."""
    hint = (f"{q.name}: a FEMM 5 library name (femm_material_search) or 'linear:<mu_r>'; printable characters "
            f"only, no quotes or backslashes, at most {MAX_NAME_LEN} characters; default {q.default!r}.")
    if len(v) > MAX_NAME_LEN:
        raise TemplateInputError(f"{t.name}.{q.name} is longer than {MAX_NAME_LEN} characters", hint)
    bad = sorted({ch for ch in v if ch in _NAME_FORBIDDEN or not ch.isprintable()})
    if bad:
        raise TemplateInputError(f"{t.name}.{q.name} contains characters a name cannot have: "
                                 f"{', '.join(repr(c) for c in bad)}", hint)
    return v


def _coerce(t: Template, q: Param, v: Any) -> Any:
    def bad(expect: str) -> TemplateInputError:
        return TemplateInputError(f"{t.name}.{q.name} must be {expect}, got {v!r}",
                                  f"{q.name}: {q.description} ({q.unit}); default {q.default!r}.")
    if v is None:
        if q.nullable:
            return None
        raise bad(f"a {q.type} (not null)")
    if q.type == "bool":
        if isinstance(v, bool):
            return v
        raise bad("true or false")
    if q.type in ("float", "int"):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise bad(f"a finite number ({q.type})")
        if q.type == "int":
            if float(v) != int(v):
                raise bad("a whole number")
            v = int(v)
        else:
            v = float(v)
        if q.min is not None and (v <= q.min if q.exclusive_min else v < q.min):
            raise TemplateInputError(f"{t.name}.{q.name} = {v} is out of range: must be "
                                     f"{'>' if q.exclusive_min else '>='} {q.min:g} {q.unit}",
                                     f"{q.name}: {q.description}; default {q.default!r}.")
        if q.max is not None and v > q.max:
            raise TemplateInputError(f"{t.name}.{q.name} = {v} is out of range: must be <= {q.max:g} {q.unit}",
                                     f"{q.name}: {q.description}; default {q.default!r}.")
        return v
    if q.type == "str":
        if not isinstance(v, str):
            raise bad("a string")
        return _checked_name(t, q, v)
    if q.type == "choice":
        if v not in q.choices:
            raise TemplateInputError(f"{t.name}.{q.name} = {v!r} is not one of {list(q.choices)}",
                                     f"Use one of {list(q.choices)}" + (" or null" if q.nullable else "") + ".")
        return v
    raise AssertionError(q.type)


def validate(name: str, params: dict | None = None) -> dict[str, Any]:
    """Full, normalised parameter dict for template ``name`` (defaults filled in, aliases resolved,
    ints and floats coerced), or :class:`TemplateInputError` for an unknown key, a wrong type, a value
    out of range or geometry the template cannot draw (all problems in one message)."""
    t = _get(name)
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise TemplateInputError(f"params must be an object of parameter values, got {type(params).__name__}",
                                 f"Pass params as {{name: value}}; femm_template_describe('{t.name}') lists them.")
    params = dict(params)
    for alias, (target, conv) in t.aliases.items():
        if alias in params:
            if target in params:
                raise TemplateInputError(f"both {target} and {alias} given: give exactly one",
                                         estimate.POLES_HINT if target == "poles" else f"Drop {alias}.")
            try:
                params[target] = conv(params.pop(alias))
            except ValueError as e:
                raise TemplateInputError(str(e), getattr(e, "hint", None)) from None
    known = {q.name: q for q in t.params}
    unknown = [k for k in params if k not in known]
    if unknown:
        tips = []
        for k in unknown:
            near = difflib.get_close_matches(str(k), list(known), n=1)
            if near:
                tips.append(f"{k!r} -> {near[0]!r}?")
        raise TemplateInputError(f"unknown parameter(s) for template {t.name!r}: {unknown}",
                                 (" ".join(tips) + " " if tips else "")
                                 + f"Valid parameters: {list(known)} (femm_template_describe('{t.name}')).")
    out = {q.name: _coerce(t, q, params[q.name]) if q.name in params else q.default for q in t.params}
    if "poles" in out and out["poles"] is not None:
        try:
            estimate.resolve_pole_pairs(out["poles"], None, f"{t.name}.poles")
        except estimate.EstimateInputError as e:
            raise TemplateInputError(str(e), e.hint) from None
    if t.check:
        probs = t.check(out)
        if probs:
            raise TemplateInputError(f"template {t.name!r}: " + "; ".join(m for m, _ in probs),
                                     next((h for _, h in probs if h), None))
    return out


def mesh_check(name: str, params: dict | None = None) -> dict[str, Any]:
    """Pre-solve mesh size check (no FEMM): ``mesh_estimate.estimate`` plus ``warning`` (a sentence,
    or None) when the estimated element count is above ``mesh_estimate.LARGE_MESH``. Validates
    ``params`` first (TemplateInputError as in :func:`validate`). Never refuses a valid model."""
    from . import mesh_estimate

    est = mesh_estimate.estimate(name, params)
    est["warning"] = None
    if est["large"]:
        top = est["regions"][0] if est["regions"] else None
        where = ""
        if top:
            where = f"; most of them in the {top['material']} region at ({top['x']:.4g}, {top['y']:.4g})"
            if top.get("narrowest") is not None:
                where += f", which narrows to {top['narrowest']:.3g} against a mesh size of {top['mesh_size']:.3g}"
        est["warning"] = (f"about {est['elements']:,} mesh elements estimated (warning above "
                          f"{mesh_estimate.LARGE_MESH:,}{where}). Measured on FEMM 5: a magnetostatic solve takes "
                          "about 5 s at 150k elements and 25-40 s at 0.8-1.2M, a time-harmonic one about 2 min at "
                          "100k, and a sweep repeats it per step. A thin air gap, a small mesh size or a large or "
                          "many-pole machine does this; check the parameters if it is not intended. The estimate "
                          f"is within about a factor {mesh_estimate.SPREAD:g} of FEMM's count.")
    return est


def build(link, name: str, path: str, **params: Any) -> dict[str, Any]:
    """Validate ``params`` for template ``name``, build the model through ``link`` (a FemmLink),
    save it to ``path`` and return the builder metadata plus ``template``, ``parameters`` and
    ``mesh_estimate`` (:func:`mesh_check`: estimated elements, threshold, warning; a ``warnings``
    list carries the warning when there is one)."""
    t = _get(name)
    full = validate(name, params)
    meta = t.builder(link, path, **full)
    meta["template"] = t.name
    meta["family"] = t.family
    meta["parameters"] = full
    try:
        chk = mesh_check(name, full)
    except Exception as e:            # the estimate must never stop a build
        meta["mesh_estimate"] = {"elements": None, "warning": None, "error": f"{type(e).__name__}: {e}"}
    else:
        meta["mesh_estimate"] = {k: chk[k] for k in ("elements", "threshold", "large", "warning", "regions")}
        if chk["warning"]:
            meta.setdefault("warnings", []).append(chk["warning"])
    return meta
