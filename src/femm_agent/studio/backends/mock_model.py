"""SYNTHETIC machine for the mock backend: geometry, a real triangle mesh and an analytic field.

Nothing here is a solution of Maxwell's equations. The machine is a slotted surface-PM cross-section
(rotor iron, one magnet per pole, air gap, open slots, stator yoke) meshed by a structured polar grid
whose rings and spokes follow every region boundary. The field is the closed-form potential

    A(r, theta) = -A0 * f(r) * cos(p * theta),   f(r) = sin(pi * (r - r_in) / (r_out - r_in))

(Wb/m, r in metres, p pole pairs), zero on the inner and outer circles, with A0 chosen so that the
largest |grad A| over the annulus is ``B_peak``. Element B is the curl of the linear interpolant of
the nodal A (Bx = dA/dy, By = -dA/dx), exactly what a first-order FE code reports, so tests can compare
it with the analytic B = curl A and with a bound on the interpolation error.

Pure: numpy only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

PARAMETERS: list[dict[str, Any]] = [
    {"name": "slots", "type": "int", "unit": "1", "default": 24, "min": 6, "max": 96, "group": "stator",
     "description": "number of stator slots Q (a multiple of 3)"},
    {"name": "poles", "type": "int", "unit": "1", "default": 4, "min": 2, "max": 32, "group": "rotor",
     "description": "number of magnet poles 2p (even)"},
    {"name": "shaft_r", "type": "float", "unit": "mm", "default": 20.0, "min": 1.0, "max": 500.0, "group": "rotor",
     "description": "shaft radius (inner edge of the rotor iron)"},
    {"name": "rotor_r", "type": "float", "unit": "mm", "default": 40.0, "min": 2.0, "max": 1000.0, "group": "rotor",
     "description": "rotor iron radius under the magnets"},
    {"name": "magnet_t", "type": "float", "unit": "mm", "default": 4.0, "min": 0.5, "max": 50.0, "group": "magnets",
     "description": "magnet thickness"},
    {"name": "gap", "type": "float", "unit": "mm", "default": 1.0, "min": 0.2, "max": 20.0, "group": "geometry",
     "description": "mechanical air gap"},
    {"name": "slot_depth", "type": "float", "unit": "mm", "default": 15.0, "min": 1.0, "max": 200.0, "group": "stator",
     "description": "slot depth (open slots)"},
    {"name": "stator_or", "type": "float", "unit": "mm", "default": 75.0, "min": 5.0, "max": 2000.0, "group": "stator",
     "description": "stator outer radius"},
    {"name": "slot_fraction", "type": "float", "unit": "1", "default": 0.5, "min": 0.2, "max": 0.8, "group": "stator",
     "description": "fraction of the slot pitch taken by the slot (the rest is tooth)"},
    {"name": "turns_per_slot", "type": "int", "unit": "1", "default": 20, "min": 1, "max": 10000, "group": "winding",
     "description": "conductors per slot"},
    {"name": "current", "type": "float", "unit": "A", "default": 10.0, "min": 0.0, "max": 10000.0, "group": "excitation",
     "description": "phase current amplitude used by the synthetic torque calculation"},
    {"name": "depth", "type": "float", "unit": "mm", "default": 50.0, "min": 1.0, "max": 5000.0, "group": "geometry",
     "description": "stack length"},
    {"name": "B_peak", "type": "float", "unit": "T", "default": 1.6, "min": 0.1, "max": 3.0, "group": "excitation",
     "description": "largest |B| of the synthetic analytic field"},
    {"name": "mesh_elements", "type": "int", "unit": "1", "default": 20000, "min": 500, "max": 2000000, "group": "mesh",
     "description": "target number of triangles (the structured mesh lands near it)"},
    {"name": "fail_at", "type": "choice", "unit": "", "default": "never",
     "choices": ["never", "build", "solve", "health", "field", "calculation"], "group": "solver",
     "description": "SYNTHETIC failure, for testing the page: the mock raises an error at this stage (build, solve, "
                    "health: the job fails; field, calculation: the job ends with that error). never = run normally"},
]
FAIL_STAGES = ("build", "solve", "health", "field", "calculation")

STEEL, MAGNET, AIR, COPPER, NOMESH = "steel", "magnet", "air", "copper", "nomesh"
PHASE_BELTS = (("A", 1), ("C", -1), ("B", 1), ("A", -1), ("C", 1), ("B", -1))   # 60 deg electrical each
MATERIALS = {"Synthetic steel": STEEL, "Synthetic NdFeB": MAGNET, "Air": AIR, "Synthetic copper": COPPER,
             "<No Mesh>": NOMESH}
MATERIAL_PROPERTIES = {     # made-up values for display; nothing is computed from them
    "Synthetic steel": [("mu_r", "relative permeability (synthetic)", 2000.0, "")],
    "Synthetic NdFeB": [("Br", "remanence (synthetic)", 1.2, "T"), ("mu_r", "relative permeability (synthetic)", 1.05, "")],
    "Air": [("mu_r", "relative permeability", 1.0, "")],
    "Synthetic copper": [("sigma", "conductivity (synthetic)", 58.0, "MS/m")],
}


@dataclass(frozen=True)
class Machine:
    slots: int
    poles: int
    shaft_r: float
    rotor_r: float
    magnet_t: float
    gap: float
    slot_depth: float
    stator_or: float
    slot_fraction: float
    turns_per_slot: int
    current: float
    depth: float
    B_peak: float
    mesh_elements: int
    fail_at: str = "never"

    @property
    def r_magnet(self) -> float:
        return self.rotor_r + self.magnet_t

    @property
    def r_bore(self) -> float:
        return self.r_magnet + self.gap

    @property
    def r_slot_bottom(self) -> float:
        return self.r_bore + self.slot_depth

    @property
    def pole_pairs(self) -> int:
        return self.poles // 2

    def regions(self) -> list[tuple[str, float, float]]:
        return [("rotor", self.shaft_r, self.rotor_r), ("magnet", self.rotor_r, self.r_magnet),
                ("gap", self.r_magnet, self.r_bore), ("slots", self.r_bore, self.r_slot_bottom),
                ("yoke", self.r_slot_bottom, self.stator_or)]


class MachineError(ValueError):
    """Mock backend parameters that cannot make a machine (the synthetic model of `--backend mock`)."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None, field: str | None = None):
        super().__init__(message)
        self.hint = hint
        self.field = field


def validate(params: dict[str, Any] | None) -> dict[str, Any]:
    """Full parameter set with defaults; MachineError(field=...) for the first bad value."""
    params = dict(params or {})
    spec = {p["name"]: p for p in PARAMETERS}
    unknown = [k for k in params if k not in spec]
    if unknown:
        raise MachineError(f"unknown parameter {unknown[0]!r}", f"Parameters: {list(spec)}.", unknown[0])
    out = {}
    for name, p in spec.items():
        v = params.get(name, p["default"])
        if p["type"] == "choice":
            if v not in p["choices"]:
                raise MachineError(f"{name} = {v!r} is not one of {p['choices']}", f"{p['description']}.", name)
            out[name] = v
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise MachineError(f"{name} must be a number", f"{p['description']} in {p['unit']}.", name)
        if p["type"] == "int":
            if float(v) != int(v):
                raise MachineError(f"{name} must be a whole number", None, name)
            v = int(v)
        else:
            v = float(v)
        if v < p["min"] or v > p["max"]:
            raise MachineError(f"{name} = {v} is out of range {p['min']} .. {p['max']} {p['unit']}",
                               f"{p['description']}: {p['min']} to {p['max']} {p['unit']}.", name)
        out[name] = v
    if out["poles"] % 2:
        raise MachineError(f"poles = {out['poles']} must be even", "Use an even number of poles.", "poles")
    if out["slots"] % 3:
        raise MachineError(f"slots = {out['slots']} must be a multiple of 3", "Three phases: use 3 x n slots.", "slots")
    if out["rotor_r"] <= out["shaft_r"]:
        raise MachineError("rotor_r must be larger than shaft_r", "Increase rotor_r.", "rotor_r")
    m = Machine(**out)
    if m.r_slot_bottom + 1.0 > m.stator_or:
        raise MachineError(f"stator_or = {m.stator_or} leaves no yoke (slot bottom at {m.r_slot_bottom:g} mm)",
                           f"Use stator_or >= {m.r_slot_bottom + 1:g} mm or a shallower slot.", "stator_or")
    return out


def machine(params: dict[str, Any]) -> Machine:
    return Machine(**validate(params))


def slot_phase(m: Machine, s: int) -> tuple[str, int]:
    """Phase and sign of slot ``s`` (single layer, 60 deg electrical phase belts)."""
    elec = (s + 0.5) * 360.0 / m.slots * m.pole_pairs
    return PHASE_BELTS[int((elec % 360.0) // 60.0)]


# ============================================================================= mesh

@dataclass(frozen=True)
class Mesh:
    nodes: np.ndarray          # (n, 2) float64, mm
    triangles: np.ndarray      # (m, 3) int64, counter-clockwise
    block: np.ndarray          # (m,) int64 index into blocks
    blocks: list[dict[str, Any]]
    n_theta: int
    radii: np.ndarray


def _blocks(m: Machine) -> list[dict[str, Any]]:
    out = [{"index": 0, "material": "Synthetic steel", "class": STEEL, "circuit": None, "group": 1, "turns": None,
            "name": "rotor iron"}]
    for k in range(m.poles):
        out.append({"index": len(out), "material": "Synthetic NdFeB", "class": MAGNET, "circuit": None, "group": 1,
                    "turns": None, "name": f"magnet {k + 1}", "pole": k})
    out.append({"index": len(out), "material": "Air", "class": AIR, "circuit": None, "group": 0, "turns": None,
                "name": "air gap"})
    out.append({"index": len(out), "material": "Synthetic steel", "class": STEEL, "circuit": None, "group": 2,
                "turns": None, "name": "stator iron"})
    for s in range(m.slots):
        ph, sign = slot_phase(m, s)
        out.append({"index": len(out), "material": "Synthetic copper", "class": COPPER, "circuit": ph, "group": 3,
                    "turns": float(sign * m.turns_per_slot), "name": f"slot {s + 1}", "slot": s})
    return out


def _cells_per_slot(m: Machine) -> int:
    r_mid = 0.5 * (m.shaft_r + m.stator_or)
    span = m.stator_or - m.shaft_r
    n_theta = math.sqrt(m.mesh_elements * math.pi * r_mid / span)          # square cells at mid radius
    step = m.poles // math.gcd(m.slots, m.poles)                            # pole edges fall on spokes
    k = max(2, round(n_theta / m.slots))
    return max(step, int(math.ceil(k / step)) * step)


def build_mesh(m: Machine) -> Mesh:
    """Structured polar mesh: rings at every region boundary, spokes at every slot and pole edge."""
    k = _cells_per_slot(m)
    n_theta = k * m.slots
    regions = m.regions()
    span = m.stator_or - m.shaft_r
    n_r_total = max(len(regions) + 1, round(m.mesh_elements / (2 * n_theta)))
    radii = [regions[0][1]]
    for name, r0, r1 in regions:
        n = max(2 if name == "gap" else 1, round(n_r_total * (r1 - r0) / span))
        radii.extend(np.linspace(r0, r1, n + 1)[1:].tolist())
    radii = np.asarray(radii, dtype=np.float64)
    theta = np.arange(n_theta) * (2.0 * math.pi / n_theta)
    rr, tt = np.meshgrid(radii, theta, indexing="ij")
    nodes = np.column_stack([(rr * np.cos(tt)).ravel(), (rr * np.sin(tt)).ravel()])
    J = len(radii)
    j, i = np.meshgrid(np.arange(J - 1), np.arange(n_theta), indexing="ij")
    a = j * n_theta + i
    b = j * n_theta + (i + 1) % n_theta
    c = (j + 1) * n_theta + (i + 1) % n_theta
    d = (j + 1) * n_theta + i
    tri = np.concatenate([np.stack([a, c, b], -1).reshape(-1, 3), np.stack([a, d, c], -1).reshape(-1, 3)])
    # block of each cell from its ring (region) and angular position
    blocks = _blocks(m)
    r_c = 0.5 * (radii[:-1] + radii[1:])
    region_of_ring = np.searchsorted([r1 for _, _, r1 in regions], r_c, side="left")
    th_c = (np.arange(n_theta) + 0.5) * (2.0 * math.pi / n_theta)
    pole = np.floor(th_c / (2.0 * math.pi / m.poles)).astype(np.int64)
    slot = np.arange(n_theta) // k
    ns = max(1, min(k - 1, round(k * m.slot_fraction)))
    start = (k - ns) // 2
    in_slot = ((np.arange(n_theta) % k) >= start) & ((np.arange(n_theta) % k) < start + ns)
    i_gap = 1 + m.poles
    i_stator = i_gap + 1
    cell = np.empty((J - 1, n_theta), dtype=np.int64)
    for ring, reg in enumerate(region_of_ring):
        name = regions[min(reg, len(regions) - 1)][0]
        if name == "rotor":
            cell[ring] = 0
        elif name == "magnet":
            cell[ring] = 1 + pole
        elif name == "gap":
            cell[ring] = i_gap
        elif name == "slots":
            cell[ring] = np.where(in_slot, i_stator + 1 + slot, i_stator)
        else:
            cell[ring] = i_stator
    block = np.concatenate([cell.ravel(), cell.ravel()])
    return Mesh(nodes, tri.astype(np.int64), block, blocks, n_theta, radii)


# ============================================================================= analytic field

def _f(m: Machine, r_m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """f, f', f'' of the radial profile, r in metres."""
    r0, R = m.shaft_r * 1e-3, (m.stator_or - m.shaft_r) * 1e-3
    s = math.pi * (r_m - r0) / R
    k = math.pi / R
    return np.sin(s), k * np.cos(s), -k * k * np.sin(s)


def amplitude(m: Machine) -> float:
    """A0 (Wb/m) so that max |grad A| over the annulus is B_peak (dense radial sampling)."""
    r = np.linspace(m.shaft_r, m.stator_or, 20001) * 1e-3
    f, fp, _ = _f(m, r)
    p = m.pole_pairs
    # |grad A|^2 = A0^2 (f'^2 cos^2 + (p f / r)^2 sin^2); its max over theta is A0^2 max(f'^2, (p f / r)^2)
    g = np.maximum(np.abs(fp), np.abs(p * f / r)).max()
    return m.B_peak / float(g)


def potential(m: Machine, xy_mm: np.ndarray, rotor_deg: float = 0.0) -> np.ndarray:
    """A (Wb/m) at points (k, 2) in mm."""
    x, y = xy_mm[:, 0] * 1e-3, xy_mm[:, 1] * 1e-3
    r = np.hypot(x, y)
    th = np.arctan2(y, x) - math.radians(rotor_deg)
    f, _, _ = _f(m, r)
    return -amplitude(m) * f * np.cos(m.pole_pairs * th)


def flux_density(m: Machine, xy_mm: np.ndarray, rotor_deg: float = 0.0) -> np.ndarray:
    """Analytic B = curl A (T) at points (k, 2) in mm: Bx = dA/dy, By = -dA/dx."""
    x, y = xy_mm[:, 0] * 1e-3, xy_mm[:, 1] * 1e-3
    r = np.hypot(x, y)
    phi = np.arctan2(y, x)
    th = phi - math.radians(rotor_deg)
    f, fp, _ = _f(m, r)
    p, a0 = m.pole_pairs, amplitude(m)
    b_r = a0 * f * p * np.sin(p * th) / r             # (1/r) dA/dtheta (the minus sign of A puts the
    b_t = a0 * fp * np.cos(p * th)                     # -dA/dr   first magnet's radial B outward)
    return np.column_stack([b_r * np.cos(phi) - b_t * np.sin(phi), b_r * np.sin(phi) + b_t * np.cos(phi)])


def hessian_bound(m: Machine) -> float:
    """Upper bound (T/m) of the Frobenius norm of the Hessian of A over the annulus, from the polar
    components H_rr = A0 f'' cos, H_rt = A0 p (f'/r - f/r^2) sin, H_tt = A0 (f'/r - p^2 f / r^2) cos, each
    bounded by its absolute value with |sin|, |cos| <= 1 (dense radial sampling)."""
    r = np.linspace(m.shaft_r, m.stator_or, 20001) * 1e-3
    f, fp, fpp = _f(m, r)
    p, a0 = m.pole_pairs, amplitude(m)
    h_rr = np.abs(fpp)
    h_rt = p * (np.abs(fp) / r + np.abs(f) / r ** 2)
    h_tt = np.abs(fp) / r + p * p * np.abs(f) / r ** 2
    return float(a0 * np.sqrt(h_rr ** 2 + 2 * h_rt ** 2 + h_tt ** 2).max())


def element_b(nodes_mm: np.ndarray, tri: np.ndarray, a: np.ndarray) -> np.ndarray:
    """Curl of the linear interpolant of nodal A per triangle (T): coordinates converted to metres."""
    p = nodes_mm * 1e-3
    x0, y0 = p[tri[:, 0], 0], p[tri[:, 0], 1]
    x1, y1 = p[tri[:, 1], 0], p[tri[:, 1], 1]
    x2, y2 = p[tri[:, 2], 0], p[tri[:, 2], 1]
    a0, a1, a2 = a[tri[:, 0]], a[tri[:, 1]], a[tri[:, 2]]
    det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    dadx = ((a1 - a0) * (y2 - y0) - (a2 - a0) * (y1 - y0)) / det
    dady = ((a2 - a0) * (x1 - x0) - (a1 - a0) * (x2 - x0)) / det
    return np.column_stack([dady, -dadx])


def phase_flux_linkage(m: Machine) -> float:
    """Synthetic peak phase flux linkage (Wb): turns in series per phase x flux per pole x 0.95 (an
    assumed winding factor). Flux per pole = 2 A0 x depth (the A difference between pole centres)."""
    turns_phase = m.slots * m.turns_per_slot / 3 / 2
    return 0.95 * turns_phase * 2.0 * amplitude(m) * m.depth * 1e-3


LD_H, LQ_H = 1.0e-3, 1.6e-3        # synthetic d / q inductances of the mock machine


# ============================================================================= page geometry

def _circle(r: float, n: int = 120) -> list[list[float]]:
    return [[round(r * math.cos(2 * math.pi * i / n), 5), round(r * math.sin(2 * math.pi * i / n), 5)] for i in range(n)]


def _sector(r0: float, r1: float, t0: float, t1: float, n: int = 12) -> list[list[float]]:
    ts = np.linspace(t0, t1, n + 1)
    outer = [[round(r1 * math.cos(t), 5), round(r1 * math.sin(t), 5)] for t in ts]
    inner = [[round(r0 * math.cos(t), 5), round(r0 * math.sin(t), 5)] for t in ts[::-1]]
    return outer + inner


def page_geometry(m: Machine) -> dict[str, Any]:
    """Faces (largest first; each smaller face is drawn over the larger ones), labels and the outer
    boundary, in the page's geometry format."""
    mesh_k = _cells_per_slot(m)
    labels, faces = [], []

    def label(material: str, cls: str, x: float, y: float, circuit=None, turns=None, group=0, direction=None,
              polarity=None) -> int:
        labels.append({"index": len(labels), "x": round(x, 5), "y": round(y, 5), "material": material, "class": cls,
                       "group": group, "circuit": circuit, "turns": turns, "direction": direction,
                       "polarity": polarity})
        return len(labels) - 1

    def face(pts, li: int) -> None:
        lab = labels[li]
        area = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
            area += x0 * y1 - x1 * y0
        faces.append({"pts": pts, "area": round(0.5 * area, 6), "label": li, "class": lab["class"],
                      "material": lab["material"], "circuit": lab["circuit"], "turns": lab["turns"],
                      "group": lab["group"], "polarity": lab["polarity"]})

    rm = 0.5 * (m.r_slot_bottom + m.stator_or)
    face(_circle(m.stator_or), label("Synthetic steel", STEEL, rm, 0.0, group=2))
    face(_circle(m.r_bore), label("Air", AIR, 0.5 * (m.r_magnet + m.r_bore), 0.0))
    face(_circle(m.rotor_r), label("Synthetic steel", STEEL, 0.5 * (m.shaft_r + m.rotor_r), 0.0, group=1))
    face(_circle(m.shaft_r), label("<No Mesh>", NOMESH, 0.0, 0.0))
    pitch = 2 * math.pi / m.poles
    for k in range(m.poles):
        tc = (k + 0.5) * pitch
        rc = 0.5 * (m.rotor_r + m.r_magnet)
        out = k % 2 == 0
        li = label("Synthetic NdFeB", MAGNET, rc * math.cos(tc), rc * math.sin(tc), group=1,
                   direction=round(math.degrees(tc) + (0.0 if out else 180.0), 5) % 360.0, polarity="out" if out else "in")
        face(_sector(m.rotor_r, m.r_magnet, k * pitch, (k + 1) * pitch), li)
    sp = 2 * math.pi / m.slots
    ns = max(1, min(mesh_k - 1, round(mesh_k * m.slot_fraction)))
    start = (mesh_k - ns) // 2
    for s in range(m.slots):
        t0 = s * sp + start * sp / mesh_k
        t1 = t0 + ns * sp / mesh_k
        tc = 0.5 * (t0 + t1)
        rc = 0.5 * (m.r_bore + m.r_slot_bottom)
        ph, sign = slot_phase(m, s)
        li = label("Synthetic copper", COPPER, rc * math.cos(tc), rc * math.sin(tc), circuit=ph,
                   turns=float(sign * m.turns_per_slot), group=3)
        face(_sector(m.r_bore, m.r_slot_bottom, t0, t1, 4), li)
    faces.sort(key=lambda f: -f["area"])
    outer = _circle(m.stator_or)
    return {"units": "millimeters", "problem_type": "planar",
            "bbox": {"xmin": -m.stator_or, "xmax": m.stator_or, "ymin": -m.stator_or, "ymax": m.stator_or},
            "faces": faces, "labels": labels, "boundaries": [{"pts": outer + outer[:1], "boundary": "A=0"}],
            "materials": {name: cls for name, cls in MATERIALS.items() if any(lab["material"] == name for lab in labels)},
            "closed_outlines": len(faces),
            "counts": {"labels": len(labels), "faces": len(faces), "unlabelled_faces": 0},
            "circuits": ["A", "B", "C"]}
