"""Pre-solve estimate of the number of mesh elements a template will produce (pure, no FEMM).

The template's builder is run against a recorder that keeps the geometry it draws (nodes, segments,
arcs, block labels with their mesh size, ``mi_makeABC`` shells, smart mesh on or off). The drawing
is split into faces with the Studio's planar-graph code, and each labelled face of area A,
perimeter P (holes included) and mesh size h counts

    A / (C_AREA h^2)  +  K_PERIM P / h  +  K_THIN sum ds (1/w - 1/h)

The last term is summed over the face's boundary where its local width w (the distance across the
face, corners excluded) is below h: a thin air gap forces elements of size w along its whole length
and grades the neighbouring regions down to it, which the area term cannot see. An automesh label's
size (smart mesh on) is the bounding-box diagonal of the drawn nodes / AUTO_DIVISOR; with smart mesh
off an automesh face counts only its perimeter term. An open-boundary shell from ``mi_makeABC`` counts
SHELL_ELEMENTS per degree of its circle (measured: 720 per shell of a full circle). ``<No Mesh>``
regions count zero.

The constants were fitted to FEMM 5 (build 06Oct2026) element counts of the template defaults and of
extreme parameters; estimate vs actual is in ``docs/femm5-facts.md`` ("Mesh size estimate"). The
estimate tells a 20k-element model from a 500k one; it does not predict FEMM's mesher.
"""
from __future__ import annotations

import math
from typing import Any

# fitted constants (see the module docstring)
C_AREA = 0.43            # element area / h^2 in the bulk (an equilateral triangle of side h: 0.433)
K_PERIM = 2.0            # elements per mesh size of perimeter (small regions, boundary layers)
K_THIN = 4.0             # elements per unit of ds x (1/w - 1/h) where a face is narrower than h
AUTO_DIVISOR = 70.0      # automesh element size (smart mesh on) = node bounding-box diagonal / this
SHELL_ELEMENTS = 2.0     # elements per degree of an mi_makeABC shell circle
ARC_STEP_DEG = 1.0       # arc sampling for the face outlines (sagitta well below the narrowest gaps)

LARGE_MESH = 200_000     # warn above this many estimated elements (templates.mesh_check)
SPREAD = 1.85            # measured: estimate / FEMM's count within [1 / SPREAD, SPREAD] on the fitted cases

_NO_MESH = "<No Mesh>"


class _Recorder:
    """A stand-in FemmLink that records the geometry a template builder draws."""

    def __init__(self) -> None:
        self.nodes: list[tuple[float, float]] = []
        self._index: dict[tuple[int, int], int] = {}
        self.segs: list[tuple[int, int]] = []
        self.arcs: list[list[float]] = []                 # [a, b, angle, maxseg]
        self.labels: list[dict[str, Any]] = []
        self.sel_labels: set[int] = set()
        self.axi = False
        self.smartmesh = True                              # FEMM 5's default (measured)

    # ---------------------------------------------------------------- nodes
    @staticmethod
    def _key(x: float, y: float) -> tuple[int, int]:
        return (round(x * 1e6), round(y * 1e6))

    def _node(self, x: float, y: float) -> int:
        k = self._key(x, y)
        i = self._index.get(k)
        if i is None:
            i = len(self.nodes)
            self.nodes.append((float(x), float(y)))
            self._index[k] = i
        return i

    def _nearest(self, x: float, y: float) -> int:
        i = self._index.get(self._key(x, y))
        if i is not None:
            return i
        if not self.nodes:
            return self._node(x, y)
        return min(range(len(self.nodes)), key=lambda j: (self.nodes[j][0] - x) ** 2 + (self.nodes[j][1] - y) ** 2)

    # ---------------------------------------------------------------- FEMM calls
    def call(self, name: str, *a: Any, **_kw: Any) -> Any:
        f = getattr(self, "_" + name, None)
        if f is not None:
            f(*a)
        return ""

    def _mi_probdef(self, _freq=0, _units="", ptype="planar", *_):
        self.axi = str(ptype).startswith("axi")

    def _mi_smartmesh(self, on=1, *_):
        self.smartmesh = bool(int(on))

    def _mi_addnode(self, x, y, *_):
        self._node(float(x), float(y))

    def _mi_addsegment(self, x1, y1, x2, y2, *_):
        a, b = self._nearest(float(x1), float(y1)), self._nearest(float(x2), float(y2))
        if a != b:
            self.segs.append((a, b))

    def _mi_addarc(self, x1, y1, x2, y2, angle, maxseg=1.0, *_):
        a, b = self._nearest(float(x1), float(y1)), self._nearest(float(x2), float(y2))
        if a != b:
            self.arcs.append([a, b, float(angle), float(maxseg) if maxseg else 1.0])

    def _mi_drawline(self, x1, y1, x2, y2, *_):
        self._node(float(x1), float(y1))
        self._node(float(x2), float(y2))
        self._mi_addsegment(x1, y1, x2, y2)

    def _mi_drawrectangle(self, x1, y1, x2, y2, *_):
        pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        for x, y in pts:
            self._node(float(x), float(y))
        for (xa, ya), (xb, yb) in zip(pts, pts[1:] + pts[:1]):
            self._mi_addsegment(xa, ya, xb, yb)

    def _mi_addblocklabel(self, x, y, *_):
        self.labels.append({"x": float(x), "y": float(y), "material": None, "automesh": 1, "meshsize": 0.0,
                            "shell": False})

    def _mi_selectlabel(self, x, y, *_):
        if self.labels:
            self.sel_labels.add(min(range(len(self.labels)),
                                    key=lambda j: (self.labels[j]["x"] - x) ** 2 + (self.labels[j]["y"] - y) ** 2))

    def _mi_setblockprop(self, material, automesh=1, meshsize=0.0, *_):
        for i in self.sel_labels:
            self.labels[i].update(material=material, automesh=int(automesh), meshsize=float(meshsize or 0.0))

    def _mi_clearselected(self, *_):
        self.sel_labels.clear()

    def _mi_makeABC(self, n=7, R=None, x=0.0, y=0.0, *_):
        # measured on build 06Oct2026 (planar): circles at R + k x 0.1 R / n (k = 0..n), each two
        # 180-degree arcs with a 1-degree maximum segment, one automesh label per shell; axisymmetric
        # models get the right half of each circle (the shells are counted by SHELL_ELEMENTS)
        n, R, x, y = int(n), float(R), float(x), float(y)
        prev = None
        for k in range(n + 1):
            r = R * (1 + 0.1 * k / n)
            if self.axi:
                a, b = self._node(x, y - r), self._node(x, y + r)
                self.arcs.append([a, b, 180.0, 1.0])
                if prev is not None:
                    self.segs += [(prev[0], a), (prev[1], b)]
                else:
                    self.segs.append((a, b))
                prev = (a, b)
            else:
                a, b = self._node(x + r, y), self._node(x - r, y)
                self.arcs.append([a, b, 180.0, 1.0])
                self.arcs.append([b, a, 180.0, 1.0])
            if k:
                rm = R * (1 + 0.1 * (k - 0.5) / n)
                lx, ly = (x + rm, y) if self.axi else (x, y + rm)
                self.labels.append({"x": lx, "y": ly, "material": f"u{k}", "automesh": 1, "meshsize": 0.0,
                                    "shell": True})


class _Model:
    """The two things studio.geometry.planar_graph reads from a FemmFile."""

    def __init__(self, rec: _Recorder):
        self._pts = rec.nodes
        self.geometry = {"NumSegments": [[a, b, -1, 0, 0, 0] for a, b in rec.segs],
                         "NumArcSegments": [[a, b, ang, m, 0, 0, 0, 0] for a, b, ang, m in rec.arcs]}

    def points(self):
        return self._pts

    def boundaries(self):
        return []


def _components(n: int, edges) -> list[int]:
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return [find(i) for i in range(n)]


def _loops(verts, edges) -> list[dict[str, Any]]:
    """Every loop of the half-edge walk (as in studio.geometry.faces) with its signed area and
    perimeter; the negative ones are the outer boundaries of connected components."""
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
            area = per = 0.0
            for i, j in zip(loop, loop[1:] + loop[:1]):
                area += verts[i][0] * verts[j][1] - verts[j][0] * verts[i][1]
                per += math.hypot(verts[j][0] - verts[i][0], verts[j][1] - verts[i][1])
            out.append({"loop": loop, "area": 0.5 * area, "perimeter": per})
    return out


def region_terms(rec: _Recorder) -> dict[str, Any]:
    """Per labelled face: area, perimeter, mesh size and the thin-boundary sum (no constants applied
    except AUTO_DIVISOR): {regions: [...], auto_mesh_size, smartmesh}."""
    import numpy as np

    from .studio import geometry

    xs = [v[0] for v in rec.nodes] or [0.0]
    ys = [v[1] for v in rec.nodes] or [0.0]
    auto = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) / AUTO_DIVISOR
    verts, edges = geometry.planar_graph(_Model(rec), arc_step_deg=ARC_STEP_DEG)
    out: dict[str, Any] = {"regions": [], "auto_mesh_size": auto, "smartmesh": rec.smartmesh, "axi": rec.axi}
    if not edges:
        return out
    comp = _components(len(verts), edges)
    loops = _loops(verts, edges)
    pos = [lp for lp in loops if lp["area"] > 1e-12]
    neg = [lp for lp in loops if lp["area"] < -1e-12]
    polys = [np.array([verts[i] for i in lp["loop"]], dtype=float) for lp in pos]
    boxes = [(P[:, 0].min(), P[:, 0].max(), P[:, 1].min(), P[:, 1].max()) for P in polys]
    order = sorted(range(len(pos)), key=lambda k: pos[k]["area"])          # smallest first

    def smallest_containing(x: float, y: float, skip_comp: int | None = None) -> int | None:
        for k in order:
            if skip_comp is not None and comp[pos[k]["loop"][0]] == skip_comp:
                continue
            b = boxes[k]
            if not (b[0] <= x <= b[1] and b[2] <= y <= b[3]):
                continue
            if geometry._contains(polys[k], np.array([x]), np.array([y]))[0]:
                return k
        return None

    holes: dict[int, list[dict]] = {}
    for h in neg:                                   # a component inside a face is a hole of that face
        v0 = h["loop"][0]
        k = smallest_containing(verts[v0][0], verts[v0][1], skip_comp=comp[v0])
        if k is not None:
            holes.setdefault(k, []).append(h)
    owner: dict[int, int] = {}
    for li, lab in enumerate(rec.labels):
        k = smallest_containing(lab["x"], lab["y"])
        if k is not None and k not in owner:
            owner[k] = li
    for k, li in owner.items():
        lab = rec.labels[li]
        if lab["material"] == _NO_MESH:
            continue
        hs = holes.get(k, [])
        area = pos[k]["area"] + sum(h["area"] for h in hs)
        if area <= 0:
            continue
        auto_label = bool(lab["automesh"]) or lab["meshsize"] <= 0
        h_set = auto if auto_label else lab["meshsize"]
        reg = {"material": lab["material"], "x": lab["x"], "y": lab["y"], "area": area,
               "perimeter": pos[k]["perimeter"] + sum(h["perimeter"] for h in hs), "mesh_size": h_set,
               "automesh": auto_label, "shell": bool(lab.get("shell")), "thin": 0.0, "narrowest": None}
        if not reg["shell"] and not (auto_label and not rec.smartmesh):
            reg["thin"], reg["narrowest"] = _thin_sum(verts, [pos[k]["loop"]] + [h["loop"] for h in hs], h_set)
        out["regions"].append(reg)
    return out


def region_elements(reg: dict[str, Any], smartmesh: bool = True, axi: bool = False) -> float:
    """Estimated elements of one region from :func:`region_terms` with the fitted constants."""
    if reg["shell"]:
        return SHELL_ELEMENTS * (180.0 if axi else 360.0)
    h = reg["mesh_size"]
    if reg["automesh"] and not smartmesh:
        # FEMM meshes it as coarse as its boundary allows (an automesh square: 2 elements); no template does this
        return K_PERIM * reg["perimeter"] / max(h, 1e-12)
    return reg["area"] / (C_AREA * h * h) + K_PERIM * reg["perimeter"] / h + K_THIN * reg["thin"]


def _thin_sum(verts, loops, h: float) -> tuple[float, float | None]:
    """Sum of ds x (1/w - 1/h) over the boundary of a face where its local width w is below the mesh
    size h, and the smallest such w. w at a boundary vertex is its distance to the face's boundary
    edges that are more than h away from it along the same loop (so a corner is not a narrow place)."""
    import numpy as np

    A, B, LOOP, S, PER = [], [], [], [], []
    for li, loop in enumerate(loops):
        P = np.array([verts[i] for i in loop], dtype=float)
        Q = np.roll(P, -1, axis=0)
        seg = np.hypot(*(Q - P).T)
        A.append(P)
        B.append(Q)
        LOOP.append(np.full(len(P), li))
        S.append(np.concatenate([[0.0], np.cumsum(seg)[:-1]]))
        PER.append(np.full(len(P), seg.sum()))
    A = np.concatenate(A)
    B = np.concatenate(B)
    LOOP = np.concatenate(LOOP)
    S = np.concatenate(S)
    PER = np.concatenate(PER)
    D = B - A
    seglen = np.hypot(*D.T)
    prev = np.empty_like(seglen)                     # length of the edge ending at each vertex
    for li in range(len(loops)):
        idx = np.nonzero(LOOP == li)[0]
        prev[idx] = np.roll(seglen[idx], 1)
    ds = 0.5 * (seglen + prev)
    L2 = np.maximum(seglen * seglen, 1e-300)
    lo, hi = np.minimum(A, B) - h, np.maximum(A, B) + h
    thin = 0.0
    w_min = None
    chunk = max(1, 2_000_000 // max(len(A), 1))
    for i0 in range(0, len(A), chunk):
        P = A[i0:i0 + chunk]
        near = ((P[:, None, 0] >= lo[None, :, 0]) & (P[:, None, 0] <= hi[None, :, 0])
                & (P[:, None, 1] >= lo[None, :, 1]) & (P[:, None, 1] <= hi[None, :, 1]))
        r, c = np.nonzero(near)
        if not len(r):
            continue
        gi = r + i0
        same = LOOP[gi] == LOOP[c]
        per = PER[c]
        da = np.abs(S[gi] - S[c])
        db = np.abs(S[gi] - (S[c] + seglen[c]))
        along = np.minimum(np.minimum(da, per - da), np.minimum(db, per - db))
        keep = ~(same & (along < h))
        r, c = r[keep], c[keep]
        if not len(r):
            continue
        W = P[r] - A[c]
        t = np.clip((W * D[c]).sum(axis=1) / L2[c], 0.0, 1.0)
        dist = np.hypot(*(W - t[:, None] * D[c]).T)
        w = np.full(len(P), np.inf)
        np.minimum.at(w, r, dist)
        m = w < h
        if m.any():
            wm = np.maximum(w[m], 1e-9)
            thin += float((ds[i0:i0 + chunk][m] * (1.0 / wm - 1.0 / h)).sum())
            w_min = float(wm.min()) if w_min is None else min(w_min, float(wm.min()))
    return thin, w_min


def estimate(name: str, params: dict | None = None) -> dict[str, Any]:
    """Estimated element count of template ``name`` with ``params`` (validated first): {elements,
    threshold, large (elements above it), regions: the five largest contributors {material, x, y,
    mesh_size, narrowest, elements}}."""
    from . import templates

    full = templates.validate(name, params)
    rec = _Recorder()
    templates._get(name).builder(rec, "estimate.fem", **full)
    terms = region_terms(rec)
    regs = []
    for r in terms["regions"]:
        regs.append({"material": r["material"], "x": round(r["x"], 6), "y": round(r["y"], 6),
                     "mesh_size": round(r["mesh_size"], 6),
                     "narrowest": None if r["narrowest"] is None else round(r["narrowest"], 6),
                     "elements": int(round(region_elements(r, terms["smartmesh"], terms["axi"])))})
    total = sum(r["elements"] for r in regs)
    regs.sort(key=lambda r: -r["elements"])
    return {"elements": total, "threshold": LARGE_MESH, "large": total > LARGE_MESH, "regions": regs[:5]}
