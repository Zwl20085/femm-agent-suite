"""Parametric permanent-magnet machine templates drawn from scratch over the FEMM command protocol
(same style as :mod:`femm_agent.benchmarks`; registered in :mod:`femm_agent.templates`).

* :func:`build_ipm`       inner-rotor interior-PM machine, ``layout='flat'`` (one bar per pole) or
                          ``'v'`` (two magnets per pole), periodic air-gap element ``AGE``
* :func:`build_spm_outer` outer-rotor surface-PM machine (stator inside, magnets on the inner
                          surface of the rotor back-iron), rotate-and-remesh rotor

Both draw the full machine (no symmetry sector in this version) in millimetres, use
:mod:`femm_agent.winding` for the phase layout, and put the axis of phase A and the d-axis of the
rotor (pole 0, magnetised radially outward) at 0 mechanical degrees, so ``theta0_deg = 0`` in
:func:`femm_agent.experiments.dq_currents` and ``experiments.inductance(dq=...)``.

Group numbers as in the SPM benchmark: rotor 1, stator iron 2, coils 3 (and rotor-side air 10 for the
rotate-and-remesh rotor). The geometry helpers (:func:`ipm_pole_geometry`, :func:`stator_checks`)
are pure so :func:`femm_agent.templates.validate` can refuse impossible geometry before FEMM runs.
"""
from __future__ import annotations

import math
from typing import Any

from . import estimate, winding
from .benchmarks import _circle, _draw_slotted_stator, _label, _rot, _save, _set_group_circle, _set_group_circle_ring
from .units import MU0

B_SAT_BRIDGE = 2.0      # T, assumed flux density of saturated bridges / ribs in the IPM estimate
MIN_FEATURE = 0.2       # mm, smallest tooth / yoke / web the validators accept
MIN_WEB = 0.05          # mm, thinnest iron left at a slot / bar corner (measured: a 0.05 mm rotor bridge meshes)
MIN_CORE = 1.0          # mm, magnets and pockets keep at least this distance from the rotor centre


class GeometryError(ValueError):
    """Parameters that cannot be drawn (overlaps, negative widths); reported as an input error."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ----------------------------------------------------------------------------- pure helpers

def _polar_deg(pt) -> float:
    return math.degrees(math.atan2(pt[1], pt[0]))


def _seg_dist(p, a, b) -> float:
    """Distance from point p to segment ab."""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(ax + t * dx - p[0], ay + t * dy - p[1])


def _centroid(pts) -> tuple[float, float]:
    """Area centroid of a simple polygon."""
    a = cx = cy = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        c = x1 * y2 - x2 * y1
        a += c
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    if abs(a) < 1e-12:
        return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)
    return (cx / (3 * a), cy / (3 * a))


def magnet_br(name: str) -> tuple[float, float, str]:
    """(Br in T, recoil mu_r, source) of a FEMM 5 library magnet from the shipped material data:
    linear magnets Br = mu0 mu_r H_c; B-H magnets B at H = H_c on the stored curve. Falls back to
    (1.2 T, 1.05) with the reason when the name is not a magnet in the data."""
    try:
        from . import materials
        m = materials.get(name)
    except Exception:
        m = None
    if not m or float(m.get("H_c") or 0) <= 0:
        return 1.2, 1.05, f"{name!r} is not a magnet in the material data: assumed Br 1.2 T, mu_r 1.05"
    hc = float(m["H_c"])
    mu = float(m.get("Mu_x") or 1.0)
    curve = m.get("BH_curve") or []
    if curve:
        pts = sorted((float(h), float(b)) for b, h in curve)
        for (h1, b1), (h2, b2) in zip(pts, pts[1:]):
            if h1 <= hc <= h2:
                br = b1 + (b2 - b1) * (hc - h1) / (h2 - h1) if h2 > h1 else b2
                return br, mu, f"library {name}: B at H = H_c on its B-H curve"
        return pts[-1][1], mu, f"library {name}: last point of its B-H curve"
    return MU0 * mu * hc, mu, f"library {name}: Br = mu0 mu_r H_c (linear magnet)"


def winding_for(slots: int, p: int, layers: int, coil_span: int | None) -> dict[str, Any]:
    """Feasible :func:`winding.design` result or GeometryError with the reason."""
    w = winding.design(slots, pole_pairs=p, layers=layers, coil_span=coil_span)
    if not w["feasible"]:
        raise GeometryError(f"no balanced 3-phase winding: {w['reason']}",
                            "Pick another slot / pole / layer combination (femm_estimate or winding.design lists "
                            "feasible ones: Q must be a multiple of 3 t with t = gcd(Q, p); single layer needs even Q).")
    return w


def stator_checks(slots: int, bore: float, slot_open: float, tip_h: float, slot_w: float, slot_depth: float,
                  yoke_edge: float, inward: bool) -> list[tuple[str, str]]:
    """Problems of a parallel-slot stator as (message, hint). ``yoke_edge`` is the stator outer
    radius (outer stator) or the yoke inner radius (inner stator of an outer-rotor machine)."""
    out = []
    pitch_bore = 2 * math.pi * bore / slots
    if slot_open > slot_w:
        out.append((f"slot_open {slot_open} mm is wider than the slot (slot_w {slot_w} mm)",
                    "Use slot_open <= slot_w."))
    if slot_open >= pitch_bore - MIN_FEATURE:
        out.append((f"slot_open {slot_open} mm leaves no tooth tip at the bore (slot pitch {pitch_bore:.3f} mm)",
                    "Reduce slot_open or the number of slots."))
    d = -1.0 if inward else 1.0
    r_tip = bore + d * tip_h
    r_bot = r_tip + d * slot_depth
    r_narrow = min(r_tip, r_bot)            # parallel slots: the tooth is narrowest at the smaller radius
    tooth = 2 * math.pi * r_narrow / slots - slot_w
    if tooth < MIN_FEATURE:
        out.append((f"teeth vanish: tooth width {tooth:.3f} mm at radius {r_narrow:.3f} mm "
                    f"({slots} parallel slots of {slot_w} mm)", "Reduce slot_w or slots, or move the slots to a "
                                                                 "larger radius."))
    if inward:
        # the flat slot top is a chord: its corners are farther out than its centre and must stay in the stator
        corner = math.hypot(r_tip, slot_w / 2)
        if r_tip > 0 and bore - corner < MIN_WEB:
            out.append((f"slot corners reach radius {corner:.3f} mm, out of the stator surface at {bore} mm (tip_h "
                        f"{tip_h} mm is too thin for slot_w {slot_w} mm)", "Increase tip_h or reduce slot_w."))
        if r_bot <= 0:
            out.append((f"slots reach the centre (slot bottom radius {r_bot:.3f} mm)", "Reduce slot_depth or tip_h."))
        elif r_bot - yoke_edge < MIN_FEATURE:
            out.append((f"no stator yoke: slot bottom radius {r_bot:.3f} mm vs stator_ir {yoke_edge} mm",
                        "Reduce slot_depth / tip_h or stator_ir."))
    else:
        corner = math.hypot(r_bot, slot_w / 2)
        if yoke_edge - corner < MIN_FEATURE:
            out.append((f"no stator yoke: slot corners reach radius {corner:.3f} mm vs stator_or {yoke_edge} mm",
                        "Increase stator_or or reduce slot_depth / tip_h."))
    return out


def ipm_pole_geometry(*, layout: str, rotor_or: float, bridge: float, magnet_w: float, magnet_t: float,
                      pocket_len: float, rib: float, v_angle: float, poles: int) -> dict[str, Any]:
    """Pole-local IPM geometry (pole axis along +x, mm): magnet and pocket polygons, magnetisation
    directions, the half pole arc at the bridge radius and the problems found (pure).

    The pocket beyond each magnet end runs along the magnet to the bridge circle R_b = rotor_or -
    bridge (a uniform bridge of thickness ``bridge`` under the rotor surface); the magnet sits so its
    pole-side outer corner is ``pocket_len`` from that circle along the magnet. ``'v'``: the inner
    ends of the two magnets leave a centre rib of width ``rib`` with a triangular pocket each;
    ``v_angle`` is the included angle between the magnets (180 would be flat)."""
    rb = rotor_or - bridge
    probs: list[tuple[str, str]] = []
    out: dict[str, Any] = {"bridge_radius": rb, "magnets": [], "pockets": [], "problems": probs}
    if rb <= 0:
        probs.append((f"bridge {bridge} mm >= rotor_or {rotor_or} mm", "Use bridge < rotor_or."))
        return out
    if layout == "flat":
        half = magnet_w / 2 + pocket_len
        if half >= rb:
            probs.append((f"magnet + pockets ({2 * half:.3f} mm wide) do not fit inside the bridge circle "
                          f"(radius {rb:.3f} mm)", "Reduce magnet_w or pocket_len, or increase rotor_or."))
            return out
        x_out = math.sqrt(rb * rb - half * half)
        x_in = x_out - magnet_t
        w2 = magnet_w / 2
        a1y = math.sqrt(rb * rb - x_in * x_in) if x_in > -rb else 0.0
        mag = [(x_in, -w2), (x_out, -w2), (x_out, w2), (x_in, w2)]
        out["magnets"].append({"pts": mag, "dir": 0.0})
        # pocket: C2 (pole-side corner) -> A2 on the bridge circle -> arc -> A1 -> C1 (back corner)
        for s in (1, -1):
            C2, A2, A1, C1 = (x_out, s * w2), (x_out, s * half), (x_in, s * a1y), (x_in, s * w2)
            out["pockets"].append({"pts": [C2, A2, A1, C1], "arc": (A2, A1) if s > 0 else (A1, A2),
                                   "shared": (C1, C2)})
        out["pole_half_arc_deg"] = _polar_deg((x_out, half))
        out["magnet_width_per_pole"] = magnet_w
        out["leakage_width"] = 2 * bridge
        core_pts = [(x_in, 0.0)]
        min_r = x_in
    elif layout == "v":
        a = math.radians(v_angle / 2)
        u = (math.cos(a), math.sin(a))
        n = (math.sin(a), -math.cos(a))
        reach = rib / 2 + (magnet_w + pocket_len) * u[1]
        if reach >= rb:
            probs.append((f"the V ({magnet_w} mm magnets at {v_angle} deg, rib {rib} mm, pocket_len {pocket_len} mm) "
                          f"is wider than the bridge circle (radius {rb:.3f} mm)",
                          "Reduce magnet_w, pocket_len or v_angle, or increase rotor_or."))
            return out
        x3 = math.sqrt(rb * rb - reach * reach) - (magnet_w + pocket_len) * u[0]
        C3 = (x3, rib / 2)
        C0 = (C3[0] - magnet_t * n[0], C3[1] - magnet_t * n[1])
        C2 = (C3[0] + magnet_w * u[0], C3[1] + magnet_w * u[1])
        C1 = (C0[0] + magnet_w * u[0], C0[1] + magnet_w * u[1])
        A2 = (C2[0] + pocket_len * u[0], C2[1] + pocket_len * u[1])
        cu = C1[0] * u[0] + C1[1] * u[1]
        disc = cu * cu - (C1[0] ** 2 + C1[1] ** 2) + rb * rb
        s1 = -cu + math.sqrt(disc) if disc > 0 else -1.0
        if s1 <= MIN_FEATURE:
            probs.append((f"the back corner of the magnet reaches the bridge circle (pocket length there {s1:.3f} mm)",
                          "Increase pocket_len or v_angle, or reduce magnet_t."))
            return out
        A1 = (C1[0] + s1 * u[0], C1[1] + s1 * u[1])
        D0 = (C0[0], rib / 2)

        def mir(p):
            return (p[0], -p[1])

        dir_deg = math.degrees(a) - 90.0
        out["magnets"].append({"pts": [C0, C1, C2, C3], "dir": dir_deg})
        out["magnets"].append({"pts": [mir(C0), mir(C1), mir(C2), mir(C3)], "dir": -dir_deg})
        out["pockets"].append({"pts": [C2, A2, A1, C1], "arc": (A2, A1), "shared": (C1, C2)})
        out["pockets"].append({"pts": [mir(C2), mir(A2), mir(A1), mir(C1)], "arc": (mir(A1), mir(A2)),
                               "shared": (mir(C1), mir(C2))})
        out["pockets"].append({"pts": [C3, C0, D0], "arc": None, "shared": (C3, C0)})
        out["pockets"].append({"pts": [mir(C3), mir(C0), mir(D0)], "arc": None, "shared": (mir(C3), mir(C0))})
        out["pole_half_arc_deg"] = _polar_deg(A2)
        out["magnet_width_per_pole"] = 2 * magnet_w
        out["leakage_width"] = 2 * bridge + rib
        core_pts = [C0, D0, C3]
        min_r = min(_seg_dist((0.0, 0.0), C0, D0), _seg_dist((0.0, 0.0), D0, C3), _seg_dist((0.0, 0.0), C3, C0))
    else:
        probs.append((f"layout must be 'flat' or 'v', got {layout!r}", "Use layout='flat' or layout='v'."))
        return out
    out["min_radius"] = min_r
    if min_r < MIN_CORE:
        probs.append((f"magnets/pockets come within {min_r:.3f} mm of the rotor centre ({core_pts})",
                      "Reduce magnet_t / magnet_w or pocket_len, or increase rotor_or."))
    pts = [p for g in out["magnets"] + out["pockets"] for p in g["pts"]]
    phi_max = max(_polar_deg(p) for p in pts)
    hp = 180.0 / poles
    out["max_angle_deg"] = phi_max
    web = 2 * rb * math.sin(math.radians(hp - phi_max)) if phi_max < hp else -1.0
    out["q_axis_web"] = web
    if web < bridge:
        probs.append((f"pockets of neighbouring poles leave {max(web, 0):.3f} mm of iron between them (needs >= "
                      f"bridge = {bridge} mm; pocket reaches {phi_max:.2f} deg, half pole pitch {hp:.2f} deg)",
                      "Reduce magnet_w, pocket_len or v_angle, or use fewer poles."))
    return out


# ----------------------------------------------------------------------------- common pieces

def _setup(link, depth, precision, smartmesh, steel, magnet):
    link.call("newdocument", 0)
    link.call("mi_probdef", 0, "millimeters", "planar", precision, depth, 30)
    link.call("mi_smartmesh", 1 if smartmesh else 0)
    for m in ("Air", "Copper", steel, magnet):
        link.call("mi_getmaterial", m)
    link.call("mi_addboundprop", "A=0", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    for ph in ("A", "B", "C"):
        link.call("mi_addcircprop", ph, 0, 1)


def _turns_per_layer(turns_per_slot: int, layers: int) -> int:
    if layers == 2:
        if int(turns_per_slot) % 2:
            raise GeometryError(f"turns_per_slot={turns_per_slot} must be even for a double-layer winding "
                                "(each layer gets half)", "Use an even turns_per_slot or layers=1.")
        return int(turns_per_slot) // 2
    return int(turns_per_slot)


def _machine_meta(kind, path, *, slots, p, w, depth, turns_per_slot, magnet, steel, rotor_method, rotate_groups,
                  torque_groups, bdry, radii, estimate_d, gap_rotor_side=None) -> dict[str, Any]:
    """Common machine metadata. ``air_gap_rotor_side`` ('inner' / 'outer', None without an air-gap
    element) says which side of the air-gap element 'AGE' is the rotor: the experiments' ``gap_side``."""
    return {
        "kind": kind, "path": str(path), "units": "millimeters", "depth_mm": depth, "slots": slots,
        "pole_pairs": p, "poles": 2 * p, "circuits": ["A", "B", "C"], "turns_per_slot": turns_per_slot,
        "layers": w["layers"], "coil_span": w["coil_span"], "slot_phases": w["layout"],
        "slot_angles_deg": w["slot_angles_deg"],
        "winding": {k: w[k] for k in ("q", "q_fraction", "t", "method", "kw1", "kw", "slot_offset_deg")},
        "rotor_method": rotor_method, "rotate_groups": rotate_groups, "torque_groups": torque_groups,
        "air_gap_boundary": bdry, "air_gap_rotor_side": gap_rotor_side if bdry else None,
        "center": [0.0, 0.0], "radii_mm": radii, "magnet": magnet, "steel": steel,
        "d_axis_angle_deg": 0.0, "theta0_deg": 0.0,
        "drive": {"circuits": ["A", "B", "C"], "poles": 2 * p, "theta0_deg": 0.0},
        "sector": None, "full_machine_only": True,
        "estimate": estimate_d,
    }


# ----------------------------------------------------------------------------- IPM

def build_ipm(link, path: str, *, slots: int = 24, poles: int | None = None, pole_pairs: int | None = None,
              layers: int = 1, coil_span: int | None = None, layout: str = "v", rotor_or: float = 35.0,
              gap: float = 1.0, stator_or: float = 65.0, slot_open: float = 2.0, tip_h: float = 1.0,
              slot_w: float = 4.5, slot_depth: float = 14.0, magnet_w: float = 18.0, magnet_t: float = 3.5,
              v_angle: float = 120.0, rib: float = 1.5, bridge: float = 1.0, pocket_len: float = 2.0,
              depth: float = 50.0, turns_per_slot: int = 20, steel: str = "M-19 14 mil", magnet: str = "N42",
              mesh_gap: float = 0.35, mesh_magnet: float = 1.0, mesh_iron: float = 2.5, mesh_coil: float = 2.0,
              smartmesh: bool = False, precision: float = 1e-8) -> dict[str, Any]:
    """Planar inner-rotor interior-PM machine (mm), full machine only (no symmetry sector).

    Defaults: 24 slots, 4 poles, single-layer winding, V layout (two 18 x 3.5 mm N42 magnets per
    pole at 120 deg), M-19 14 mil, 1 mm air gap, 50 mm stack, 20 turns per slot. ``layout='flat'``
    puts one ``magnet_w`` x ``magnet_t`` bar per pole (``rib`` and ``v_angle`` unused). Air pockets
    run from each magnet end along the magnet to a uniform bridge of thickness ``bridge`` under the
    rotor surface (see :func:`ipm_pole_geometry`).

    The rotor moves through a FEMM 5 periodic air-gap element (boundary ``AGE``, BdryFormat 6)
    between two circles at 40 % and 60 % of the gap: rotate with ``mi_modifyboundprop('AGE', 10,
    angle)`` (experiments ``method='age'``, ``gap_boundary='AGE'``), torque from
    ``mo_gapintegral('AGE', 0)``. Rotor (iron, magnets, pockets, rotor-side air) = group 1, stator
    iron 2, coils 3. Phase A axis and the d-axis (pole 0, magnetised outward) at 0 deg when the rotor
    angle is 0: ``theta0_deg = 0``. Circuits ``A``, ``B``, ``C`` (series, 0 A)."""
    p = 2 if poles is None and pole_pairs is None else estimate.resolve_pole_pairs(poles, pole_pairs, "build_ipm")
    w = winding_for(slots, p, layers, coil_span)
    tpl = _turns_per_layer(turns_per_slot, layers)
    Rs = rotor_or + gap
    geo = ipm_pole_geometry(layout=layout, rotor_or=rotor_or, bridge=bridge, magnet_w=magnet_w, magnet_t=magnet_t,
                            pocket_len=pocket_len, rib=rib, v_angle=v_angle, poles=2 * p)
    probs = geo["problems"] + stator_checks(slots, Rs, slot_open, tip_h, slot_w, slot_depth, stator_or, False)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    _setup(link, depth, precision, smartmesh, steel, magnet)

    # ---- stator
    x_bot = _draw_slotted_stator(link, slots=slots, bore=Rs, slot_open=slot_open, tip_h=tip_h, slot_w=slot_w,
                                 slot_depth=slot_depth, offset=w["slot_offset_deg"], sides=w["layout"], turns=tpl,
                                 mesh_coil=mesh_coil)
    _circle(link, stator_or, maxseg=3, bdry="A=0", group=2)
    _label(link, (x_bot + stator_or) / 2, 0.0, steel, group=2, meshsize=mesh_iron)

    # ---- rotor: outer circle, per pole magnets + pockets
    _circle(link, rotor_or, maxseg=1, group=1)
    npole = 2 * p
    for j in range(npole):
        th = j * 360.0 / npole
        flip = 180.0 if j % 2 else 0.0
        done: set = set()

        def seg(a, b):
            key = tuple(sorted((a, b)))
            if key in done:
                return
            done.add(key)
            link.call("mi_addsegment", *_rot(a, th), *_rot(b, th))

        pts = {q for g in geo["magnets"] + geo["pockets"] for q in g["pts"]}
        for q in sorted(pts):
            link.call("mi_addnode", *_rot(q, th))
        for mg in geo["magnets"]:
            P = mg["pts"]
            for i in range(len(P)):
                seg(P[i], P[(i + 1) % len(P)])
        for pk in geo["pockets"]:
            P = pk["pts"]
            arc = pk["arc"]
            for i in range(len(P)):
                a, b = P[i], P[(i + 1) % len(P)]
                if arc and {a, b} == set(arc):
                    continue
                seg(a, b)
            if arc:
                a0, a1 = arc
                span = _polar_deg(a1) - _polar_deg(a0)
                link.call("mi_addarc", *_rot(a0, th), *_rot(a1, th), span, 1)
        for mg in geo["magnets"]:
            cx, cy = _rot(_centroid(mg["pts"]), th)
            _label(link, cx, cy, magnet, magdir=(th + mg["dir"] + flip) % 360, group=1, meshsize=mesh_magnet)
        for pk in geo["pockets"]:
            cx, cy = _rot(_centroid(pk["pts"]), th)
            _label(link, cx, cy, "Air", group=1, meshsize=mesh_magnet)
    _label(link, 0.0, 0.0, steel, group=1, meshsize=mesh_iron)

    # ---- air gap: periodic air-gap element
    Ri, Ro = rotor_or + gap * 0.4, rotor_or + gap * 0.6
    link.call("mi_addboundprop", "AGE", 0, 0, 0, 0, 0, 0, 0, 0, 6, 0, 0)
    _circle(link, Ri, maxseg=1, bdry="AGE", group=1)
    _circle(link, Ro, maxseg=1, bdry="AGE", group=0)
    _set_group_circle(link, 0, 0, rotor_or + 1e-3, 1)
    _label(link, (rotor_or + Ri) / 2, 0, "Air", group=1, meshsize=mesh_gap)
    _label(link, (Ro + Rs) / 2, 0, "Air", group=0, meshsize=mesh_gap)
    _label(link, (Ri + Ro) / 2, 0, "<No Mesh>", group=0)
    _save(link, path)

    # ---- analytic reference
    br, mu_r, br_src = magnet_br(magnet)
    kc = estimate.carter_coefficient(2 * math.pi * Rs / slots, slot_open, gap)
    r_g = rotor_or + gap / 2
    half = math.radians(geo["pole_half_arc_deg"])
    arc_frac = 2 * half / (math.pi / p)
    bg = estimate.ipm_gap_b(br, mu_r, geo["magnet_width_per_pole"] * 1e-3, magnet_t * 1e-3, 2 * half * r_g * 1e-3,
                            gap * 1e-3, kc, B_SAT_BRIDGE * geo["leakage_width"] * 1e-3)
    n_ph = turns_per_slot * slots / 3 / 2
    b1 = 4 / math.pi * bg * math.sin(arc_frac * math.pi / 2)
    psi1 = estimate.spm_flux_linkage_fundamental(bg, r_g * 1e-3, depth * 1e-3, p, n_ph, w["kw1"], arc_frac)
    est = {"Br_T": br, "mu_r": mu_r, "Br_source": br_src, "carter": kc, "gap_B_T": bg, "gap_B1_peak_T": b1,
           "pole_arc_fraction": arc_frac, "turns_per_phase": n_ph, "winding_factor": w["kw1"],
           "psi_pm_peak_Wb": psi1, "cogging_period_deg": estimate.cogging_period_deg(slots, 2 * p),
           "emf_peak_V_at_1000rpm": estimate.emf_from_flux_linkage(psi1, 1000, p),
           "tolerance": {"gap_B1_peak_T": 0.25, "psi_pm_peak_Wb": 0.25},
           "notes": (f"one-pole magnetic circuit (estimate.ipm_gap_b): ideal iron, bridges and rib saturated at "
                     f"{B_SAT_BRIDGE} T, flux crossing the gap only over the pole arc between the pockets "
                     "(flat top), Carter factor for slotting; leakage through the pockets, q-axis iron and pole-piece "
                     "saturation are ignored, hence the 25 % tolerance")}
    meta = _machine_meta("ipm", path, slots=slots, p=p, w=w, depth=depth, turns_per_slot=turns_per_slot,
                         magnet=magnet, steel=steel, rotor_method="age", rotate_groups=[1], torque_groups=[1],
                         bdry="AGE", radii={"rotor": rotor_or, "bridge": geo["bridge_radius"], "age_inner": Ri,
                                            "age_outer": Ro, "bore": Rs, "outer": stator_or}, estimate_d=est,
                         gap_rotor_side="inner")
    meta.update({"layout": layout, "pole_geometry": {"pole_half_arc_deg": geo["pole_half_arc_deg"],
                                                     "q_axis_web_mm": geo["q_axis_web"],
                                                     "min_radius_mm": geo["min_radius"],
                                                     "magnet_width_per_pole_mm": geo["magnet_width_per_pole"]},
                 "probe_gap_radius_mm": (Ro + Rs) / 2})
    return meta


# ----------------------------------------------------------------------------- outer-rotor SPM

def spm_outer_checks(*, stator_ir: float, stator_or: float, gap: float, magnet_t: float, rotor_or: float,
                     magnet_arc: float) -> list[tuple[str, str]]:
    out = []
    if stator_ir >= stator_or:
        out.append((f"stator_ir {stator_ir} mm >= stator_or {stator_or} mm", "Use stator_ir < stator_or."))
    yoke = rotor_or - (stator_or + gap + magnet_t)
    if yoke < MIN_FEATURE:
        out.append((f"no rotor back-iron: rotor_or {rotor_or} mm <= stator_or + gap + magnet_t = "
                    f"{stator_or + gap + magnet_t} mm", "Increase rotor_or or reduce magnet_t / gap."))
    if not 0 < magnet_arc <= 1:
        out.append((f"magnet_arc {magnet_arc} must be in (0, 1]", "Use the magnet arc as a fraction of the pole pitch."))
    return out


def build_spm_outer(link, path: str, *, slots: int = 12, poles: int | None = None, pole_pairs: int | None = None,
                    layers: int = 2, coil_span: int | None = None, stator_ir: float = 15.0, stator_or: float = 40.0,
                    gap: float = 1.0, magnet_t: float = 3.0, magnet_arc: float = 0.9, rotor_or: float = 52.0,
                    slot_open: float = 2.0, tip_h: float = 1.5, slot_w: float = 4.5, slot_depth: float = 7.0,
                    depth: float = 50.0, turns_per_slot: int = 40, steel: str = "M-19 14 mil", magnet: str = "N42",
                    mesh_gap: float = 0.35, mesh_magnet: float = 1.0, mesh_iron: float = 2.5, mesh_coil: float = 2.0,
                    rotor_method: str = "age", smartmesh: bool = False, precision: float = 1e-8) -> dict[str, Any]:
    """Planar outer-rotor surface-PM machine (mm), full machine only (no symmetry sector).

    The stator is inside (yoke from ``stator_ir`` to the slot bottoms, parallel slots cut inwards
    from ``stator_or``; air hub inside ``stator_ir``), the rotor outside: magnets of thickness
    ``magnet_t`` covering ``magnet_arc`` of each pole pitch on the inner surface of a back-iron ring
    up to ``rotor_or`` (A = 0 on its outer surface). Defaults: 12 slots, 10 poles, double-layer
    tooth-coil winding (kw1 0.933), N42, M-19 14 mil, 50 mm stack, 40 turns per slot (20 per layer).

    Rotor motion:

    * ``rotor_method='age'`` (default): periodic air-gap element 'AGE' between circles at 0.4 and
      0.6 of the gap, ``<No Mesh>`` between them, the ROTOR on the OUTER side. The experiments step
      the outer angle (``gap_side='outer'``: ``mi_modifyboundprop('AGE', 11, angle)``) and read the
      rotor torque from ``mo_gapintegral`` with the sign measured for that arrangement
      (docs/femm5-facts.md); metadata ``air_gap_rotor_side = 'outer'``. The mesh never changes, so
      cogging carries no re-meshing noise.
    * ``rotor_method='rotate'``: rotate groups [1, 10] about the origin (rotor iron + magnets = 1,
      rotor-side air ring = 10, sliding circle mid-gap) and re-mesh, WST torque on group 1.

    Phase A axis and the d-axis (magnet 0 magnetised radially outward, so flux crosses the gap
    outward at 0 deg as in the inner-rotor templates) at 0 deg: ``theta0_deg = 0``."""
    if rotor_method not in ("age", "rotate"):
        raise GeometryError(f"rotor_method must be 'age' or 'rotate', got {rotor_method!r}",
                            "Use rotor_method='age' (air-gap element, default) or 'rotate' (re-mesh).")
    p = 5 if poles is None and pole_pairs is None else estimate.resolve_pole_pairs(poles, pole_pairs,
                                                                                    "build_spm_outer")
    w = winding_for(slots, p, layers, coil_span)
    tpl = _turns_per_layer(turns_per_slot, layers)
    probs = spm_outer_checks(stator_ir=stator_ir, stator_or=stator_or, gap=gap, magnet_t=magnet_t,
                             rotor_or=rotor_or, magnet_arc=magnet_arc)
    probs += stator_checks(slots, stator_or, slot_open, tip_h, slot_w, slot_depth, stator_ir, True)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    Rm_in = stator_or + gap
    Rm_out = Rm_in + magnet_t
    Ri = stator_or + gap / 2
    _setup(link, depth, precision, smartmesh, steel, magnet)

    # ---- rotor (drawn first so a circle selection can group it), sliding circle
    _circle(link, rotor_or, maxseg=1, bdry="A=0")
    npole = 2 * p
    span = 360.0 / npole
    full = magnet_arc >= 1 - 1e-9
    half = span / 2 if full else magnet_arc * span / 2

    def pol(r, deg):
        return r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))

    if full:
        edges = [span / 2 + j * span for j in range(npole)]
        for r in (Rm_in, Rm_out):
            for e in edges:
                link.call("mi_addnode", *pol(r, e))
        for j, e in enumerate(edges):
            e2 = edges[(j + 1) % npole]
            for r in (Rm_in, Rm_out):
                link.call("mi_addarc", *pol(r, e), *pol(r, e2), span, 1)
            link.call("mi_addsegment", *pol(Rm_in, e), *pol(Rm_out, e))
    else:
        for j in range(npole):
            c = j * span
            for r in (Rm_in, Rm_out):
                for e in (c - half, c + half):
                    link.call("mi_addnode", *pol(r, e))
        for j in range(npole):
            c = j * span
            for r in (Rm_in, Rm_out):
                link.call("mi_addarc", *pol(r, c - half), *pol(r, c + half), 2 * half, 1)
            link.call("mi_addarc", *pol(Rm_out, c + half), *pol(Rm_out, c + span - half), span - 2 * half, 1)
            for e in (c - half, c + half):
                link.call("mi_addsegment", *pol(Rm_in, e), *pol(Rm_out, e))
    age = rotor_method == "age"
    if age:
        Ri, Ro = stator_or + 0.4 * gap, stator_or + 0.6 * gap     # stator side (inner), rotor side (outer)
        _set_group_circle(link, 0, 0, rotor_or + 1e-3, 1)
        link.call("mi_addboundprop", "AGE", 0, 0, 0, 0, 0, 0, 0, 0, 6, 0, 0)
        _circle(link, Ro, maxseg=1, bdry="AGE", group=1)
        _circle(link, Ri, maxseg=1, bdry="AGE", group=0)
    else:
        _circle(link, Ri, maxseg=1, start_deg=0)
        _set_group_circle(link, 0, 0, rotor_or + 1e-3, 1)
        _set_group_circle_ring(link, Ri, 10)
    for j in range(npole):
        c = j * span
        mdir = c if j % 2 == 0 else c + 180.0
        _label(link, *pol((Rm_in + Rm_out) / 2, c), magnet, magdir=mdir % 360, group=1, meshsize=mesh_magnet)
    _label(link, *pol((Rm_out + rotor_or) / 2, 0.0), steel, group=1, meshsize=mesh_iron)
    if age:
        _label(link, *pol((Ro + Rm_in) / 2, 0.0), "Air", group=1, meshsize=mesh_gap)
        _label(link, *pol((Ri + Ro) / 2, 0.0), "<No Mesh>", group=0)    # the AGE annulus is not meshed
    else:
        _label(link, *pol((Ri + Rm_in) / 2, 0.0), "Air", group=10, meshsize=mesh_gap)

    # ---- stator inside
    x_bot = _draw_slotted_stator(link, slots=slots, bore=stator_or, slot_open=slot_open, tip_h=tip_h, slot_w=slot_w,
                                 slot_depth=slot_depth, offset=w["slot_offset_deg"], sides=w["layout"], turns=tpl,
                                 mesh_coil=mesh_coil, inward=True)
    if stator_ir > 0:
        _circle(link, stator_ir, maxseg=3, group=2)
        _label(link, 0.0, 0.0, "Air", group=0, meshsize=mesh_iron)
    _label(link, (max(stator_ir, 0.0) + x_bot) / 2, 0.0, steel, group=2, meshsize=mesh_iron)
    _label(link, (stator_or + Ri) / 2, 0.0, "Air", group=0, meshsize=mesh_gap)
    _save(link, path)

    # ---- analytic reference (flat-gap SPM, as the inner-rotor benchmark)
    br, mu_r, br_src = magnet_br(magnet)
    kc = estimate.carter_coefficient(2 * math.pi * stator_or / slots, slot_open, gap)
    bg = estimate.spm_gap_b(br, mu_r, magnet_t, gap, kc)
    r_g = (stator_or + Rm_in) / 2
    n_ph = turns_per_slot * slots / 3 / 2
    b1 = 4 / math.pi * bg * math.sin(magnet_arc * math.pi / 2)
    psi1 = estimate.spm_flux_linkage_fundamental(bg, r_g * 1e-3, depth * 1e-3, p, n_ph, w["kw1"], magnet_arc)
    est = {"Br_T": br, "mu_r": mu_r, "Br_source": br_src, "carter": kc, "gap_B_T": bg, "gap_B1_peak_T": b1,
           "magnet_arc_fraction": magnet_arc, "turns_per_phase": n_ph, "winding_factor": w["kw1"],
           "psi_pm_peak_Wb": psi1, "cogging_period_deg": estimate.cogging_period_deg(slots, 2 * p),
           "emf_peak_V_at_1000rpm": estimate.emf_from_flux_linkage(psi1, 1000, p),
           "tolerance": {"gap_B1_peak_T": 0.15, "psi_pm_peak_Wb": 0.2},
           "notes": "flat-gap SPM (estimate.spm_gap_b with Carter factor), no leakage between magnets, ideal "
                    "steel; FEMM is typically 5-15 % lower (same idealisation as the inner-rotor benchmark)"}
    radii = {"stator_inner": stator_ir, "bore": stator_or, "magnet_inner": Rm_in, "magnet_outer": Rm_out,
             "outer": rotor_or}
    radii.update({"age_inner": Ri, "age_outer": Ro} if age else {"sliding": Ri})
    return _machine_meta("spm_outer", path, slots=slots, p=p, w=w, depth=depth, turns_per_slot=turns_per_slot,
                         magnet=magnet, steel=steel, rotor_method=rotor_method,
                         rotate_groups=[1] if age else [1, 10], torque_groups=[1], bdry="AGE" if age else None,
                         radii=radii, estimate_d=est, gap_rotor_side="outer" if age else None) | {
        "magnet_arc": magnet_arc, "probe_gap_radius_mm": (stator_or + Ri) / 2}
