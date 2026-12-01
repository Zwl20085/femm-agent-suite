"""Preview geometry of a FEMM model as JSON for the Studio page (pure: femfile + numpy).

The .fem drawing is turned into a planar graph (nodes, segments, arcs sampled to polylines), its
bounded faces are traced (half-edge walk), and every block label is put in the smallest face that
contains it, so the page can fill each region by material class. Nothing here talks to FEMM.
"""
from __future__ import annotations

import math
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


def _r(v: float) -> float:
    return round(float(v), 5)


def planar_graph(model: femfile.FemmFile, arc_step_deg: float = 3.0) -> tuple[list[tuple[float, float]], set]:
    """Vertices (model nodes first, then interior arc samples) and undirected edges {(i, j), i < j}."""
    verts = [(float(x), float(y)) for x, y in model.points()]
    edges: set[tuple[int, int]] = set()

    def add(a: int, b: int) -> None:
        if a != b:
            edges.add((a, b) if a < b else (b, a))

    n = len(verts)
    for r in model.geometry.get("NumSegments", []):
        try:
            a, b = int(r[0]), int(r[1])
        except (ValueError, IndexError):
            continue
        if 0 <= a < n and 0 <= b < n:
            add(a, b)
    for r in model.geometry.get("NumArcSegments", []):
        try:
            a, b, ang = int(r[0]), int(r[1]), float(r[2])
        except (ValueError, IndexError):
            continue
        if not (0 <= a < n and 0 <= b < n):
            continue
        k = max(2, int(math.ceil(abs(ang) / max(arc_step_deg, 0.1))))
        samples = femfile._arc_samples(verts[a], verts[b], ang, k)
        chain = [a]
        for p in samples[1:-1]:
            verts.append((float(p[0]), float(p[1])))
            chain.append(len(verts) - 1)
        chain.append(b)
        for u, v in zip(chain, chain[1:]):
            add(u, v)
    return verts, edges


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

    from ..animation import model_edges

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
        labels.append(d)
    verts, edges = planar_graph(model, arc_step_deg)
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
                          "turns": lab["turns"] if lab else None})
    bdry = [{"pts": [[_r(x), _r(y)] for x, y in e["pts"]], "boundary": e["boundary"]}
            for e in model_edges(model, arc_step_deg) if e["boundary"]]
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
