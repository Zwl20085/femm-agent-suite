"""Parametric magnetic devices drawn over the FEMM command protocol (registered in
:mod:`femm_agent.templates`):

* :func:`build_inductor_ei`  planar gapped EI-core inductor, centre-leg winding, gap in the centre leg
                             or in all three legs
* :func:`build_transformer`  planar single-phase two-winding transformer, shell type (windings on the
                             centre leg) or core type (windings on one leg), concentric windings
* :func:`build_solenoid`     axisymmetric plunger solenoid: steel frame (shell, two plates, a fixed
                             stop), coil, and a plunger through the bottom plate

All are magnetostatic, closed by an ``mi_makeABC`` open boundary, in millimetres. The geometry checks
(``*_checks``) are pure so :func:`femm_agent.templates.validate` refuses impossible geometry before
FEMM runs. Analytic references (``estimate``) carry a tolerance and cite their formula.
"""
from __future__ import annotations

import math
from typing import Any

from .benchmarks import _label, _material, _save
from .templates_pm import MIN_FEATURE, GeometryError
from .units import MU0


# ----------------------------------------------------------------------------- drawing helpers

class _Sketch:
    """Nodes and segments drawn once each (keyed by rounded coordinates), so polygons that share an
    edge (core and I-bar, coil and window) do not create duplicate segments. Shared edges must be
    split at the same nodes in both polygons."""

    def __init__(self, link):
        self.link = link
        self.nodes: set = set()
        self.segs: set = set()

    @staticmethod
    def _k(p):
        return (round(p[0], 9), round(p[1], 9))

    def node(self, p):
        k = self._k(p)
        if k not in self.nodes:
            self.nodes.add(k)
            self.link.call("mi_addnode", p[0], p[1])

    def seg(self, a, b):
        ka, kb = self._k(a), self._k(b)
        key = (ka, kb) if ka <= kb else (kb, ka)
        if key in self.segs:
            return
        self.node(a)
        self.node(b)
        self.segs.add(key)
        self.link.call("mi_addsegment", a[0], a[1], b[0], b[1])

    def poly(self, pts):
        for i in range(len(pts)):
            self.seg(pts[i], pts[(i + 1) % len(pts)])

    def rect(self, x1, y1, x2, y2):
        self.poly([(x1, y1), (x2, y1), (x2, y2), (x1, y2)])


def _seg_mesh(link, a, b, size, group=0):
    """Maximum element size ``size`` along the segment a-b (selected by its midpoint)."""
    link.call("mi_clearselected")
    link.call("mi_selectsegment", (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    link.call("mi_setsegmentprop", "", size, 0, 0, group)
    link.call("mi_clearselected")


def _set_group_rect(link, x1, y1, x2, y2, group):
    link.call("mi_clearselected")
    link.call("mi_selectrectangle", x1, y1, x2, y2, 4)
    link.call("mi_setgroup", group)
    link.call("mi_clearselected")


def _mu_r(core: str) -> float | None:
    """Relative permeability of a 'linear:<mu_r>' core, None for a library (B-H) material."""
    return float(core.split(":", 1)[1]) if core.startswith("linear:") else None


def roters_fringe(g: float, t: float, aligned: bool = False) -> float:
    """Relative 2D fringing permeance (per unit depth, in units of mu0) of one pole side, from H. C.
    Roters, *Electromagnetic Devices* (Wiley 1941): flux paths of a straight part g plus a circular
    arc of radius r from the pole side out to an extent t.

    * pole side facing a flat surface that extends beyond the pole (quarter circle):
      ``(2/pi) ln(1 + pi t / (2 g))``
    * two aligned pole sides (semicircle, ``aligned=True``): ``(1/pi) ln(1 + pi t / g)``"""
    if g <= 0 or t <= 0:
        return 0.0
    if aligned:
        return math.log(1 + math.pi * t / g) / math.pi
    return 2 / math.pi * math.log(1 + math.pi * t / (2 * g))


def rogowski_factor(h: float, s: float) -> float:
    """Rogowski factor K_R = 1 - (1 - exp(-pi h / s)) s / (pi h) of concentric windings of height h
    and total radial build s (both windings plus the duct): the effective leakage-field height is
    h / K_R when no iron closes the winding ends."""
    x = math.pi * h / s
    return 1.0 - (1.0 - math.exp(-x)) / x


# ----------------------------------------------------------------------------- open-boundary extent

ABC_MARGIN = 1.1     # abc_radius must exceed the farthest drawn point or region label by this factor


def _farthest(centre: tuple[float, float], points) -> float:
    return max(math.hypot(x - centre[0], y - centre[1]) for x, y in points)


def abc_problem(abc_radius: float | None, extent: float) -> list[tuple[str, str]]:
    """A problem when an explicit ``abc_radius`` does not enclose everything the builder draws inside
    the mi_makeABC circle (geometry and the outside air label) with the ABC_MARGIN margin. Without
    this the outside air label falls outside the circle and FEMM stops the mesh with "a region has no
    material assigned" (measured; docs/femm5-facts.md)."""
    if abc_radius is None or abc_radius > ABC_MARGIN * extent:
        return []
    return [(f"abc_radius {abc_radius:g} mm does not enclose the model: the farthest drawn point or air label is "
             f"{extent:.4g} mm from the boundary centre (needs > {ABC_MARGIN:g} x that = {ABC_MARGIN * extent:.4g} mm)",
             f"Use abc_radius >= {1.5 * extent:.4g} mm (1.5 x), or null for the default (3 x the model size).")]


def inductor_ei_abc_extent(*, center_w: float, outer_w: float, window_w: float, window_h: float, yoke: float,
                           i_h: float, gap: float, gap_location: str, **_: Any) -> float:
    """Farthest point build_inductor_ei places inside its open boundary, from the boundary centre (mm)."""
    xo = center_w / 2 + window_w + outer_w
    top = yoke + window_h + i_h + (gap if gap_location == "all" else 0.0)
    size = max(2 * xo, top)
    cy = top / 2
    return _farthest((0.0, cy), [(xo, 0.0), (xo, top), (xo + 0.5 * size, cy)])


def transformer_abc_extent(*, core_type: str, leg_w: float, outer_w: float, window_w: float, window_h: float,
                           yoke: float, leg_clearance: float, primary_build: float, duct: float,
                           secondary_build: float, winding_h: float, **_: Any) -> float:
    """Farthest point build_transformer places inside its open boundary, from the boundary centre (mm)."""
    H = 2 * yoke + window_h
    if core_type == "shell":
        xo = leg_w / 2 + window_w + outer_w
        cx, pts = 0.0, [(xo, 0.0), (xo, H), (xo + 0.5 * max(2 * xo, H), H / 2)]
    else:
        width = 2 * leg_w + window_w
        x_left = -(leg_clearance + primary_build + duct + secondary_build)    # the outside winding side
        y1 = yoke + (window_h - winding_h) / 2
        cx, pts = width / 2, [(width, 0.0), (width, H), (width + 0.5 * max(width, H), H / 2), (0.0, 0.0),
                              (x_left, y1), (x_left, H - y1)]
    return _farthest((cx, H / 2), pts)


def solenoid_abc_extent(*, frame_or: float, frame_h: float, plate_t: float, stop_len: float, gap: float,
                        plunger_len: float, plunger_r: float, **_: Any) -> float:
    """Farthest point build_solenoid places inside its open boundary, from the boundary centre (mm); its
    outside air label is placed at a fraction of the radius and is always inside."""
    z_b = frame_h - plate_t - stop_len - gap - plunger_len
    zc = (z_b + frame_h) / 2
    return _farthest((0.0, zc), [(frame_or, 0.0), (frame_or, frame_h), (0.0, frame_h), (plunger_r, z_b),
                                 (0.0, z_b)])


# ----------------------------------------------------------------------------- EI inductor

def inductor_ei_checks(*, center_w: float, outer_w: float, window_w: float, window_h: float, yoke: float,
                       i_h: float, gap: float, gap_location: str, coil_clearance: float) -> list[tuple[str, str]]:
    out = []
    if window_w - 2 * coil_clearance < MIN_FEATURE:
        out.append((f"no room for the coil across the window: window_w - 2 coil_clearance = "
                    f"{window_w - 2 * coil_clearance:.3f} mm", "Increase window_w or reduce coil_clearance."))
    if window_h - 2 * coil_clearance < MIN_FEATURE:
        out.append((f"no room for the coil along the window: window_h - 2 coil_clearance = "
                    f"{window_h - 2 * coil_clearance:.3f} mm", "Increase window_h or reduce coil_clearance."))
    if gap_location == "center" and gap >= window_h - coil_clearance:
        out.append((f"the centre-leg gap {gap} mm reaches the coil (window_h {window_h} mm, coil_clearance "
                    f"{coil_clearance} mm)", "Reduce gap or increase window_h."))
    return out


def build_inductor_ei(link, path: str, *, gap: float = 1.0, gap_location: str = "center", center_w: float = 20.0,
                      outer_w: float = 10.0, window_w: float = 10.0, window_h: float = 30.0, yoke: float = 10.0,
                      i_h: float = 10.0, depth: float = 20.0, coil_clearance: float = 1.0, turns: int = 100,
                      current: float = 1.0, core: str = "M-19 14 mil", abc_radius: float | None = None,
                      mesh_gap: float = 0.25, mesh_core: float = 2.0, mesh_coil: float = 1.5,
                      precision: float = 1e-8) -> dict[str, Any]:
    """Planar gapped EI-core inductor (mm): E-core with its legs up (back from y = 0 to ``yoke``,
    centre leg ``center_w``, outer legs ``outer_w``, windows ``window_w`` x ``window_h``) and an
    I-bar of thickness ``i_h`` on top; a coil of ``turns`` around the centre leg fills both windows up
    to ``coil_clearance`` (+turns in the left window, -turns in the right, circuit ``coil``).

    ``gap_location='center'``: only the centre leg is shortened by ``gap`` (outer legs touch the
    I-bar); ``'all'``: the I-bar sits ``gap`` above all three legs. Groups: I-bar 1, E-core 2, coil 3.
    ``core`` is a FEMM 5 library name or ``'linear:<mu_r>'``.

    Estimate (2D, per unit depth times ``depth``): L = N^2 mu0 d / (1 / P'_gap + R'_core) + L_window.
    P'_gap = w / g plus Roters fringing per pole side (:func:`roters_fringe`): a leg side facing the
    I-bar (quarter circle) out to t = min(window_w, window_h) ('center') or min(window_w / 2,
    window_h) ('all', the window is shared by two legs); the outer side of an outer leg against the
    flush I-bar end (semicircle) out to t = i_h. 'all': centre gap in series with the two outer gaps
    in parallel. R'_core (linear cores only) = sum of l / (mu_r w) over centre leg, outer legs, yoke and
    I-bar, the two outer loops in parallel. L_window: the window
    field of a coil filling the window height h_c across the window width, H(y) = N I y / (h_c
    window_w), stores mu0 N^2 I^2 d h_c / (6 window_w) per window: L_window = 2 mu0 N^2 d h_c /
    (3 window_w). Fringing and window leakage are added as independent paths although they share the
    window, so the estimate leans high; tolerance 15 %."""
    if gap_location not in ("center", "all"):
        raise GeometryError(f"gap_location must be 'center' or 'all', got {gap_location!r}",
                            "Use gap_location='center' or 'all'.")
    probs = inductor_ei_checks(center_w=center_w, outer_w=outer_w, window_w=window_w, window_h=window_h, yoke=yoke,
                               i_h=i_h, gap=gap, gap_location=gap_location, coil_clearance=coil_clearance)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    link.call("newdocument", 0)
    link.call("mi_probdef", 0, "millimeters", "planar", precision, depth, 30)
    link.call("mi_getmaterial", "Air")
    link.call("mi_getmaterial", "Copper")
    core_name = _material(link, core)
    link.call("mi_addcircprop", "coil", current, 1)
    xo = center_w / 2 + window_w + outer_w
    xi = center_w / 2 + window_w
    xc = center_w / 2
    yT = yoke + window_h
    center = gap_location == "center"
    yc = yT - gap if center else yT
    yI = yT if center else yT + gap
    sk = _Sketch(link)
    sk.poly([(-xo, 0), (xo, 0), (xo, yT), (xi, yT), (xi, yoke), (xc, yoke), (xc, yc), (-xc, yc), (-xc, yoke),
             (-xi, yoke), (-xi, yT), (-xo, yT)])
    sk.poly([(-xo, yI), (-xi, yI), (-xc, yI), (xc, yI), (xi, yI), (xo, yI), (xo, yI + i_h), (-xo, yI + i_h)])
    c1, c2 = xc + coil_clearance, xi - coil_clearance
    cy1, cy2 = yoke + coil_clearance, yT - coil_clearance
    for s in (1, -1):
        sk.rect(s * c1, cy1, s * c2, cy2)
    top = yI + i_h
    size = max(2 * xo, top)
    R = abc_radius or 3.0 * size
    cy = top / 2
    link.call("mi_makeABC", 7, R, 0, cy, 0)
    _label(link, 0, yoke / 2, core_name, group=2, meshsize=mesh_core)
    _label(link, 0, yI + i_h / 2, core_name, group=1, meshsize=mesh_core)
    for s in (1, -1):
        _label(link, -s * (c1 + c2) / 2, (cy1 + cy2) / 2, "Copper", "coil", group=3, turns=s * turns,
               meshsize=mesh_coil)
    if center:
        _label(link, 0, yT - gap / 2, "Air")          # windows + gap: one closed air region
    _label(link, xo + 0.5 * size, cy, "Air")
    faces = [((-xc, yc), (xc, yc)), ((-xc, yI), (xc, yI))]
    if not center:
        faces += [((s * xi, yT), (s * xo, yT)) for s in (1, -1)] + [((s * xi, yI), (s * xo, yI)) for s in (1, -1)]
    for a, b in faces:
        _seg_mesh(link, a, b, mesh_gap)
    _set_group_rect(link, -xo - 1e-3, yI - 1e-3, xo + 1e-3, yI + i_h + 1e-3, 1)
    _save(link, path)

    # ---- analytic reference
    d = depth * 1e-3
    mu_r = _mu_r(core)
    hc = cy2 - cy1
    if center:
        t = min(window_w, window_h)
        p_c = center_w / gap + 2 * roters_fringe(gap, t)
        p_gap = p_c
        parts = {"center_permeance_rel": p_c}
    else:
        t = min(window_w / 2, window_h)
        p_c = center_w / gap + 2 * roters_fringe(gap, t)
        p_o = outer_w / gap + roters_fringe(gap, t) + roters_fringe(gap, i_h, aligned=True)
        p_gap = 1 / (1 / p_c + 1 / (2 * p_o))
        parts = {"center_permeance_rel": p_c, "outer_permeance_rel": p_o}
    l_fe = 2 * (xo - outer_w / 2) + 2 * ((yI + i_h / 2) - yoke / 2)
    # core sections in series, the two outer loops in parallel (relative: mm / mm, per unit depth)
    h_leg, l_y = (yI + i_h / 2) - yoke / 2, xo - outer_w / 2
    r_core = (h_leg / center_w + (h_leg / outer_w + l_y / yoke + l_y / i_h) / 2) / mu_r if mu_r else 0.0
    l_gap = turns ** 2 * MU0 * d / (1 / p_gap + r_core)
    l_win = 2 * MU0 * turns ** 2 * d * hc / (3 * window_w)
    g_nofringe = center_w / gap if center else 1 / (gap / center_w + gap / (2 * outer_w))
    l_nofringe = turns ** 2 * MU0 * d / (1 / g_nofringe + r_core)
    j = turns * current / ((c2 - c1) * hc)
    est = {"inductance_H": l_gap + l_win, "inductance_gap_H": l_gap, "inductance_window_H": l_win,
           "inductance_no_fringing_H": l_nofringe, "gap_permeance_rel": p_gap, **parts,
           "core_reluctance_rel": r_core, "iron_path_mm": l_fe, "flux_linkage_Wb": (l_gap + l_win) * current,
           "tolerance": {"inductance_H": 0.15},
           "notes": ("2D reluctance model (build_inductor_ei docstring): gap permeance w/g + Roters fringing per pole "
                     "side, core reluctance for linear cores only (library steel taken as ideal), window leakage of "
                     "a coil filling the window; the fringing and window terms share the window and are added as "
                     "independent paths, so the estimate leans high: 15 % tolerance; linear in I (no saturation)")}
    # L(I) sweep up to 1.5 x the current that puts 2 T into the centre leg by the gap model (ideal iron)
    i_2t = 2.0 * turns * center_w * 1e-3 * d / l_gap
    currents = [float(f"{k * i_2t:.3g}") for k in (0.05, 0.25, 0.5, 0.75, 1.0, 1.5)]
    return {"kind": "inductor_ei", "path": str(path), "units": "millimeters", "depth_mm": depth,
            "groups": {"i_bar": 1, "core": 2, "coil": 3}, "circuits": ["coil"], "turns": turns, "current": current,
            "gap_mm": gap, "gap_location": gap_location, "core": core_name, "linear": mu_r is not None,
            "mu_r": mu_r, "J_A_per_mm2": j, "probe_gap_point": [0.0, (yc + yI) / 2],
            "coil_window_mm": [c2 - c1, hc],
            # exactly the keyword arguments of femm_experiment_inductance / experiments.inductance
            "inductance_test": {"circuits": ["coil"], "currents": currents},
            "current_2T_centre_leg_A": i_2t,
            "inductance_test_note": "L(I) currents: 0.05 ... 1.5 x current_2T_centre_leg_A, the current for 2 T in "
                                    "the centre leg (gap model, ideal iron); femm_experiment_inductance("
                                    "**inductance_test)",
            "estimate": est}


# ----------------------------------------------------------------------------- transformer

def transformer_checks(*, core_type: str, leg_w: float, outer_w: float, window_w: float, window_h: float,
                       leg_clearance: float, primary_build: float, duct: float, secondary_build: float,
                       winding_h: float) -> list[tuple[str, str]]:
    out = []
    build = leg_clearance + primary_build + duct + secondary_build
    if window_w - build < MIN_FEATURE:
        out.append((f"the windings do not fit across the window: leg_clearance + primary_build + duct + "
                    f"secondary_build = {build:.3f} mm vs window_w {window_w} mm",
                    "Increase window_w or reduce the winding builds / duct."))
    if winding_h > window_h - 2 * MIN_FEATURE:
        out.append((f"winding_h {winding_h} mm does not fit in window_h {window_h} mm",
                    "Use winding_h < window_h (leave a clearance to the yokes)."))
    return out


def build_transformer(link, path: str, *, core_type: str = "shell", leg_w: float = 20.0, outer_w: float = 10.0,
                      window_w: float = 15.0, window_h: float = 40.0, yoke: float = 10.0, depth: float = 40.0,
                      leg_clearance: float = 1.0, primary_build: float = 4.0, duct: float = 2.0,
                      secondary_build: float = 4.0, winding_h: float = 36.0, turns_primary: int = 100,
                      turns_secondary: int = 50, current_primary: float = 0.2, current_secondary: float = 0.0,
                      core: str = "M-19 14 mil", abc_radius: float | None = None, mesh_core: float = 2.0,
                      mesh_coil: float = 1.0, mesh_window: float = 1.0, precision: float = 1e-8) -> dict[str, Any]:
    """Planar single-phase two-winding transformer (mm) with concentric windings: the primary next to
    the leg (``leg_clearance`` away, radial build ``primary_build``), a ``duct``, then the secondary
    (``secondary_build``), both ``winding_h`` high and centred in the window height. Circuits
    ``primary`` / ``secondary`` (series), each with +turns on one side of the leg and -turns on the
    other, so with both currents positive their MMFs add (open-circuit psi_2 / psi_1 = +N2 / N1;
    ampere-turn balance: I2 = -(N1 / N2) I1).

    ``core_type='shell'``: centre leg ``leg_w``, two outer legs ``outer_w``, two windows; windings on
    the centre leg. ``'core'``: two legs ``leg_w`` (``outer_w`` unused), one window; windings on the
    left leg, one side in the window and one outside the core. Yokes ``yoke`` thick. Groups: core 2,
    primary 3, secondary 4.

    Leakage estimate (classical window formula, referred to the primary): L_s = mu0 N1^2 l (a1/3 +
    delta + a2/3) / h_eff per coil side of length l = depth, two sides per turn. h_eff = window_h for
    a side inside a window (the yokes close the leakage field), h_eff = winding_h / K_R
    (:func:`rogowski_factor`) for the outside side of the core type (no iron at the winding ends).
    Tolerance 10 % (shell), 15 % (core: the outside side is an open-air field)."""
    if core_type not in ("shell", "core"):
        raise GeometryError(f"core_type must be 'shell' or 'core', got {core_type!r}", "Use 'shell' or 'core'.")
    probs = transformer_checks(core_type=core_type, leg_w=leg_w, outer_w=outer_w, window_w=window_w,
                               window_h=window_h, leg_clearance=leg_clearance, primary_build=primary_build,
                               duct=duct, secondary_build=secondary_build, winding_h=winding_h)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    link.call("newdocument", 0)
    link.call("mi_probdef", 0, "millimeters", "planar", precision, depth, 30)
    link.call("mi_getmaterial", "Air")
    link.call("mi_getmaterial", "Copper")
    core_name = _material(link, core)
    link.call("mi_addcircprop", "primary", current_primary, 1)
    link.call("mi_addcircprop", "secondary", current_secondary, 1)
    sk = _Sketch(link)
    H = 2 * yoke + window_h
    y1, y2 = yoke + (window_h - winding_h) / 2, yoke + (window_h + winding_h) / 2
    ym = yoke + window_h / 2
    a1, a2 = primary_build, secondary_build
    if core_type == "shell":
        xo = leg_w / 2 + window_w + outer_w
        sk.rect(-xo, 0, xo, H)
        for s in (1, -1):
            sk.rect(s * leg_w / 2, yoke, s * (leg_w / 2 + window_w), yoke + window_h)
        # leg face at x = s * leg_w / 2, windings outward from it; s = -1 (left window) carries +turns
        sides = [(s, s * leg_w / 2, -s) for s in (-1, 1)]       # (direction away from the leg, leg face, sign)
        window_labels = [(s * (leg_w / 2 + leg_clearance + a1 + duct / 2), ym) for s in (-1, 1)]
        outside_label = (xo + 0.5 * max(2 * xo, H), H / 2)
        width = 2 * xo
        core_label = (0.0, yoke / 2)
    else:
        width = 2 * leg_w + window_w
        sk.rect(0, 0, width, H)
        sk.rect(leg_w, yoke, leg_w + window_w, yoke + window_h)
        sides = [(1, leg_w, 1), (-1, 0.0, -1)]                  # window side +turns, outside side -turns
        window_labels = [(leg_w + leg_clearance + a1 + duct / 2, ym)]
        outside_label = (width + 0.5 * max(width, H), H / 2)
        core_label = (width / 2, yoke / 2)
    coil_labels = []
    for direction, face, sign in sides:
        p_in, p_out = face + direction * leg_clearance, face + direction * (leg_clearance + a1)
        s_in = face + direction * (leg_clearance + a1 + duct)
        s_out = s_in + direction * a2
        sk.rect(min(p_in, p_out), y1, max(p_in, p_out), y2)
        sk.rect(min(s_in, s_out), y1, max(s_in, s_out), y2)
        coil_labels.append(((p_in + p_out) / 2, "primary", sign * turns_primary, 3))
        coil_labels.append(((s_in + s_out) / 2, "secondary", sign * turns_secondary, 4))
    size = max(width, H)
    R = abc_radius or 3.0 * size
    cx = 0.0 if core_type == "shell" else width / 2
    link.call("mi_makeABC", 7, R, cx, H / 2, 0)
    _label(link, *core_label, core_name, group=2, meshsize=mesh_core)
    for x, circ, n, grp in coil_labels:
        _label(link, x, ym, "Copper", circ, group=grp, turns=n, meshsize=mesh_coil)
    for x, y in window_labels:
        _label(link, x, y, "Air", meshsize=mesh_window)
    _label(link, *outside_label, "Air")
    _save(link, path)

    # ---- analytic reference
    d = depth * 1e-3
    s_build = a1 + duct + a2
    k_r = rogowski_factor(winding_h, s_build)
    dist = (a1 / 3 + duct + a2 / 3) * 1e-3
    h_sides = [window_h, window_h] if core_type == "shell" else [window_h, winding_h / k_r]
    l_leak = sum(MU0 * turns_primary ** 2 * d * dist / (h * 1e-3) for h in h_sides)
    mu_r = _mu_r(core)
    est = {"turns_ratio": turns_secondary / turns_primary, "leakage_inductance_H": l_leak, "rogowski_factor": k_r,
           "tolerance": {"turns_ratio": 0.01, "leakage_inductance_H": 0.10 if core_type == "shell" else 0.15},
           "notes": ("turns_ratio: open-circuit psi_2 / psi_1 (secondary at 0 A) equals N2 / N1 up to the primary "
                     "leakage flux (small for a closed high-permeability core); leakage_inductance_H referred to the "
                     "primary from the short-circuit (ampere-turn balanced) field: classical window formula "
                     "mu0 N1^2 l (a1/3 + delta + a2/3) / h_eff per coil side (build_transformer docstring), end turns "
                     "not in 2D")}
    if mu_r:
        if core_type == "shell":
            l_y = leg_w / 2 + window_w + outer_w / 2
            r_rel = (window_h + yoke) / leg_w + ((window_h + yoke) / outer_w + 2 * l_y / yoke) / 2
        else:
            r_rel = 2 * (window_h + yoke) / leg_w + 2 * (leg_w + window_w) / yoke
        est["magnetising_inductance_H"] = MU0 * mu_r * turns_primary ** 2 * d / r_rel
        est["notes"] += ("; magnetising_inductance_H (linear core): N1^2 mu0 mu_r d / sum(l / w) over the limbs and "
                         "yokes, mean path, no tolerance")
    return {"kind": "transformer", "path": str(path), "units": "millimeters", "depth_mm": depth,
            "core_type": core_type, "groups": {"core": 2, "primary": 3, "secondary": 4},
            "circuits": ["primary", "secondary"], "turns_primary": turns_primary, "turns_secondary": turns_secondary,
            "current_primary": current_primary, "current_secondary": current_secondary,
            "short_circuit_secondary_current": -turns_primary / turns_secondary * current_primary,
            "core": core_name, "linear": mu_r is not None, "mu_r": mu_r,
            # exactly the keyword arguments of femm_experiment_inductance / experiments.inductance
            "inductance_test": {"circuits": ["primary", "secondary"], "current": current_primary or 0.2},
            "inductance_test_note": "inductance matrix at one test current per circuit "
                                    "(femm_experiment_inductance(**inductance_test)); with a library steel the "
                                    "secant mutuals differ (M12 / M21 = 1.28 at 0.2 A on the default shell core, "
                                    "docs/femm5-facts.md): one current in either winding is not the same "
                                    "ampere-turns, so mutual_reciprocity is informational there",
            "estimate": est}


# ----------------------------------------------------------------------------- solenoid (axisymmetric)

def solenoid_checks(*, frame_or: float, frame_h: float, shell_t: float, plate_t: float, hole_r: float,
                    plunger_r: float, plunger_len: float, stop_len: float, gap: float, coil_ri: float,
                    coil_clearance: float) -> list[tuple[str, str]]:
    out = []
    if hole_r <= plunger_r:
        out.append((f"hole_r {hole_r} mm <= plunger_r {plunger_r} mm: the plunger does not fit through the bottom "
                    "plate", "Use hole_r > plunger_r (a radial clearance of 0.1-0.5 mm)."))
    if coil_ri <= max(plunger_r, hole_r):
        out.append((f"coil_ri {coil_ri} mm must exceed plunger_r and hole_r", "Increase coil_ri."))
    ro = frame_or - shell_t - coil_clearance
    if ro - coil_ri < MIN_FEATURE:
        out.append((f"no room for the coil radially: frame_or - shell_t - coil_clearance = {ro:.3f} mm vs coil_ri "
                    f"{coil_ri} mm", "Increase frame_or or reduce shell_t / coil_ri."))
    inner_h = frame_h - 2 * plate_t
    if inner_h - 2 * coil_clearance < MIN_FEATURE:
        out.append((f"no room for the coil axially: frame_h - 2 plate_t - 2 coil_clearance = "
                    f"{inner_h - 2 * coil_clearance:.3f} mm", "Increase frame_h or reduce plate_t."))
    z_s = frame_h - plate_t - stop_len
    if z_s - gap <= plate_t:
        out.append((f"the plunger top (z = {z_s - gap:.3f} mm) is below the top of the bottom plate (z = {plate_t} mm)",
                    "Reduce stop_len or gap, or increase frame_h."))
    if z_s - gap - plunger_len > -gap:
        out.append((f"the plunger (length {plunger_len} mm) must reach below the bottom plate by at least the gap "
                    f"so it stays in the hole while the gap closes: bottom at z = {z_s - gap - plunger_len:.3f} mm, "
                    f"needs <= {-gap} mm", "Increase plunger_len."))
    if stop_len <= 0 or stop_len >= inner_h:
        out.append((f"stop_len {stop_len} mm must be inside the frame (0 < stop_len < {inner_h} mm)",
                    "Use a stop shorter than the inner height."))
    return out


def build_solenoid(link, path: str, *, gap: float = 2.0, plunger_r: float = 6.0, plunger_len: float = 40.0,
                   hole_r: float = 6.3, stop_len: float = 8.0, frame_or: float = 20.0, frame_h: float = 40.0,
                   shell_t: float = 2.5, plate_t: float = 4.0, coil_ri: float = 7.5, coil_clearance: float = 0.5,
                   turns: int = 400, current: float = 1.0, steel: str = "1010 Steel (hot rolled)",
                   abc_radius: float | None = None, mesh_gap: float = 0.2, mesh_iron: float = 1.5,
                   mesh_coil: float = 1.5, precision: float = 1e-8) -> dict[str, Any]:
    """Axisymmetric plunger solenoid (mm; x = r, y = z): a steel frame (cylindrical shell from
    ``frame_or - shell_t`` to ``frame_or``, bottom plate with a hole of radius ``hole_r``, top plate
    with a stop of radius ``plunger_r`` reaching ``stop_len`` down from it), a coil (``coil_ri`` to the
    shell less ``coil_clearance``, between the plates less ``coil_clearance``) and a plunger of
    radius ``plunger_r`` through the hole, its top ``gap`` below the stop face.

    Groups: plunger 1 (move it along +y to close the gap: femm_experiment_force_vs_position(groups=[1],
    dy=...)), frame 2, coil 3; circuit ``coil``. The pull on the plunger is +y (towards the stop).

    Estimate (ideal iron, no fringing or leakage): flux Phi = N I / (R_g + R_s) with the working gap
    R_g = g / (mu0 pi r_p^2) and the radial sleeve gap at the bottom plate R_s = ln(hole_r / r_p) /
    (2 pi mu0 plate_t); force F = Phi^2 / (2 mu0 pi r_p^2) (Maxwell pull on the plunger face).
    Tolerance 25 %, meaningful while g is small against r_p and the iron is unsaturated: fringing at
    the working gap, leakage from the stop and top plate to the plunger side, and the iron MMF are
    left out."""
    probs = solenoid_checks(frame_or=frame_or, frame_h=frame_h, shell_t=shell_t, plate_t=plate_t, hole_r=hole_r,
                            plunger_r=plunger_r, plunger_len=plunger_len, stop_len=stop_len, gap=gap, coil_ri=coil_ri,
                            coil_clearance=coil_clearance)
    if probs:
        raise GeometryError("; ".join(m for m, _ in probs), probs[0][1])
    link.call("newdocument", 0)
    link.call("mi_probdef", 0, "millimeters", "axi", precision, 0, 30)
    link.call("mi_getmaterial", "Air")
    link.call("mi_getmaterial", "Copper")
    steel_name = _material(link, steel)
    link.call("mi_addcircprop", "coil", current, 1)
    z_s = frame_h - plate_t - stop_len
    z_t = z_s - gap
    z_b = z_t - plunger_len
    ri_shell = frame_or - shell_t
    sk = _Sketch(link)
    sk.poly([(hole_r, 0), (frame_or, 0), (frame_or, frame_h), (0, frame_h), (0, z_s), (plunger_r, z_s),
             (plunger_r, frame_h - plate_t), (ri_shell, frame_h - plate_t), (ri_shell, plate_t), (hole_r, plate_t)])
    sk.poly([(0, z_b), (plunger_r, z_b), (plunger_r, z_t), (0, z_t)])
    c_ro = ri_shell - coil_clearance
    c_z1, c_z2 = plate_t + coil_clearance, frame_h - plate_t - coil_clearance
    sk.rect(coil_ri, c_z1, c_ro, c_z2)
    zlo, zhi = z_b, frame_h
    size = max(frame_or, zhi - zlo)
    R = abc_radius or 3.0 * size
    zc = (zlo + zhi) / 2
    link.call("mi_makeABC", 7, R, 0, zc, 0)
    sk.seg((0, zc - R), (0, z_b))
    sk.seg((0, z_t), (0, z_s))
    sk.seg((0, frame_h), (0, zc + R))
    _label(link, plunger_r / 2, (z_b + z_t) / 2, steel_name, group=1, meshsize=mesh_iron)
    _label(link, frame_or - shell_t / 2, frame_h / 2, steel_name, group=2, meshsize=mesh_iron)
    _label(link, (coil_ri + c_ro) / 2, (c_z1 + c_z2) / 2, "Copper", "coil", group=3, turns=turns, meshsize=mesh_coil)
    _label(link, frame_or + 0.25 * (R - frame_or), zc, "Air")     # one air region: inside reaches out via the hole
    for a, b in (((0, z_t), (plunger_r, z_t)), ((0, z_s), (plunger_r, z_s)), ((plunger_r, z_b), (plunger_r, z_t)),
                 ((hole_r, 0), (hole_r, plate_t))):
        _seg_mesh(link, a, b, mesh_gap)
    _set_group_rect(link, -1e-3, z_b - 1e-3, plunger_r + 1e-3, z_t + 1e-3, 1)
    _save(link, path)

    # ---- analytic reference
    rp = plunger_r * 1e-3
    a_p = math.pi * rp * rp
    r_g = gap * 1e-3 / (MU0 * a_p)
    r_s = math.log(hole_r / plunger_r) / (2 * math.pi * MU0 * plate_t * 1e-3)
    phi = turns * current / (r_g + r_s)
    b = phi / a_p
    f = phi * phi / (2 * MU0 * a_p)
    j = turns * current / ((c_ro - coil_ri) * (c_z2 - c_z1))
    return {"kind": "solenoid", "path": str(path), "units": "millimeters", "problem": "axisymmetric",
            "groups": {"plunger": 1, "frame": 2, "coil": 3}, "circuits": ["coil"], "turns": turns, "current": current,
            "gap_mm": gap, "steel": steel_name, "J_A_per_mm2": j,
            # motion: what moves and the default force-vs-position sweep (9 steps closing 80 % of the gap)
            "motion": {"groups": [1], "close_gap": [0.0, 1.0], "direction": [0.0, 1.0], "step": 0.1 * gap,
                       "steps": 9},
            "probe_gap_point": [plunger_r / 2, (z_t + z_s) / 2],
            "z_mm": {"plunger_bottom": z_b, "plunger_top": z_t, "stop_face": z_s, "frame_top": frame_h},
            "estimate": {"gap_B_T": b, "flux_Wb": phi, "force_N": f, "gap_reluctance": r_g, "sleeve_reluctance": r_s,
                         "tolerance": {"force_N": 0.25, "gap_B_T": 0.12},
                         "notes": ("magnetic circuit with ideal iron: working gap + radial sleeve gap in series, "
                                   "Maxwell pull B^2 A / (2 mu0) on the plunger face; fringing at the working gap, "
                                   "leakage to the plunger side and the iron MMF ignored: 25 % on the force while g << "
                                   "r_p and the steel is unsaturated; gap_B_T 12 %, because the force goes as B^2 "
                                   "(1.12^2 = 1.25)")}}
