"""studio.geometry.planar_graph: near-linear T-junction splitting (review 10) with results identical to the
former all-pairs search on the fixtures and on generated drawings (offline)."""
import math
import time
from pathlib import Path

import numpy as np
import pytest

from femm_agent import femfile
from femm_agent.studio import geometry

FIX = Path(__file__).parent / "fixtures"


# ----------------------------------------------------------------------------- reference: the former code, verbatim

def _old_on_segment(P, a, b, tol):
    pa, pb = P[a], P[b]
    d = pb - pa
    L2 = float(d @ d)
    if L2 == 0.0:
        return []
    lo, hi = np.minimum(pa, pb) - tol, np.maximum(pa, pb) + tol
    cand = np.nonzero((P[:, 0] >= lo[0]) & (P[:, 0] <= hi[0]) & (P[:, 1] >= lo[1]) & (P[:, 1] <= hi[1]))[0]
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


def _old_on_arc(P, a, b, ang, tol):
    cx, cy, r = femfile.arc_center(P[a], P[b], ang)
    r = abs(r)
    if not (math.isfinite(cx) and math.isfinite(cy) and r > 0):
        return (cx, cy, r), []
    dist = np.hypot(P[:, 0] - cx, P[:, 1] - cy)
    cand = np.nonzero(np.abs(dist - r) <= tol)[0]
    a0 = math.atan2(P[a][1] - cy, P[a][0] - cx)
    sweep = abs(ang)
    sgn = 1.0 if ang >= 0 else -1.0
    eps = math.degrees(tol / r)
    out = []
    for i in cand:
        if i == a or i == b:
            continue
        phi = (sgn * math.degrees(math.atan2(P[i][1] - cy, P[i][0] - cx) - a0)) % 360.0
        if eps < phi < sweep - eps:
            out.append((phi, int(i)))
    return (cx, cy, r), sorted(out)


def _old_planar_graph(verts0, prims, arc_step_deg=3.0):
    verts = [(float(x), float(y)) for x, y in verts0]
    edges = set()
    P = np.asarray(verts, dtype=float).reshape(-1, 2)
    tol = geometry._tolerance(verts)

    def add(a, b):
        if a != b:
            edges.add((a, b) if a < b else (b, a))

    for e in prims:
        a, b, ang = e["a"], e["b"], e["angle"]
        if not ang:
            chain = [a] + [i for _, i in _old_on_segment(P, a, b, tol)] + [b]
            for u, v in zip(chain, chain[1:]):
                add(u, v)
            continue
        (cx, cy, r), inner = _old_on_arc(P, a, b, ang, tol)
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


class _Model:
    def __init__(self, pts):
        self._pts = pts

    def points(self):
        return self._pts


def _drawing(n, seed=0):
    """n nodes on one circle joined by n arcs (co-circular: every arc's circle holds all n nodes), a second
    circle with T-junctions (arcs spanning several nodes), a fan of segments with nodes lying on them."""
    rng = np.random.default_rng(seed)
    pts, prims = [], []
    for k in range(n):
        t = 2 * math.pi * k / n
        pts.append((50 * math.cos(t), 50 * math.sin(t)))
    for k in range(n):
        prims.append({"a": k, "b": (k + 1) % n, "angle": 360.0 / n})
    base = len(pts)
    m = 400
    for k in range(m):                       # circle r = 30 with every node, arcs over 4 node steps
        t = 2 * math.pi * k / m
        pts.append((30 * math.cos(t), 30 * math.sin(t)))
    for k in range(0, m, 4):
        prims.append({"a": base + k, "b": base + (k + 4) % m, "angle": 4 * 360.0 / m})
    base = len(pts)
    for k in range(200):                     # horizontal segments with 3 nodes on each
        y = -20 + 0.2 * k
        x0, x1 = -10.0, 10.0
        ids = [len(pts) + j for j in range(5)]
        for x in (x0, -5.0, 0.0, 5.0, x1):
            pts.append((x, y))
        prims.append({"a": ids[0], "b": ids[4], "angle": 0.0})
    pts += [tuple(p) for p in rng.uniform(-45, 45, (50, 2))]
    return pts, prims


@pytest.mark.parametrize("fixture", sorted(p.name for p in FIX.glob("*.fem")))
def test_same_graph_as_the_former_search_on_fixtures(fixture):
    m = femfile.parse_file(FIX / fixture)
    prims = geometry.primitives(m)
    old_v, old_e = _old_planar_graph(m.points(), prims)
    new_v, new_e = geometry.planar_graph(m, prims=prims)
    assert new_v == old_v and new_e == old_e


def test_same_graph_as_the_former_search_on_a_generated_drawing():
    pts, prims = _drawing(600)
    old_v, old_e = _old_planar_graph(pts, prims)
    new_v, new_e = geometry.planar_graph(_Model(pts), prims=prims)
    assert new_v == old_v and new_e == old_e


def test_8000_co_circular_nodes_split_in_a_couple_of_seconds():
    pts, prims = _drawing(8000)
    t0 = time.perf_counter()
    verts, edges = geometry.planar_graph(_Model(pts), prims=prims)
    dt = time.perf_counter() - t0
    assert dt < 3.0, dt                      # the all-pairs search took about 19 s here
    # each 8000-gon arc keeps its two ends (one sample vertex between them): degree 2 for every node; the
    # r = 30 arcs were split at every node they pass, so consecutive nodes there are joined directly
    deg = np.zeros(len(verts), dtype=int)
    for u, v in edges:
        deg[u] += 1
        deg[v] += 1
    assert (deg[:8000] == 2).all()
    assert all((8000 + k, 8000 + k + 1) in edges for k in range(399)) and (8000, 8399) in edges
