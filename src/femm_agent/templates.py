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
is in the description); ``unit`` is ``mm``, ``in``, ``deg``, ``A``, ``Hz``, ``1`` (dimensionless
numbers and counts) or ``-`` (names, choices and flags). Lengths are in the template's problem
``units``.
"""
from __future__ import annotations

import difflib
import math
from dataclasses import dataclass, field
from typing import Any, Callable

from . import benchmarks, estimate, templates_pm, winding

TYPES = ("float", "int", "str", "choice", "bool")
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
                 "rotor", min=2)


def _slots(default: int) -> Param:
    return Param("slots", "int", "1", default, "number of stator slots Q", "stator", min=3)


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
    out += _spm_balance(p["slots"], pp)
    Rs = p["rotor_r"] + p["magnet_t"] + p["gap"]
    out += templates_pm.stator_checks(p["slots"], Rs, p["slot_open"], p["tip_h"], p["slot_w"], p["slot_depth"],
                                      p["stator_or"], False)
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
    out = _material_ok(p["steel"], "steel") + _material_ok(p["magnet"], "magnet") + _winding_checks(p)
    geo = templates_pm.ipm_pole_geometry(layout=p["layout"], rotor_or=p["rotor_or"], bridge=p["bridge"],
                                         magnet_w=p["magnet_w"], magnet_t=p["magnet_t"], pocket_len=p["pocket_len"],
                                         rib=p["rib"], v_angle=p["v_angle"], poles=p["poles"])
    out += geo["problems"]
    out += templates_pm.stator_checks(p["slots"], p["rotor_or"] + p["gap"], p["slot_open"], p["tip_h"], p["slot_w"],
                                      p["slot_depth"], p["stator_or"], False)
    return out


def _check_spm_outer(p: dict) -> list[tuple[str, str]]:
    out = _material_ok(p["steel"], "steel") + _material_ok(p["magnet"], "magnet") + _winding_checks(p)
    out += templates_pm.spm_outer_checks(stator_ir=p["stator_ir"], stator_or=p["stator_or"], gap=p["gap"],
                                         magnet_t=p["magnet_t"], rotor_or=p["rotor_or"], magnet_arc=p["magnet_arc"])
    out += templates_pm.stator_checks(p["slots"], p["stator_or"], p["slot_open"], p["tip_h"], p["slot_w"],
                                      p["slot_depth"], p["stator_ir"], True)
    return out


# ----------------------------------------------------------------------------- registry

_WINDING = (
    Param("layers", "int", "1", 1, "winding layers: 1 (single) or 2 (double, coil sides side by side)", "winding",
          min=1, max=2),
    Param("coil_span", "int", "1", None, "coil span in slot pitches (double layer only); null = floor(Q / 2p), "
                                         "at least 1", "winding", min=1, nullable=True),
)

_MACHINE_RETURNS = ("metadata: groups (rotor 1, stator iron 2, coils 3), circuits A/B/C, rotate_groups, torque_groups, "
                    "air_gap_boundary, rotor_method, slot_phases (per slot, per layer [phase, sign]), winding "
                    "(q, t, kw1, kw), radii_mm, d_axis_angle_deg and theta0_deg (0: d-axis on phase A at rotor angle "
                    "0), drive (template for experiments' drive/dq dicts), estimate {gap_B_T, gap_B1_peak_T, "
                    "psi_pm_peak_Wb, cogging_period_deg, tolerance, notes}")

TEMPLATES: dict[str, Template] = {}


def _register(t: Template) -> None:
    names = [q.name for q in t.params]
    assert len(names) == len(set(names)), t.name
    for q in t.params:
        assert q.type in TYPES and q.group in GROUPS and q.unit and q.description, (t.name, q)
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
                                        "base, in series)", "winding", min=1),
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
        Param("turns", "int", "1", 1000, "coil turns (circuit 'coil')", "winding", min=1),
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
              "winding", min=1),
        STEEL, MAGNET,
        Param("rotor_method", "choice", "-", None, "rotor motion: 'rotate' (rotate groups [1, 10] and re-mesh) or "
                                                   "'age' (periodic air-gap element 'AGE'); null = 'rotate' for the "
                                                   "full machine, 'age' for a sector", "rotor",
              choices=("rotate", "age"), nullable=True),
        Param("sector", "int", "1", None, "draw 1/N of the machine with (anti)periodic cut lines (null or 1 = full "
                                          "machine; N must divide slots, poles and the winding)", "geometry", min=1,
              nullable=True),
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
              "winding", min=1),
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
                 "back-iron outside. The rotor moves by rotate-and-remesh (groups 1 and 10); full machine only "
                 "(no sector)."),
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
              "winding", min=1),
        STEEL, MAGNET,
        _mesh("mesh_gap", 0.35, "the air gap"), _mesh("mesh_magnet", 1.0, "the magnets"),
        _mesh("mesh_iron", 2.5, "rotor and stator iron"), _mesh("mesh_coil", 2.0, "the coils"),
        SMARTMESH, PRECISION,
    ),
    builder=templates_pm.build_spm_outer, check=_check_spm_outer, aliases=POLES_ALIAS,
    returns=_MACHINE_RETURNS + "; magnet_arc"))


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
        return v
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


def build(link, name: str, path: str, **params: Any) -> dict[str, Any]:
    """Validate ``params`` for template ``name``, build the model through ``link`` (a FemmLink),
    save it to ``path`` and return the builder metadata plus ``template`` and ``parameters``."""
    t = _get(name)
    full = validate(name, params)
    meta = t.builder(link, path, **full)
    meta["template"] = t.name
    meta["family"] = t.family
    meta["parameters"] = full
    return meta
