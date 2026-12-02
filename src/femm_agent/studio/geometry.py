"""Preview geometry of a FEMM model as JSON for the Studio page (pure: femfile + numpy).

The .fem drawing is turned into a planar graph (nodes, segments, arcs sampled to polylines), its
bounded faces are traced (half-edge walk), and every block label is put in the smallest face that
contains it, so the page can fill each region by material class. Nothing here talks to FEMM.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .. import femfile
from ..diagnostics import is_abc_shell

STEEL_MU = 50.0
CLASSES = ("steel", "magnet", "copper", "air", "nomesh", "unassigned")


def material_class(mat: dict | None, name: str | None, circuit: str | None = None) -> str:
    """steel | magnet | copper | air | nomesh | unassigned, from the material properties (not names)."""
    if name is None:
        return "unassigned"
    if name == "<No Mesh>":
        return "nomesh"
    if is_abc_shell(name) or mat is None:
        return "air" if mat is not None or is_abc_shell(name) else "unassigned"
    if float(mat.get("H_c") or 0) > 0:
        return "magnet"
    if mat.get("BHPoints_data") or float(mat.get("Mu_x") or 1) >= STEEL_MU:
        return "steel"
    if circuit or float(mat.get("Sigma") or 0) >= 1.0:       # MS/m: copper, aluminium
        return "copper"
    return "air"


# |cos| of the angle between magnetisation and radius above which a magnet counts as outward / inward
POLARITY_COS = 0.35
_THETA = re.compile(r"^\s*theta\s*(?:([+-])\s*([0-9]+(?:\.[0-9]*)?))?\s*$", re.IGNORECASE)


def magnet_direction(magdir: Any, formula: Any, x: float, y: float) -> float | None:
    """Magnetisation angle (deg) at the label: the number, or a FEMM formula of the form ``theta``,
    ``theta + c`` / ``theta - c`` evaluated at the label's polar angle; None for other formulas."""
    if isinstance(formula, str) and formula.strip():
        m = _THETA.match(formula)
        if not m:
            return None
        c = float(m.group(2) or 0.0) * (-1.0 if m.group(1) == "-" else 1.0)
        return math.degrees(math.atan2(y, x)) + c
    try:
        return float(magdir)
    except (TypeError, ValueError):
        return None


def magnet_polarity(x: float, y: float, direction_deg: float | None, axisymmetric: bool = False) -> str:
    """'out' | 'in' | 'side' from the magnetisation direction relative to the radius at the label.

    Planar models: the radius from the origin (the machine centre in every template), so for a V or
    any other non-radial magnet the radial component decides: cos(magdir - polar angle) > 0.35 is
    'out' (points away from the centre), < -0.35 'in', in between (within about 70 deg of the tangent)
    'side'. Axisymmetric models: the same test against +r (the x axis). Unknown direction: 'side'."""
    if direction_deg is None:
        return "side"
    ref = 0.0 if axisymmetric else math.atan2(y, x)
    if not axisymmetric and math.hypot(x, y) < 1e-12:
        return "side"
    c = math.cos(math.radians(direction_deg) - ref)
    return "out" if c > POLARITY_COS else ("in" if c < -POLARITY_COS else "side")


def _r(v: float) -> float:
    return round(float(v), 5)


def _bname(names: list, v: Any) -> str | None:
    try:
        i = int(v)
    except (TypeError, ValueError):
        return None
    return names[i - 1] if 0 < i <= len(names) else None


def primitives(model: femfile.FemmFile) -> list[dict[str, Any]]:
    """Every segment and arc of the model once: ``{"a", "b", "angle" (0 for a segment), "boundary"}``
    (node indices into ``model.points()``; rows with bad indices are skipped)."""
    n = len(model.points())
    names = [b.get("BdryName") for b in model.boundaries()]
    out: list[dict[str, Any]] = []
    for r in model.geometry.get("NumSegments", []):
        try:
            a, b = int(r[0]), int(r[1])
        except (ValueError, IndexError):
            continue
        if 0 <= a < n and 0 <= b < n:
            out.append({"a": a, "b": b, "angle": 0.0, "boundary": _bname(names, r[3]) if len(r) > 3 else None})
    for r in model.geometry.get("NumArcSegments", []):
        try:
            a, b, ang = int(r[0]), int(r[1]), float(r[2])
        except (ValueError, IndexError):
            continue
        if 0 <= a < n and 0 <= b < n:
            out.append({"a": a, "b": b, "angle": ang, "boundary": _bname(names, r[4]) if len(r) > 4 else None})
    return out


def _tolerance(verts: list[tuple[float, float]]) -> float:
    """Distance under which a node counts as lying on an edge: 1e-7 of the drawing's extent."""
    if not verts:
        return 1e-9
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    return max(max(xs) - min(xs), max(ys) - min(ys), 1e-6) * 1e-7


class _NodeIndex:
    """Lookup structures over the model nodes so that finding the nodes on an edge costs about the number
    of nodes near it, not all of them: nodes sorted by x (segments take an x window), and per circle the
    nodes within a loose tolerance of it sorted by polar angle (arcs take an angle window). The exact
    tests of :func:`_on_segment` / :func:`_on_arc` then run on those few candidates, so the result is the
    one of the former all-node search (tests/test_geometry_scaling.py compares them)."""

    def __init__(self, P, tol: float):
        import numpy as np

        self.P = P
        self.tol = tol
        self.order = np.argsort(P[:, 0], kind="stable")
        self.xs = P[self.order, 0]
        self.circles: dict[tuple[int, int, int], tuple[Any, Any]] = {}

    def x_window(self, lo: float, hi: float):
        import numpy as np

        i0 = int(np.searchsorted(self.xs, lo, side="left"))
        i1 = int(np.searchsorted(self.xs, hi, side="right"))
        return np.sort(self.order[i0:i1])

    def on_circle(self, cx: float, cy: float, r: float):
        """(node indices, their polar angles in degrees ascending) within 4 x tol of the circle, cached per
        circle. The key is quantised to tol, so two arcs sharing a key differ by less than tol in cx, cy
        and r (at most 2.5 tol in distance), and every node within tol of either arc is inside the 4 x tol
        band; arcs of one circle whose centres round differently just get their own entry."""
        import numpy as np

        q = max(self.tol, 1e-300)
        key = (round(cx / q), round(cy / q), round(r / q))
        hit = self.circles.get(key)
        if hit is None:
            P = self.P
            dist = np.hypot(P[:, 0] - cx, P[:, 1] - cy)
            idx = np.nonzero(np.abs(dist - r) <= 4.0 * self.tol + 1e-12 * r)[0]
            th = np.degrees(np.arctan2(P[idx, 1] - cy, P[idx, 0] - cx))
            o = np.argsort(th, kind="stable")
            hit = self.circles[key] = (idx[o], th[o])
        return hit


def _on_segment(P, a: int, b: int, tol: float, index: _NodeIndex | None = None) -> list[tuple[float, int]]:
    """Nodes strictly inside segment a-b (T-junctions), as (fraction along a->b, node index)."""
    import numpy as np

    pa, pb = P[a], P[b]
    d = pb - pa
    L2 = float(d @ d)
    if L2 == 0.0:
        return []
    lo, hi = np.minimum(pa, pb) - tol, np.maximum(pa, pb) + tol
    pool = index.x_window(lo[0], hi[0]) if index is not None else np.arange(len(P))
    Q = P[pool]
    cand = pool[np.nonzero((Q[:, 0] >= lo[0]) & (Q[:, 0] <= hi[0]) & (Q[:, 1] >= lo[1]) & (Q[:, 1] <= hi[1]))[0]]
    out = []
    L = math.sqrt(L2)
    for i in cand:
        if i == a or i == b:
            continue
        w = P[i] - pa
        t = float(w @ d) / L2
        dist = abs(float(w[0] * d[1] - w[1] * d[0])) / L
        if dist <= tol and tol / L < t < 1.0 - tol / L:
            out.append((t, int(i)))
    return sorted(out)


def _on_arc(P, a: int, b: int, ang: float, tol: float,
            index: _NodeIndex | None = None) -> tuple[tuple[float, float, float], list[tuple[float, int]]]:
    """Centre/radius of the arc and the nodes strictly inside it, as (swept angle in degrees from a, node)."""
    import numpy as np

    cx, cy, r = femfile.arc_center(P[a], P[b], ang)
    r = abs(r)
    if not (math.isfinite(cx) and math.isfinite(cy) and r > 0):
        return (cx, cy, r), []
    a0 = math.atan2(P[a][1] - cy, P[a][0] - cx)
    sweep = abs(ang)
    sgn = 1.0 if ang >= 0 else -1.0
    eps = math.degrees(tol / r)
    if index is None:
        pool = np.arange(len(P))
    else:
        # nodes near this circle whose polar angle lies in the arc's span (plus a margin), wrap-around aware
        idx, th = index.on_circle(cx, cy, r)
        start = math.degrees(a0) if sgn > 0 else math.degrees(a0) - sweep
        margin = 4.0 * eps + 1e-9
        lo, hi = start - margin, start + sweep + margin
        sel = []
        for shift in (-360.0, 0.0, 360.0):
            i0 = int(np.searchsorted(th, lo + shift, side="left"))
            i1 = int(np.searchsorted(th, hi + shift, side="right"))
            if i1 > i0:
                sel.append(idx[i0:i1])
        pool = np.unique(np.concatenate(sel)) if sel else np.zeros(0, dtype=int)
    Q = P[pool]
    dist = np.hypot(Q[:, 0] - cx, Q[:, 1] - cy)
    cand = pool[np.nonzero(np.abs(dist - r) <= tol)[0]]
    out = []
    for i in cand:
        if i == a or i == b:
            continue
        phi = (sgn * math.degrees(math.atan2(P[i][1] - cy, P[i][0] - cx) - a0)) % 360.0
        if eps < phi < sweep - eps:
            out.append((phi, int(i)))
    return (cx, cy, r), sorted(out)


def planar_graph(model: femfile.FemmFile, arc_step_deg: float = 3.0,
                 prims: list[dict[str, Any]] | None = None) -> tuple[list[tuple[float, float]], set]:
    """Vertices (model nodes first, then interior arc samples) and undirected edges {(i, j), i < j}.

    A node lying inside a segment or an arc (a T-junction: another edge ends there) splits that edge,
    as FEMM's mesher does; without the split the half-edge walk would merge the regions on either side.
    The search for those nodes goes through a :class:`_NodeIndex` (x-sorted nodes, nodes per circle by
    angle), so it is near-linear in the number of nodes: 8000 co-circular nodes took 19 s with the
    former all-node search per edge."""
    import numpy as np

    verts = [(float(x), float(y)) for x, y in model.points()]
    edges: set[tuple[int, int]] = set()
    if prims is None:
        prims = primitives(model)
    P = np.asarray(verts, dtype=float).reshape(-1, 2)
    tol = _tolerance(verts)
    index = _NodeIndex(P, tol)

    def add(a: int, b: int) -> None:
        if a != b:
            edges.add((a, b) if a < b else (b, a))

    for e in prims:
        a, b, ang = e["a"], e["b"], e["angle"]
        if not ang:
            chain = [a] + [i for _, i in _on_segment(P, a, b, tol, index)] + [b]
            for u, v in zip(chain, chain[1:]):
                add(u, v)
            continue
        (cx, cy, r), inner = _on_arc(P, a, b, ang, tol, index)
        sgn = 1.0 if ang >= 0 else -1.0
        cuts = [(0.0, a)] + inner + [(abs(ang), b)]
        a0 = math.atan2(verts[a][1] - cy, verts[a][0] - cx)
        chain = [a]
        for (p0, _), (p1, j) in zip(cuts, cuts[1:]):
            k = max(1 if inner else 2, int(math.ceil((p1 - p0) / max(arc_step_deg, 0.1))))
            for s in range(1, k):
                th = a0 + sgn * math.radians(p0 + (p1 - p0) * s / k)
                verts.append((cx + r * math.cos(th), cy + r * math.sin(th)))
                chain.append(len(verts) - 1)
            chain.append(j)
        for u, v in zip(chain, chain[1:]):
            add(u, v)
    return verts, edges


def boundary_polylines(model: femfile.FemmFile, arc_step_deg: float = 3.0,
                       prims: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Polylines of the edges that carry a boundary condition: {"pts", "boundary"}."""
    pts = model.points()
    out = []
    for e in prims if prims is not None else primitives(model):
        if not e["boundary"]:
            continue
        a, b, ang = pts[e["a"]], pts[e["b"]], e["angle"]
        if ang:
            k = max(2, int(math.ceil(abs(ang) / max(arc_step_deg, 0.1))))
            poly = femfile._arc_samples(a, b, ang, k)
        else:
            poly = [a, b]
        out.append({"pts": [[_r(x), _r(y)] for x, y in poly], "boundary": e["boundary"]})
    return out


def faces(verts: list[tuple[float, float]], edges: set) -> list[dict[str, Any]]:
    """Bounded faces of the planar graph as CCW vertex-index loops with their area (half-edge walk:
    from u->v continue with the neighbour of v next clockwise from u). Outer faces of each
    connected component (negative area) are dropped."""
    adj: dict[int, list[int]] = {}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    pos: dict[int, dict[int, int]] = {}
    for v, nb in adj.items():
        x0, y0 = verts[v]
        nb.sort(key=lambda w: math.atan2(verts[w][1] - y0, verts[w][0] - x0))
        pos[v] = {w: i for i, w in enumerate(nb)}
    seen: set[tuple[int, int]] = set()
    out = []
    for a, b in edges:
        for start in ((a, b), (b, a)):
            if start in seen:
                continue
            loop = []
            u, v = start
            guard = 0
            while (u, v) not in seen and guard <= 4 * len(edges) + 4:
                seen.add((u, v))
                loop.append(u)
                nb = adj[v]
                w = nb[(pos[v][u] - 1) % len(nb)]
                u, v = v, w
                guard += 1
            if len(loop) < 3:
                continue
            area = 0.0
            for i, j in zip(loop, loop[1:] + loop[:1]):
                area += verts[i][0] * verts[j][1] - verts[j][0] * verts[i][1]
            area *= 0.5
            if area > 1e-12:
                out.append({"loop": loop, "area": area})
    return out


def _contains(poly, px, py):
    """Vectorised even-odd point-in-polygon test of points (px, py) against one polygon (k, 2)."""
    import numpy as np

    x, y = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    pxc, pyc = px[:, None], py[:, None]
    cross = (y > pyc) != (y2 > pyc)
    with np.errstate(divide="ignore", invalid="ignore"):
        xin = x + (pyc - y) * (x2 - x) / (y2 - y)
    return np.count_nonzero(cross & (pxc < xin), axis=1) % 2 == 1


def preview_geometry(model: femfile.FemmFile, arc_step_deg: float = 3.0) -> dict[str, Any]:
    """JSON for the page: ``faces`` (filled regions, largest first, each with the label/material/
    class/circuit it belongs to), ``boundaries`` (polylines of edges carrying a boundary condition),
    ``labels`` (every block label: x, y, material, class, circuit, turns, magdir, group), ``bbox``,
    ``units``, ``materials`` {name: class}, ``closed_outlines`` (bounded faces) and ``counts``."""
    import numpy as np

    mats = {m.get("BlockName"): m for m in model.materials()}
    labels = []
    for i, lab in enumerate(model.block_labels()):
        cls = material_class(mats.get(lab["material"]), lab["material"], lab.get("circuit"))
        d = {"index": i, "x": _r(lab["x"]), "y": _r(lab["y"]), "material": lab["material"], "class": cls,
             "group": lab.get("group", 0), "circuit": lab.get("circuit"), "turns": lab.get("turns")}
        if cls == "magnet":
            d["magdir"] = lab.get("magdir", 0.0)
            if "magdir_formula" in lab:
                d["magdir_formula"] = lab["magdir_formula"]
            direction = magnet_direction(d["magdir"], lab.get("magdir_formula"), lab["x"], lab["y"])
            d["direction"] = None if direction is None else _r(direction)      # the arrow; None: formula not drawn
            d["polarity"] = magnet_polarity(lab["x"], lab["y"], direction, model.problem_type == "axisymmetric")
        labels.append(d)
    prims = primitives(model)                  # one walk over segments and arcs for faces and boundaries
    verts, edges = planar_graph(model, arc_step_deg, prims)
    fcs = faces(verts, edges)
    fcs.sort(key=lambda f: -f["area"])
    if labels and fcs:
        lx = np.array([lab["x"] for lab in labels], dtype=float)
        ly = np.array([lab["y"] for lab in labels], dtype=float)
        best = [None] * len(labels)
        for fi, f in enumerate(fcs):
            poly = np.array([verts[i] for i in f["loop"]], dtype=float)
            box = (poly[:, 0].min(), poly[:, 0].max(), poly[:, 1].min(), poly[:, 1].max())
            cand = np.nonzero((lx >= box[0]) & (lx <= box[1]) & (ly >= box[2]) & (ly <= box[3]))[0]
            if not len(cand):
                continue
            inside = _contains(poly, lx[cand], ly[cand])
            for li in cand[inside]:
                best[li] = fi            # faces go largest first, so the last hit is the smallest face
        owner: dict[int, int] = {}
        for li, fi in enumerate(best):
            if fi is not None and fi not in owner:
                owner[fi] = li
    else:
        owner = {}
    out_faces = []
    for fi, f in enumerate(fcs):
        li = owner.get(fi)
        lab = labels[li] if li is not None else None
        out_faces.append({"pts": [[_r(verts[i][0]), _r(verts[i][1])] for i in f["loop"]], "area": f["area"],
                          "label": li, "class": lab["class"] if lab else None,
                          "material": lab["material"] if lab else None, "circuit": lab["circuit"] if lab else None,
                          "turns": lab["turns"] if lab else None, "group": lab["group"] if lab else None,
                          "polarity": lab.get("polarity") if lab else None})
    bdry = boundary_polylines(model, arc_step_deg, prims)
    bb = model.bounding_box()
    used = {lab["material"] for lab in labels}
    return {
        "units": model.units, "problem_type": model.problem_type, "bbox": bb,
        "faces": out_faces, "boundaries": bdry, "labels": labels,
        "materials": {n: material_class(mats.get(n), n) for n in used if n},
        "closed_outlines": len(fcs),
        "counts": {"points": len(model.points()), "segments": len(model.geometry.get("NumSegments", [])),
                   "arcs": len(model.geometry.get("NumArcSegments", [])), "labels": len(labels),
                   "faces": len(fcs), "unlabelled_faces": sum(1 for f in out_faces if f["label"] is None)},
        "circuits": [c.get("CircuitName") for c in model.circuits() if c.get("CircuitName")],
    }
