"""The mock backend's synthetic machine: a real mesh, a field consistent with its own analytic
potential, and calculations that are deterministic and labelled synthetic."""
import math

import numpy as np
import pytest

from femm_agent.studio.backends import mock_model as mm
from femm_agent.studio.backends.base import BackendInputError
from femm_agent.studio.backends.mock import MockBackend, normal_b_jump

pytestmark = pytest.mark.unit


def _mesh(**kw):
    m = mm.machine(kw)
    return m, mm.build_mesh(m)


def test_mesh_is_a_valid_ccw_triangulation_of_the_annulus():
    m, mesh = _mesh()
    p, t = mesh.nodes, mesh.triangles
    assert 10_000 <= len(t) <= 40_000                               # near the 20 000 target
    area = 0.5 * ((p[t[:, 1], 0] - p[t[:, 0], 0]) * (p[t[:, 2], 1] - p[t[:, 0], 1])
                  - (p[t[:, 2], 0] - p[t[:, 0], 0]) * (p[t[:, 1], 1] - p[t[:, 0], 1]))
    assert area.min() > 0                                          # all counter-clockwise, none degenerate
    # the mesh covers the polygonal annulus with n_theta spokes exactly: sum = n/2 sin(2 pi / n) (R^2 - r^2)
    n = mesh.n_theta
    exact = 0.5 * n * math.sin(2 * math.pi / n) * (m.stator_or ** 2 - m.shaft_r ** 2)
    assert area.sum() == pytest.approx(exact, rel=1e-12)            # float64 summation of ~2e4 terms
    assert len(np.unique(t)) == len(p)                             # every node is used


def test_blocks_follow_the_drawing():
    m, mesh = _mesh(slots=12, poles=4)
    counts = np.bincount(mesh.block, minlength=len(mesh.blocks))
    mags = [b["index"] for b in mesh.blocks if b["class"] == "magnet"]
    slots = [b["index"] for b in mesh.blocks if b["class"] == "copper"]
    assert len(mags) == 4 and len(slots) == 12
    assert len({counts[i] for i in mags}) == 1 and counts[mags[0]] > 0     # equal magnets
    assert len({counts[i] for i in slots}) == 1 and counts[slots[0]] > 0   # equal slots
    # each slot's circuit follows the 60 deg phase belts: 4 slots per phase, half of them negative
    for ph in "ABC":
        mine = [b for b in mesh.blocks if b["circuit"] == ph]
        assert len(mine) == 4 and sorted(np.sign([b["turns"] for b in mine])) == [-1, -1, 1, 1]


def test_element_b_is_the_curl_of_a_and_converges_to_the_analytic_field():
    """|B_h - B(centroid)| per element below the interpolation bound sqrt(2) * M2 * h / sqrt(1 - |cos a|)
    (derived in mock_model's docstring terms: each edge-directional derivative of the linear interpolant
    equals the exact one somewhere on that edge, within M2 * h of the centroid; two edges at angle a
    give the gradient with the inverse of their direction matrix, whose norm is 1 / sqrt(1 - |cos a|))."""
    errs = []
    for n in (5000, 20000, 80000):
        m, mesh = _mesh(mesh_elements=n)
        a = mm.potential(m, mesh.nodes)
        bh = mm.element_b(mesh.nodes, mesh.triangles, a)
        pts = mesh.nodes[mesh.triangles] * 1e-3                      # (m, 3, 2) metres
        cent = mesh.nodes[mesh.triangles].mean(axis=1)
        err = np.hypot(*(bh - mm.flux_density(m, cent)).T)
        edges = np.stack([pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 1], pts[:, 0] - pts[:, 2]], 1)
        h = np.hypot(edges[..., 0], edges[..., 1]).max(axis=1)
        u = edges / np.hypot(edges[..., 0], edges[..., 1])[..., None]
        cos = np.stack([np.abs((u[:, 0] * u[:, 1]).sum(-1)), np.abs((u[:, 1] * u[:, 2]).sum(-1)),
                        np.abs((u[:, 2] * u[:, 0]).sum(-1))], 1).min(axis=1)
        bound = math.sqrt(2) * mm.hessian_bound(m) * h / np.sqrt(1 - cos)
        assert (err <= bound).all(), float((err / bound).max())
        errs.append(err.max())
    # first order: four times the elements halve h and the error (ratio 2 expected; 1.6 leaves room
    # for the mesh not scaling exactly with the target)
    assert errs[0] / errs[1] > 1.6 and errs[1] / errs[2] > 1.6


def test_normal_b_is_continuous_and_the_check_can_fail():
    m, mesh = _mesh(mesh_elements=3000)
    a = mm.potential(m, mesh.nodes)
    b = mm.element_b(mesh.nodes, mesh.triangles, a)
    assert normal_b_jump(mesh.nodes, mesh.triangles, b) < 1e-9 * np.abs(b).max()
    bad = b.copy()
    bad[100] += [0.1, 0.1]                                          # one wrong element breaks continuity
    assert normal_b_jump(mesh.nodes, mesh.triangles, bad) > 0.05


def test_analytic_field_peak_and_polarity():
    m = mm.machine({})
    r = np.linspace(m.shaft_r, m.stator_or, 400)
    th = np.linspace(0, 2 * math.pi, 721)
    R, T = np.meshgrid(r, th)
    pts = np.column_stack([(R * np.cos(T)).ravel(), (R * np.sin(T)).ravel()])
    bmag = np.hypot(*mm.flux_density(m, pts).T)
    assert bmag.max() == pytest.approx(m.B_peak, rel=2e-3)          # sampled grid vs the 20 001-point radial max
    # radial B at each magnet centre points the way the magnet is drawn (out, in, out, ...)
    geo = mm.page_geometry(m)
    for lab in [x for x in geo["labels"] if x["class"] == "magnet"]:
        b = mm.flux_density(m, np.array([[lab["x"], lab["y"]]]))[0]
        br = (b[0] * lab["x"] + b[1] * lab["y"]) / math.hypot(lab["x"], lab["y"])
        assert (br > 0) == (lab["polarity"] == "out")


def test_validation_names_the_field():
    with pytest.raises(mm.MachineError) as e:
        mm.validate({"poles": 5})
    assert e.value.field == "poles"
    with pytest.raises(mm.MachineError) as e:
        mm.validate({"stator_or": 50})
    assert e.value.field == "stator_or"
    with pytest.raises(BackendInputError) as e:
        MockBackend().validate("mock_spm", {"gap": "wide"})
    assert e.value.field == "gap"


def test_calculations_are_deterministic_and_synthetic(tmp_path):
    be = MockBackend(0, 0, 0)
    outs = []
    for k in range(2):
        d = tmp_path / str(k)
        d.mkdir()
        s = be.open_job(d, "mock_spm", mm.validate({"mesh_elements": 1000}), {})
        s.build()
        s.solve()
        events = []
        outs.append(s.run_calculation("back_emf", {"rpm": 1000.0, "steps": 36}, events.append))
        assert [e["step"] for e in events if not e.get("done")] == list(range(1, 37)) and events[-1]["done"]
    assert outs[0]["rows"] == outs[1]["rows"] and outs[0]["synthetic"] is True
    # the EMF summary is computed from the samples: harmonics 3 and 5 at 0.18 and 0.15 of the fundamental
    assert outs[0]["summary"]["thd_pct"] == pytest.approx(100 * math.hypot(0.18, 0.15), rel=1e-9)
