"""Faster paths must give the numbers of the code they replace: each test runs the old path (kept
here verbatim) and the new one on the same input and compares them bit for bit where the arithmetic
is the same, or to a stated bound where it is not."""
import math
import random
import time

import numpy as np

from femm_agent import ipc
from femm_agent import performance as pf
from femm_agent.experiments_core import Ops, _flat, as_complex, as_float


# ============================================================================= bulk reply parsing

def _old_real(text):
    return np.asarray([as_float(x) for x in _flat(ipc.parse_reply(text))])


def _old_complex(text):
    return np.asarray([as_complex(x) for x in _flat(ipc.parse_reply(text))])


def _tokens(n, seed=1):
    rng = random.Random(seed)
    out = []
    for k in range(n):
        r = rng.random()
        if r < 0.15:
            out.append(str(rng.randint(-10 ** 6, 10 ** 6)))                    # node / group indices
        elif r < 0.5:
            out.append(repr(rng.uniform(-1, 1) * 10 ** rng.randint(-12, 6)))  # Python repr (FEMM style)
        elif r < 0.7:
            out.append("%.17g" % rng.gauss(0, 1))
        elif r < 0.8:
            out.append("%.6e" % rng.uniform(-1e3, 1e3))
        else:
            out.append(rng.choice(["0", "-0", "+0", "-0.0", "0.0", "+1.5", "1e-300", "5e-324", "-2.2250738585072014e-308",
                                   "12345678901234567890", "-9007199254740993", "1E5", " 3.25", "7 ", "00012",
                                   "1.7976931348623157e308", "nan", "inf", "-inf"]))
    return out


def _same_bits(a, b):
    a, b = np.ascontiguousarray(a), np.ascontiguousarray(b)
    return a.shape == b.shape and a.dtype == b.dtype and np.array_equal(a.view(np.uint8), b.view(np.uint8))


def test_parse_real_array_bit_identical_to_old_path():
    for seed in range(5):
        toks = _tokens(20000, seed)
        for text in ("\t".join(toks), "\t".join(toks) + "\t"):
            new = ipc.parse_real_array(text)
            assert new is not None
            assert _same_bits(new, _old_real(text)), seed


def test_parse_real_array_single_values_and_signed_zero():
    for t in ("-0", "+0", "-00", "-0.0", "-0e5", "0", "3", "-7", "1.5", "nan", "-inf"):
        new, old = ipc.parse_real_array(t), _old_real(t)
        assert _same_bits(new, old), (t, new, old)
    assert math.copysign(1, ipc.parse_real_array("-0")[0]) == 1.0      # int 0 on the old path
    assert math.copysign(1, ipc.parse_real_array("-0.0")[0]) == -1.0


def test_parse_real_array_refuses_what_is_not_real():
    for text in ("1+I*2\t3", "0.5\tplanar", "I*2.5", "True", "1\t\t2", "x"):
        assert ipc.parse_real_array(text) is None, text
    assert ipc.parse_real_array("").size == 0 and ipc.parse_real_array("").dtype == float


def test_parse_number_list_equals_parse_reply():
    for seed in range(3):
        toks = _tokens(5000, seed)
        text = "\t".join(toks)
        new, old = ipc.parse_number_list(text), ipc.parse_reply(text)
        assert len(new) == len(old)
        for a, b in zip(new, old):
            assert type(a) is type(b), (a, b)
            assert (a == b) or (a != a and b != b)
            if isinstance(a, float) and a == 0:
                assert math.copysign(1, a) == math.copysign(1, b)
    assert ipc.parse_number_list("1+I*2\t3") is None
    assert ipc.parse_number_list("") == []


class _TextLink:
    """Answers bulk getters with canned reply text, through both the text and the parsed path."""

    def __init__(self, replies):
        self.replies = replies

    def call_text(self, name, *args, timeout=None):
        return self.replies[name]

    def call(self, name, *args, timeout=None):
        return ipc.parse_reply(self.replies[name])


class _CallOnlyLink(_TextLink):
    call_text = None


def _old_bulk(link):
    nodes = np.asarray([as_float(x) for x in _flat(link.call("mo_getallnodes"))]).reshape(-1, 2)
    el = np.asarray([as_float(x) for x in _flat(link.call("mo_getallelements"))]).reshape(-1, 7)
    b = np.asarray([as_complex(x) for x in _flat(link.call("mo_getallb"))]).reshape(-1, 2)
    return {"nodes": nodes, "tri": el[:, :3].astype(int) - 1, "centroid": el[:, 3:5], "area": el[:, 5],
            "group": el[:, 6].astype(int), "B": b.real, "B_complex": b}


def _mesh_replies(n_el=3000, complex_b=False, seed=3):
    rng = np.random.default_rng(seed)
    n_nodes = n_el // 2 + 2
    nodes = rng.uniform(-50, 50, (n_nodes, 2))
    el = np.column_stack([rng.integers(1, n_nodes + 1, (n_el, 3)), rng.uniform(-50, 50, (n_el, 2)),
                          rng.uniform(0, 2, n_el), rng.integers(0, 12, n_el)])
    fmt = lambda v: repr(int(v)) if float(v).is_integer() and abs(v) < 1e6 else repr(float(v))  # noqa: E731
    b = rng.normal(0, 0.8, (n_el, 2))
    if complex_b:
        bt = "\t".join(f"{x!r}+I*{y!r}" if k % 3 else repr(x) for k, (x, y) in
                       enumerate(zip(b.ravel().tolist(), rng.normal(0, 0.1, b.size).tolist())))
    else:
        bt = "\t".join(repr(float(v)) for v in b.ravel())
    return {"mo_getallnodes": "\t".join(repr(float(v)) for v in nodes.ravel()),
            "mo_getallelements": "\t".join(fmt(v) for v in el.ravel()), "mo_getallb": bt}


def test_ops_bulk_identical_to_old_path_real_and_complex():
    for complex_b in (False, True):
        replies = _mesh_replies(complex_b=complex_b)
        new = Ops(_TextLink(replies)).bulk()
        old = _old_bulk(_TextLink(replies))
        fallback = Ops(_CallOnlyLink(replies)).bulk()       # links without call_text (test doubles)
        for k in old:
            assert _same_bits(new[k], old[k]), (complex_b, k)
            assert _same_bits(fallback[k], old[k]), (complex_b, k)


def test_ops_real_array_takes_real_part_of_complex_reply():
    replies = {"mo_getallb": "1.5+I*2\t-3\t0.25-I*1e-3"}
    got = Ops(_TextLink(replies)).real_array("mo_getallb")
    assert _same_bits(got, np.asarray([as_complex(x).real for x in _flat(ipc.parse_reply(replies["mo_getallb"]))]))


def test_bulk_parse_on_mesh_sized_reply_is_identical():
    """The fast path on a 30 000-element reply gives the old path's arrays (bit for bit). Its speed-up
    (361 -> 56 ms on 50k elements) is measured, not asserted: wall-clock comparisons flake on CI."""
    replies = _mesh_replies(n_el=30000)
    link = _TextLink(replies)
    old = _old_bulk(link)
    new = Ops(link).bulk()
    for k in ("nodes", "tri", "B"):
        assert _same_bits(np.asarray(old[k], dtype=float), np.asarray(new[k], dtype=float)), k


def test_postproc_fetch_bulk_fast_path_gives_the_same_rows(tmp_path):
    from femm_agent.sessions import Session
    from femm_agent.tools import postproc

    for complex_b in (False, True):
        replies = _mesh_replies(n_el=500, complex_b=complex_b)
        fast = Session(name="f", link=_TextLink(replies), work_dir=tmp_path)
        slow = Session(name="s", link=_CallOnlyLink(replies), work_dir=tmp_path)
        for s in (fast, slow):
            s.physics = "magnetics"
        for key in ("nodes", "elements", "b"):
            a, b = postproc.fetch_bulk(fast, key), postproc.fetch_bulk(slow, key)
            assert a == b
            assert [type(v) for r in a[0] for v in r] == [type(v) for r in b[0] for v in r]   # ints stay ints


# ============================================================================= iron-loss FFT once

def test_harmonic_sums_with_shared_spectra_is_bit_identical():
    rng = np.random.default_rng(7)
    for n_el, steps in ((1, 24), (7, 36), (1001, 36), (5000, 24), (333, 30)):
        bx = rng.normal(0, 1, (n_el, steps))
        by = rng.normal(0, 1, (n_el, steps))
        vol = rng.uniform(1e-9, 1e-8, n_el)
        fill = rng.uniform(0.9, 1.0, n_el)
        fx_all, fy_all = np.fft.rfft(bx, axis=1), np.fft.rfft(by, axis=1)
        for sel in (rng.random(n_el) < 0.4, np.ones(n_el, bool), rng.random(n_el) < 0.05):
            if not sel.any():
                continue
            old = pf.harmonic_sums(bx[sel], by[sel], vol[sel], fill[sel])
            new = pf.harmonic_sums(bx[sel], by[sel], vol[sel], fill[sel], spectra=(fx_all[sel], fy_all[sel]))
            for k in ("H", "E", "X"):
                assert old[k] == new[k], (n_el, steps, k)
            assert _same_bits(old["per_order"], new["per_order"])
        # B1 per element: the old code ran its own rfft over all elements
        old_b1 = np.fft.rfft(bx, axis=1)[:, 1] * 2 / steps
        assert _same_bits(old_b1, fx_all[:, 1] * 2 / steps)


# ============================================================================= performance map

def _nonlinear_map(n=9, i_max=20.0, p=4):
    ids = np.linspace(-i_max, 0.0, n)
    iqs = np.linspace(0.0, i_max, n)
    Id, Iq = np.meshgrid(ids, iqs, indexing="ij")
    # saturating, cross-coupled flux linkage (smooth, integrable-ish)
    pd = 0.1 * np.tanh(1.0 + 0.04 * Id) / np.tanh(1.0) - 0.0004 * Iq ** 2 / (1 + 0.05 * Iq)
    pq = 0.006 * Iq / (1 + 0.04 * np.abs(Iq)) - 0.00005 * Id * Iq
    return pf.FluxMap(ids, iqs, pd, pq, p)


def _old_min_current_point(self, torque, w):
    """Verbatim copy of ``Drive.min_current_point`` at 585c618 (before the torque loci were hoisted), as a
    function of the drive: the reference must not call the code under test."""
    T = self.T
    if torque <= 0:
        j = np.zeros(len(self.idf), dtype=int)
        s = np.zeros(len(self.idf))
        ok = np.ones(len(self.idf), dtype=bool)
        iq = np.zeros(len(self.idf))
        pd, pq, tt = self.PD[:, 0], self.PQ[:, 0], T[:, 0]
    else:
        above = T >= torque
        ok = above.any(axis=1) & ~above[:, 0]
        j = np.where(ok, np.argmax(above, axis=1), 1)
        rows = np.arange(len(self.idf))
        t0, t1 = T[rows, j - 1], T[rows, j]
        s = np.where(ok, (torque - t0) / np.where(t1 != t0, t1 - t0, 1.0), 0.0)
        dq = self.iqf[1] - self.iqf[0]
        iq = self.iqf[j - 1] + s * dq
        pd = self.PD[rows, j - 1] + s * (self.PD[rows, j] - self.PD[rows, j - 1])
        pq = self.PQ[rows, j - 1] + s * (self.PQ[rows, j] - self.PQ[rows, j - 1])
        tt = np.full(len(self.idf), float(torque))
    i_d = self.idf
    vd = self.r * i_d - w * pq
    vq = self.r * iq + w * pd
    v = np.hypot(vd, vq)
    i = np.hypot(i_d, iq)
    g = np.where(ok, v - self.v_max, np.inf)
    cand = []
    feas = ok & (g <= 1e-12 * self.v_max) & (i <= self.i_max * (1 + 1e-12))
    if feas.any():
        k = int(np.argmin(np.where(feas, i, np.inf)))
        cand.append((float(i[k]), float(i_d[k]), float(iq[k]), float(pd[k]), float(pq[k]), float(tt[k])))
    # voltage-limit crossings between neighbouring curve points
    both = ok[:-1] & ok[1:]
    cross = both & (np.sign(g[:-1]) != np.sign(g[1:]))
    for k in np.nonzero(cross)[0]:
        u = g[k] / (g[k] - g[k + 1])
        vals = [x[k] + u * (x[k + 1] - x[k]) for x in (i_d, iq, pd, pq, tt)]
        ii = math.hypot(vals[0], vals[1])
        if ii <= self.i_max * (1 + 1e-12):
            cand.append((ii, *vals))
    if not cand:
        return None
    ii, i_d0, iq0, pd0, pq0, t0 = min(cand)
    return self._point(i_d0, iq0, w, pd0, pq0, t0)


def _old_performance_map(drive, speeds_rpm, torque_levels, iron=None, mech_const_W=0.0, mech_W_per_rpm=0.0):
    """``performance.performance_map`` at 585c618 with its own copy of min_current_point."""
    rows = []
    for n in speeds_rpm:
        w = 2 * math.pi * n / 60.0 * drive.p
        for t in torque_levels:
            pt = _old_min_current_point(drive, float(t), w)
            if pt is None:
                continue
            rec = {"speed_rpm": float(n), **pt}
            rec.update(pf.operating_point_losses(drive, pt, float(n), iron=iron, mech_const_W=mech_const_W,
                                                 mech_W_per_rpm=mech_W_per_rpm))
            rec["region"] = pf.region_of(pt, drive.i_max, drive.v_max)
            rows.append(rec)
    return rows


def test_performance_map_matches_old_loop_on_nonlinear_map():
    fmap = _nonlinear_map()
    drive = pf.Drive(fmap, i_max=20.0, v_max=60.0, r_phase=0.2, n_fine=401)
    speeds = np.linspace(0, 4000, 41)
    levels = np.linspace(0, drive.t_ceiling, 25)
    old = _old_performance_map(drive, speeds, levels, mech_const_W=1.0)
    new = pf.performance_map(drive, speeds, levels, mech_const_W=1.0)
    # min_current_point itself (still public) is the same arithmetic as the old method
    for n in (0.0, 1500.0, 4000.0):
        w = 2 * math.pi * n / 60.0 * drive.p
        for t in levels[::4]:
            a, b = _old_min_current_point(drive, float(t), w), drive.min_current_point(float(t), w)
            assert (a is None) == (b is None)
            if a is not None:
                assert a.keys() == b.keys()
                assert all(x == y or (isinstance(x, float) and math.isnan(x) and math.isnan(y))
                           for x, y in ((a[k], b[k]) for k in a)), (n, t)
    assert len(old) == len(new) > 100
    worst = 0.0
    for a, b in zip(old, new):
        assert a.keys() == b.keys() and a["region"] == b["region"]
        for k, v in a.items():
            if isinstance(v, float):
                if math.isnan(v):
                    assert math.isnan(b[k])
                else:
                    worst = max(worst, abs(v - b[k]) / max(abs(v), 1e-30))
    assert worst <= 1e-9, worst
    # speed is not asserted here (wall-clock comparisons flake on shared CI runners); the measured
    # 99 -> 22 ms is in docs/femm5-facts.md
