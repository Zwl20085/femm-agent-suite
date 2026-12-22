"""Torque-speed envelope and efficiency map of a PM synchronous machine from a flux-linkage map
(pure: numpy only, no FEMM).

Input is a flux-linkage map psi_d(id, iq), psi_q(id, iq) on a rectangular grid (amplitude-invariant
dq, peak phase quantities, full machine), as measured by :mod:`femm_agent.dqmap` from magnetostatic
solves. Steady state, motoring, sinusoidal currents:

    vd = R id - w psi_q,   vq = R iq + w psi_d,   w = p * omega_mech (electrical rad/s)
    T  = 3/2 p (psi_d iq - psi_q id)                (torque_source='dq', default)

Limits: current |i| = sqrt(id^2 + iq^2) <= I_max (peak phase current) and voltage
|v| = sqrt(vd^2 + vq^2) <= V_max (peak phase voltage). With a DC link V_dc the default is
V_max = V_dc / sqrt(3), the linear limit of space-vector PWM (no overmodulation, no inverter
voltage drop or dead time). For each (speed, torque) the operating point is the one with the
smallest current inside both limits, which gives MTPA below base speed and field weakening / MTPV
above it without special-casing.

Interpolation (stated): tensor-product cubic splines on the map grid (not-a-knot end conditions
for 4 or more points per axis, the interpolating parabola for 3, linear for 2); exact for maps
that are cubic per axis (in particular for linear machines). The operating-point search then works
on a fine mesh (``n_fine`` points per axis, default 401) evaluated from the spline, with linear
interpolation between fine-mesh nodes (relative error ~ (1/n_fine)^2). The tests measure both:
the spline against a smooth saturating map off-grid, and the whole chain against closed forms.

Losses: copper 3/2 R |i|^2 (R per phase, DC, with :func:`phase_resistance` as an estimate from
the slot fill and a mean turn length that includes an END-WINDING length the 2D model does not
have). Iron loss is an optional post-processed estimate: per-harmonic sums of the element flux
densities over one electrical period (from static solves) weighted by a Steinmetz/Bertotti-type
loss law whose coefficients are INPUTS (:data:`IRON_LOSS_PRESETS` lists the one citable set this
package carries). Magnet eddy loss, PWM harmonics, AC copper effects and stray loss are neglected;
mechanical loss is an optional constant + speed-proportional input.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Sequence

import numpy as np

SQRT3 = math.sqrt(3.0)
RHO_CU_20C = 1.7241e-8      # ohm m, annealed copper at 20 C (IEC 60028: 1/58 ohm mm^2/m)
ALPHA_CU = 0.00393          # 1/K, temperature coefficient of copper resistivity near 20 C


class PerformanceInputError(ValueError):
    """Bad input to the performance calculation; the tool envelope reports it as ``ok: false``."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ============================================================================= cubic spline (1D weights, 2D tensor)

def _second_derivative_matrix(x: np.ndarray) -> np.ndarray:
    """Matrix S with M = S @ v: the spline's second derivatives at the knots from the values v.
    Not-a-knot for n >= 4, the interpolating parabola for n == 3, zeros (linear) for n == 2."""
    n = len(x)
    h = np.diff(x)
    if n == 2:
        return np.zeros((2, 2))
    if n == 3:
        # second derivative of the parabola through 3 points: 2 f[x0, x1, x2]
        c = np.array([1.0 / (h[0] * (h[0] + h[1])), -1.0 / (h[0] * h[1]), 1.0 / (h[1] * (h[0] + h[1]))]) * 2.0
        return np.tile(c, (3, 1))
    A = np.zeros((n, n))
    B = np.zeros((n, n))
    for i in range(1, n - 1):
        A[i, i - 1], A[i, i], A[i, i + 1] = h[i - 1], 2.0 * (h[i - 1] + h[i]), h[i]
        B[i, i - 1], B[i, i], B[i, i + 1] = 6.0 / h[i - 1], -6.0 / h[i - 1] - 6.0 / h[i], 6.0 / h[i]
    # not-a-knot: third derivative continuous at x1 and x_{n-2}
    A[0, 0], A[0, 1], A[0, 2] = h[1], -(h[0] + h[1]), h[0]
    A[-1, -3], A[-1, -2], A[-1, -1] = h[-1], -(h[-2] + h[-1]), h[-2]
    return np.linalg.solve(A, B)


class Spline1DWeights:
    """Cubic spline on knots ``x`` as linear weights: f(t) = W(t) @ v for any value vector v."""

    def __init__(self, x: Sequence[float]):
        self.x = np.asarray(x, dtype=float)
        if self.x.ndim != 1 or len(self.x) < 2 or np.any(np.diff(self.x) <= 0):
            raise PerformanceInputError("spline knots must be a strictly increasing 1D array of at least 2 values",
                                        "Pass the map's id / iq axes in increasing order.")
        self.S = _second_derivative_matrix(self.x)
        self.n = len(self.x)

    def _locate(self, t: np.ndarray):
        x = self.x
        span = x[-1] - x[0]
        if np.any(t < x[0] - 1e-9 * span) or np.any(t > x[-1] + 1e-9 * span):
            raise PerformanceInputError(f"interpolation outside the map: {float(np.min(t)):.6g} .. "
                                        f"{float(np.max(t)):.6g} not within {x[0]:.6g} .. {x[-1]:.6g}",
                                        "Measure a map that covers the current range (dq_map i_max / id_min).")
        t = np.clip(t, x[0], x[-1])
        k = np.clip(np.searchsorted(x, t, side="right") - 1, 0, self.n - 2)
        h = x[k + 1] - x[k]
        a = (x[k + 1] - t) / h
        b = 1.0 - a
        return k, h, a, b

    def weights(self, t: Any) -> np.ndarray:
        t = np.atleast_1d(np.asarray(t, dtype=float))
        k, h, a, b = self._locate(t)
        E = np.eye(self.n)
        W = a[:, None] * E[k] + b[:, None] * E[k + 1]
        W += (((a ** 3 - a) * h * h / 6.0)[:, None] * self.S[k] + ((b ** 3 - b) * h * h / 6.0)[:, None] * self.S[k + 1])
        return W

    def dweights(self, t: Any) -> np.ndarray:
        """Weights of the first derivative df/dt."""
        t = np.atleast_1d(np.asarray(t, dtype=float))
        k, h, a, b = self._locate(t)
        E = np.eye(self.n)
        W = (E[k + 1] - E[k]) / h[:, None]
        W += ((-(3 * a * a - 1) * h / 6.0)[:, None] * self.S[k] + ((3 * b * b - 1) * h / 6.0)[:, None] * self.S[k + 1])
        return W


class Spline2D:
    """Tensor-product cubic spline of Z[i, j] on (x[i], y[j])."""

    def __init__(self, x: Sequence[float], y: Sequence[float], Z: Any):
        self.sx = Spline1DWeights(x)
        self.sy = Spline1DWeights(y)
        self.Z = np.asarray(Z, dtype=float)
        if self.Z.shape != (self.sx.n, self.sy.n):
            raise PerformanceInputError(f"map shape {self.Z.shape} does not match the axes ({self.sx.n}, {self.sy.n})",
                                        "psi arrays are indexed [id, iq].")
        if not np.all(np.isfinite(self.Z)):
            raise PerformanceInputError(f"the map holds {int(np.sum(~np.isfinite(self.Z)))} non-finite value(s) (NaN / inf)",
                                        "One bad point spreads through the spline to the whole map: re-measure it.")

    def __call__(self, xq: Any, yq: Any, dx: bool = False, dy: bool = False) -> np.ndarray:
        """Values at the point pairs (xq[k], yq[k]) (broadcast to a common shape)."""
        xq, yq = np.broadcast_arrays(np.asarray(xq, dtype=float), np.asarray(yq, dtype=float))
        shape = xq.shape
        Wx = (self.sx.dweights if dx else self.sx.weights)(xq.ravel())
        Wy = (self.sy.dweights if dy else self.sy.weights)(yq.ravel())
        return np.einsum("qi,ij,qj->q", Wx, self.Z, Wy).reshape(shape)

    def grid(self, xv: Sequence[float], yv: Sequence[float]) -> np.ndarray:
        """Values on the tensor grid xv x yv, shape (len(xv), len(yv))."""
        return self.sx.weights(xv) @ self.Z @ self.sy.weights(yv).T


# ============================================================================= flux-linkage map

class FluxMap:
    """psi_d, psi_q (and optionally the FEM torque) on a grid ``id`` x ``iq`` (A, peak), Wb-turn.

    ``torque_source='dq'`` (default) computes T = 3/2 p (psi_d iq - psi_q id) from the interpolated
    flux linkages, which keeps the voltage equations and the torque on one footing (input power =
    shaft power + copper loss exactly); ``'fem'`` interpolates the measured torque table instead."""

    def __init__(self, id_axis: Sequence[float], iq_axis: Sequence[float], psi_d: Any, psi_q: Any, pole_pairs: int,
                 torque: Any = None, torque_source: str = "dq"):
        if torque_source not in ("dq", "fem"):
            raise PerformanceInputError(f"torque_source must be 'dq' or 'fem', got {torque_source!r}",
                                        "Use 'dq' (3/2 p (psi_d iq - psi_q id), default) or 'fem' (the map's torque).")
        if torque_source == "fem" and torque is None:
            raise PerformanceInputError("torque_source='fem' but the map has no torque table",
                                        "Use torque_source='dq' or a map measured by dq_map (it records the FEM torque).")
        self.id = np.asarray(id_axis, dtype=float)
        self.iq = np.asarray(iq_axis, dtype=float)
        self.p = int(pole_pairs)
        self.sd = Spline2D(self.id, self.iq, psi_d)
        self.sq = Spline2D(self.id, self.iq, psi_q)
        self.st = Spline2D(self.id, self.iq, torque) if torque is not None else None
        self.torque_source = torque_source

    @classmethod
    def from_dict(cls, m: dict, torque_source: str = "dq") -> "FluxMap":
        try:
            return cls(m["id_A"], m["iq_A"], m["psi_d_Wb"], m["psi_q_Wb"], int(m["pole_pairs"]),
                       m.get("torque_fem_Nm"), torque_source)
        except KeyError as e:
            raise PerformanceInputError(f"flux map is missing {e}",
                                        "A map needs id_A, iq_A, psi_d_Wb, psi_q_Wb, pole_pairs "
                                        "(dqmap.load_map / the dq_map experiment's .npz).") from None

    def psi(self, i_d: Any, i_q: Any) -> tuple[np.ndarray, np.ndarray]:
        return self.sd(i_d, i_q), self.sq(i_d, i_q)

    def torque(self, i_d: Any, i_q: Any) -> np.ndarray:
        if self.torque_source == "fem":
            return self.st(i_d, i_q)
        pd, pq = self.psi(i_d, i_q)
        return 1.5 * self.p * (pd * np.asarray(i_q) - pq * np.asarray(i_d))


def dq_torque_grid(psi_d: Any, psi_q: Any, id_axis: Sequence[float], iq_axis: Sequence[float],
                   pole_pairs: int) -> np.ndarray:
    """T = 3/2 p (psi_d iq - psi_q id) on the map grid."""
    I_d, I_q = np.meshgrid(np.asarray(id_axis, float), np.asarray(iq_axis, float), indexing="ij")
    return 1.5 * pole_pairs * (np.asarray(psi_d) * I_q - np.asarray(psi_q) * I_d)


def integrability(fmap: FluxMap, interior_only: bool = True) -> dict[str, Any]:
    """Reciprocity of a lossless magnetic system: d(psi_d)/d(iq) = d(psi_q)/d(id) (both equal
    2/3 d2W'/did diq in amplitude-invariant dq). Returns the RMS of the difference over the grid
    points (interior only by default: spline derivatives are least accurate at the ends), its
    ratio to the mean self incremental inductance (d psi_d/d id + d psi_q/d iq)/2 and the arrays."""
    ids, iqs = fmap.id, fmap.iq
    if interior_only and len(ids) > 2 and len(iqs) > 2:
        ids, iqs = ids[1:-1], iqs[1:-1]
    I_d, I_q = np.meshgrid(ids, iqs, indexing="ij")
    ldq = fmap.sd(I_d, I_q, dy=True)
    lqd = fmap.sq(I_d, I_q, dx=True)
    ldd = fmap.sd(I_d, I_q, dx=True)
    lqq = fmap.sq(I_d, I_q, dy=True)
    diff = ldq - lqd
    ref = float(np.mean(0.5 * (np.abs(ldd) + np.abs(lqq))))
    rms = float(np.sqrt(np.mean(diff ** 2)))
    return {"rms_H": rms, "reference_H": ref, "ratio": rms / ref if ref > 0 else float("inf"),
            "max_abs_H": float(np.max(np.abs(diff))), "points": int(diff.size)}


# ============================================================================= operating points

class Drive:
    """A machine (flux map) with an inverter: current limit ``i_max`` (A peak), voltage limit
    ``v_max`` (V peak phase) and phase resistance ``r_phase`` (ohm)."""

    def __init__(self, fmap: FluxMap, *, i_max: float, v_max: float, r_phase: float = 0.0, n_fine: int = 401):
        if not (i_max > 0 and v_max > 0 and r_phase >= 0):
            raise PerformanceInputError(f"need i_max > 0, v_max > 0, r_phase >= 0 (got {i_max}, {v_max}, {r_phase})",
                                        "Peak phase current (A), peak phase voltage (V) = V_dc / sqrt(3), R per phase.")
        self.m = fmap
        self.i_max = float(i_max)
        self.v_max = float(v_max)
        self.r = float(r_phase)
        lo, hi = float(fmap.id[0]), float(fmap.id[-1])
        if hi < 0 or fmap.iq[0] > 0 or fmap.iq[-1] <= 0:
            raise PerformanceInputError("the map must contain id = 0 and iq from 0 upwards",
                                        "Measure the map with dq_map (id from id_min to 0, iq from 0 to i_max).")
        self.id_lo = max(lo, -self.i_max)
        self.iq_hi = min(float(fmap.iq[-1]), self.i_max)
        self.map_limited = lo > -self.i_max * (1 - 1e-9) or fmap.iq[-1] < self.i_max * (1 - 1e-9)
        n = int(n_fine)
        self.idf = np.linspace(self.id_lo, 0.0, n)
        self.iqf = np.linspace(0.0, self.iq_hi, n)
        self.PD = fmap.sd.grid(self.idf, self.iqf)
        self.PQ = fmap.sq.grid(self.idf, self.iqf)
        if fmap.torque_source == "fem":
            self.T = fmap.st.grid(self.idf, self.iqf)
        else:
            I_d, I_q = np.meshgrid(self.idf, self.iqf, indexing="ij")
            self.T = 1.5 * fmap.p * (self.PD * I_q - self.PQ * I_d)
        self.p = fmap.p
        inside = self.idf[:, None] ** 2 + self.iqf[None, :] ** 2 <= self.i_max ** 2 * (1 + 1e-12)
        self.t_ceiling = float(np.max(np.where(inside, self.T, -np.inf)))

    # -- MTPA
    def mtpa(self, i_amp: float) -> dict[str, float]:
        """Maximum torque per ampere at current amplitude ``i_amp``: current angle gamma from the
        +d axis (90 deg = pure q, > 90 deg = negative id) by golden-section search on the spline."""
        if i_amp <= 0:
            return {"i": 0.0, "id": 0.0, "iq": 0.0, "gamma_deg": 90.0, "torque": 0.0}
        # gamma in [90, 180] deg: id = i cos(gamma) >= id_lo bounds gamma from above, iq = i sin(gamma) <= iq_hi
        # bounds it from below (sin falls on (90, 180] deg, so iq <= iq_hi means gamma >= 180 - asin(iq_hi / i))
        lo_g = math.pi / 2
        hi_g = math.pi - 1e-9
        if -i_amp < self.id_lo:      # the map does not reach id = -i_amp: limit the angle
            hi_g = math.acos(max(-1.0, self.id_lo / i_amp))
        if i_amp > self.iq_hi:
            lo_g = max(lo_g, math.pi - math.asin(min(1.0, self.iq_hi / i_amp)))
        if lo_g > hi_g:
            raise PerformanceInputError(
                f"the current circle |i| = {i_amp:.4g} A does not reach the map (id {self.id_lo:.4g}..0, iq 0.."
                f"{self.iq_hi:.4g} A): no operating point at that current",
                "Measure the map over the whole current range: id_min <= -i_max and iq_max >= i_max (dq_map defaults).")

        def f(g: float) -> float:
            return float(self.m.torque(i_amp * math.cos(g), i_amp * math.sin(g)))

        gs = np.linspace(lo_g, hi_g, 181)
        vals = [f(g) for g in gs]
        k = int(np.argmax(vals))
        a, b = gs[max(k - 1, 0)], gs[min(k + 1, len(gs) - 1)]
        r = (math.sqrt(5) - 1) / 2
        c, d = b - r * (b - a), a + r * (b - a)
        fc, fd = f(c), f(d)
        for _ in range(60):
            if fc >= fd:
                b, d, fd = d, c, fc
                c = b - r * (b - a)
                fc = f(c)
            else:
                a, c, fc = c, d, fd
                d = a + r * (b - a)
                fd = f(d)
        g = 0.5 * (a + b)
        return {"i": i_amp, "id": i_amp * math.cos(g), "iq": i_amp * math.sin(g), "gamma_deg": math.degrees(g),
                "torque": f(g)}

    def _point(self, i_d: float, i_q: float, w: float, pd: float, pq: float, t: float) -> dict[str, float]:
        vd = self.r * i_d - w * pq
        vq = self.r * i_q + w * pd
        v = math.hypot(vd, vq)
        i = math.hypot(i_d, i_q)
        pf = (vd * i_d + vq * i_q) / (v * i) if v > 0 and i > 0 else float("nan")
        return {"id": i_d, "iq": i_q, "i": i, "psi_d": pd, "psi_q": pq, "vd": vd, "vq": vq, "v": v, "pf": pf,
                "torque": t}

    def base_speed_w(self) -> tuple[float, dict]:
        """Electrical speed (rad/s) at which the MTPA point at I_max reaches the voltage limit."""
        m = self.mtpa(self.i_max)
        pd, pq = (float(x) for x in self.m.psi(m["id"], m["iq"]))
        a = pd * pd + pq * pq
        b = 2 * self.r * (m["iq"] * pd - m["id"] * pq)
        c = self.r ** 2 * (m["id"] ** 2 + m["iq"] ** 2) - self.v_max ** 2
        if c >= 0:
            raise PerformanceInputError(f"R I_max = {self.r * self.i_max:.4g} V already exceeds the voltage limit "
                                        f"{self.v_max:.4g} V at standstill", "Lower i_max or r_phase, or raise v_dc.")
        w = (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a)
        return w, {**m, "psi_d": pd, "psi_q": pq}

    def max_speed_w(self) -> float | None:
        """Largest electrical speed with any feasible point (zero torque, iq = 0, |id| <= I_max);
        None when psi_d(id, 0) reaches 0 inside the current limit (characteristic current within
        I_max: field weakening to unbounded speed in this model)."""
        pd = self.PD[:, 0]
        pq = self.PQ[:, 0]
        if np.any(pd <= 0):
            return None
        a = pd ** 2 + pq ** 2
        b = 2 * self.r * (-self.idf * pq)
        c = (self.r * self.idf) ** 2 - self.v_max ** 2
        disc = np.maximum(b * b - 4 * a * c, 0)
        w = (-b + np.sqrt(disc)) / (2 * a)
        return float(np.max(w))

    def min_current_point(self, torque: float, w: float) -> dict[str, float] | None:
        """Smallest-current point with torque ``torque`` (N m, >= 0) at electrical speed ``w``
        inside both limits, or None if there is none."""
        return self.min_current_on_locus(self.torque_locus(torque), w)

    def torque_locus(self, torque: float) -> tuple:
        """The constant-torque curve on the fine grid, one point per id row: (ok, iq, psi_d, psi_q,
        torque). It does not depend on speed, so a map computes it once per torque level and calls
        :meth:`min_current_on_locus` for every speed."""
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
        return ok, iq, pd, pq, tt

    def min_current_on_locus(self, locus: tuple, w: float) -> dict[str, float] | None:
        """:meth:`min_current_point` on a locus from :meth:`torque_locus` (same arithmetic)."""
        ok, iq, pd, pq, tt = locus
        i_d = self.idf
        vd = self.r * i_d - w * pq
        vq = self.r * iq + w * pd
        v = np.hypot(vd, vq)
        i = np.hypot(i_d, iq)
        g = np.where(ok, v - self.v_max, np.inf)
        cand: list[tuple[float, float, float, float, float, float]] = []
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

    def max_torque_point(self, w: float, rel_tol: float = 1e-7) -> dict[str, float] | None:
        """Largest torque reachable at electrical speed ``w`` (bisection on the torque level)."""
        if self.min_current_point(0.0, w) is None:
            return None
        lo, hi = 0.0, self.t_ceiling
        best = self.min_current_point(0.0, w)
        top = self.min_current_point(hi, w)
        if top is not None:
            return top
        while hi - lo > rel_tol * max(self.t_ceiling, 1e-30):
            mid = 0.5 * (lo + hi)
            pt = self.min_current_point(mid, w)
            if pt is None:
                hi = mid
            else:
                lo, best = mid, pt
        return best


def region_of(pt: dict, i_max: float, v_max: float, tol: float = 2e-3, envelope: bool = False) -> str:
    """Operating region of a minimum-current point.

    Partial load (``envelope=False``): 'FW' when the voltage limit decides the point (field weakening:
    more negative id than MTPA), else 'MTPA' (the unconstrained minimum-current point). Envelope
    (maximum torque at the speed, ``envelope=True``): 'MTPA' (current limit only), 'FW' (current and
    voltage limit) or 'MTPV' (voltage limit with the current below the limit: the maximum torque on
    the voltage ellipse, i.e. the max-torque-per-volt point). 'MTPV' is never given to a partial-load
    point: there a voltage-limited point is field weakening at less than the available torque."""
    at_i = pt["i"] >= i_max * (1 - tol)
    at_v = pt["v"] >= v_max * (1 - tol)
    if not envelope:
        return "FW" if at_v else "MTPA"
    if at_i and at_v:
        return "FW"
    if at_v:
        return "MTPV"
    return "MTPA"


# ============================================================================= losses

# One citable coefficient set (see docs/femm5-facts.md): the core-loss example that ships with FEMM 5
# (femm-qt build 06Oct2026), examples/mySPMLossScriptAGB.py by David Meeker, for its "M-19 Steel"
# (sigma 1.9 MS/m, stacking factor 0.95): ce = 0.530 W/(m^3 T^2 Hz^2), ch = 143 W/(m^3 T^2 Hz), loss
# per harmonic k of each element p = (ch f_k + ce f_k^2) |B_k|^2, divided by the stacking factor.
# Cross-check from first principles: the classical lamination eddy coefficient pi^2 sigma d^2 / 6 with
# the FEMM 5 library's M-19 14 mil (sigma 1.923 MS/m, d 0.3556 mm) is 0.40 W/(m^3 T^2 Hz^2), so the
# example's ce carries about 30 % excess loss on top of the classical value.
IRON_LOSS_PRESETS: dict[str, dict[str, Any]] = {
    "m19_femm_example": {
        "kh": 143.0, "ke": 0.530, "kex": 0.0, "alpha": 1.0, "beta": 2.0,
        "source": ("FEMM 5 (femm-qt build 06Oct2026) example examples/mySPMLossScriptAGB.py, D. Meeker: "
                   "'M-19 Steel' ch = 143 W/(m^3 T^2 Hz), ce = 0.530 W/(m^3 T^2 Hz^2), loss per harmonic "
                   "(ch f + ce f^2) B^2 / stacking factor; not fitted to the FEMM 5 library's 'M-19 14 mil' "
                   "data (the library carries no loss coefficients)"),
    },
}


def iron_loss_coefficients(spec: Any) -> dict[str, Any] | None:
    """Validated loss-law coefficients from a preset name, a dict, or None (no iron loss).

    Law per element and per harmonic k of the electrical frequency f (B_k peak, both components):
    p = kh f_k |B_k|^2 + ke f_k^2 |B_k|^2 + kex (f_k |B_k|)^1.5 in W/m^3 of steel (B in the
    steel = FEM B / stacking factor). This is Steinmetz with alpha = 1, beta = 2 for hysteresis
    (which superposes over harmonics) plus Bertotti's classical-eddy and excess terms."""
    if spec is None or spec is False or spec == "none":
        return None
    if isinstance(spec, str):
        if spec not in IRON_LOSS_PRESETS:
            raise PerformanceInputError(f"unknown iron-loss preset {spec!r}",
                                        f"Use one of {sorted(IRON_LOSS_PRESETS)} or a dict {{'kh', 'ke', 'kex'}} "
                                        "with your steel's coefficients (W/m^3 units).")
        return dict(IRON_LOSS_PRESETS[spec], preset=spec)
    if not isinstance(spec, dict):
        raise PerformanceInputError("iron_loss must be a preset name, a dict or null",
                                    "e.g. iron_loss='m19_femm_example' or {'kh': 143, 'ke': 0.53, 'kex': 0}.")
    out = {"kh": 0.0, "ke": 0.0, "kex": 0.0}
    for k in out:
        v = spec.get(k, 0.0)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or not math.isfinite(v):
            raise PerformanceInputError(f"iron_loss[{k!r}] must be a number >= 0, got {v!r}",
                                        "kh in W/(m^3 T^2 Hz), ke in W/(m^3 T^2 Hz^2), kex in W/(m^3 (T Hz)^1.5).")
        out[k] = float(v)
    unknown = [k for k in spec if k not in ("kh", "ke", "kex", "source")]
    if unknown:
        raise PerformanceInputError(f"unknown iron_loss keys {unknown}", "Keys: kh, ke, kex, source.")
    if not any(out.values()):
        raise PerformanceInputError("iron_loss coefficients are all zero", "Pass null for a copper-loss-only map.")
    out["source"] = str(spec.get("source") or "user-supplied coefficients (no source given)")
    return out


def harmonic_sums(bx: Any, by: Any, volume_m3: Any, fill: Any, *, spectra: tuple[Any, Any] | None = None
                  ) -> dict[str, Any]:
    """Per-element flux density over one electrical period (``bx``, ``by``: (elements, N) samples
    at equally spaced rotor positions, end point excluded) -> sums the loss law needs, in units
    that make the loss at electrical frequency f:  P = kh f H + ke f^2 E + kex f^1.5 X  (W).

    H = sum_e V_e/fill_e sum_k k |B_k|^2,  E = sum_e V_e/fill_e sum_k k^2 |B_k|^2,
    X = sum_e V_e fill_e^-0.5 sum_k k^1.5 |B_k|^1.5, with |B_k| the peak amplitude of harmonic k
    (k = 1 .. N/2 - 1; DC and the Nyquist bin carry no loss / are not resolved) and
    |B_k|^2 = |Bx_k|^2 + |By_k|^2. Also returns ``per_order`` = sum_e V_e/fill_e |B_k|^2 (for
    plots) and the peak |B| per element.

    ``spectra`` = (``np.fft.rfft(bx, axis=1)``, ``np.fft.rfft(by, axis=1)``) already computed by the
    caller (e.g. once over all elements, then indexed with the same rows as ``bx``/``by``) skips the
    transforms here; the rows of a batched rfft do not depend on the other rows in the batch
    (tests/test_perf_paths.py checks bit identity)."""
    bx = np.asarray(bx, dtype=float)
    by = np.asarray(by, dtype=float)
    vol = np.asarray(volume_m3, dtype=float)
    fill = np.broadcast_to(np.asarray(fill, dtype=float), vol.shape)
    if bx.ndim != 2 or bx.shape != by.shape or bx.shape[0] != vol.shape[0]:
        raise PerformanceInputError("bx, by must be (elements, samples) and match the element volumes",
                                    "One row per element, one column per rotor position.")
    n = bx.shape[1]
    if n < 4:
        raise PerformanceInputError(f"{n} samples per period are too few", "Use at least 12 rotor positions per period.")
    if spectra is None:
        fx = np.fft.rfft(bx, axis=1) * (2.0 / n)
        fy = np.fft.rfft(by, axis=1) * (2.0 / n)
    else:
        fx = np.asarray(spectra[0]) * (2.0 / n)
        fy = np.asarray(spectra[1]) * (2.0 / n)
        if fx.shape != (bx.shape[0], n // 2 + 1) or fy.shape != fx.shape:
            raise PerformanceInputError("spectra must be the rfft of bx and by along axis 1",
                                        "Pass spectra=(np.fft.rfft(bx, axis=1), np.fft.rfft(by, axis=1)) or omit it.")
    kmax = (n - 1) // 2                      # harmonics strictly below Nyquist
    amp2 = np.abs(fx[:, 1:kmax + 1]) ** 2 + np.abs(fy[:, 1:kmax + 1]) ** 2
    k = np.arange(1, kmax + 1, dtype=float)
    w2 = vol / fill
    per_order = w2 @ amp2
    H = float(per_order @ k)
    E = float(per_order @ (k * k))
    X = float((vol / np.sqrt(fill)) @ (amp2 ** 0.75 @ k ** 1.5))
    return {"H": H, "E": E, "X": X, "per_order": per_order, "orders": k,
            "B_peak": np.max(np.hypot(bx, by), axis=1)}


def iron_loss_W(sums: dict, f_e: Any, coeffs: dict) -> Any:
    """P = kh f H + ke f^2 E + kex f^1.5 X (W) at electrical frequency f_e (Hz)."""
    f = np.asarray(f_e, dtype=float)
    return coeffs["kh"] * f * sums["H"] + coeffs["ke"] * f * f * sums["E"] + coeffs.get("kex", 0.0) * f ** 1.5 * sums["X"]


class IronLossModel:
    """Iron loss over the (id, iq) plane from loss sums measured at a coarse grid of points
    (``sums[part][key]`` arrays (len(id_axis), len(iq_axis)), part in 'stator' / 'rotor', key in
    H / E / X), interpolated with :class:`Spline2D` (a parabola per axis for 3 points) and clipped
    at 0. ``__call__(id, iq, f_e)`` -> (stator W, rotor W)."""

    def __init__(self, id_axis: Sequence[float], iq_axis: Sequence[float], sums: dict, coeffs: dict):
        self.coeffs = coeffs
        self.id_axis = np.asarray(id_axis, float)
        self.iq_axis = np.asarray(iq_axis, float)
        self.sp = {part: {key: Spline2D(self.id_axis, self.iq_axis, np.asarray(sums[part][key], float))
                          for key in ("H", "E", "X")} for part in ("stator", "rotor")}

    def __call__(self, i_d: float, i_q: float, f_e: float) -> tuple[float, float]:
        i_d = min(max(i_d, self.id_axis[0]), self.id_axis[-1])
        i_q = min(max(i_q, self.iq_axis[0]), self.iq_axis[-1])
        out = []
        for part in ("stator", "rotor"):
            s = {k: max(0.0, float(self.sp[part][k](i_d, i_q))) for k in ("H", "E", "X")}
            out.append(float(iron_loss_W(s, f_e, self.coeffs)))
        return out[0], out[1]


def copper_resistivity(temperature_c: float = 20.0) -> float:
    return RHO_CU_20C * (1 + ALPHA_CU * (temperature_c - 20.0))


def end_turn_length(coil_pitch: float) -> float:
    """Length of one end connection of a coil whose sides are ``coil_pitch`` apart, as a
    semicircle of that diameter: pi/2 * pitch (an assumption; real end turns have straight
    extensions and bends, often longer)."""
    return math.pi / 2.0 * coil_pitch


def phase_resistance(*, turns_per_phase: float, slot_area_mm2: float, conductors_per_slot: float,
                     stack_mm: float, end_length_mm: float, fill_factor: float = 0.45,
                     temperature_c: float = 20.0, parallel_paths: int = 1) -> dict[str, Any]:
    """DC phase resistance estimate (ohm).

    ``turns_per_phase`` = N, the series turns of ONE parallel path (with one path: all turns of the
    phase in series). Conductor area a = fill_factor * slot_area / conductors_per_slot (all coil
    sides in the slot share its copper equally); mean turn length l = 2 (stack + end_length) with
    ``end_length`` the length of ONE end connection (the 2D model has no end winding, so it must be
    supplied or estimated, e.g. :func:`end_turn_length`). One path: R_path = rho(T) N l / a;
    ``parallel_paths`` = c equal paths in parallel: R = R_path / c. (Equivalently, with the phase's
    total turns N_tot = c N: R = rho N_tot l / (a c^2).) Neglects skin and proximity effect (DC),
    lead wires and the extra length of real end turns beyond the stated end_length."""
    vals = {"turns_per_phase": turns_per_phase, "slot_area_mm2": slot_area_mm2,
            "conductors_per_slot": conductors_per_slot, "stack_mm": stack_mm, "fill_factor": fill_factor}
    for k, v in vals.items():
        if not isinstance(v, (int, float)) or not 0 < v < math.inf:
            raise PerformanceInputError(f"phase_resistance: {k} must be > 0, got {v!r}",
                                        "Give positive geometry and winding numbers (mm, turns).")
    if not 0 <= end_length_mm < math.inf or not 0 < fill_factor <= 1 or parallel_paths < 1:
        raise PerformanceInputError("phase_resistance: end_length_mm >= 0, 0 < fill_factor <= 1, parallel_paths >= 1",
                                    "Typical fill factors: 0.35-0.5 for round wire.")
    a = fill_factor * slot_area_mm2 / conductors_per_slot * 1e-6
    l_turn = 2.0 * (stack_mm + end_length_mm) * 1e-3
    rho = copper_resistivity(temperature_c)
    r = rho * turns_per_phase * l_turn / (a * parallel_paths)
    return {"R_ohm": r, "temperature_c": temperature_c, "mean_turn_mm": l_turn * 1e3, "conductor_area_mm2": a * 1e6,
            "resistivity_ohm_m": rho,
            "end_length_mm": end_length_mm, "end_winding_share": end_length_mm / (stack_mm + end_length_mm),
            "assumptions": (f"DC copper at {temperature_c:g} C (rho {rho:.4g} ohm m), fill factor {fill_factor:g} "
                            f"of the slot area shared by {conductors_per_slot:g} conductors, mean turn 2 (stack + "
                            f"end length {end_length_mm:.3g} mm per end), {turns_per_phase:g} series turns per path, "
                            f"{parallel_paths} parallel path(s); no "
                            "skin/proximity effect, no leads")}


# ============================================================================= envelope and map

def v_max_from_dc(v_dc: float) -> float:
    """Peak phase voltage limit of a 3-phase inverter in linear SVPWM: V_dc / sqrt(3)."""
    return v_dc / SQRT3


def mtpa_curve(drive: Drive, n: int = 21) -> list[dict[str, float]]:
    return [drive.mtpa(drive.i_max * k / (n - 1)) for k in range(n)]


def envelope(drive: Drive, speeds_rpm: Sequence[float]) -> list[dict[str, Any]]:
    """Maximum torque at each speed with its operating point; None-torque rows beyond the
    largest reachable speed."""
    out = []
    for n in speeds_rpm:
        w = 2 * math.pi * n / 60.0 * drive.p
        pt = drive.max_torque_point(w)
        if pt is None:
            out.append({"speed_rpm": float(n), "torque": None, "power_W": None})
            continue
        pt = dict(pt)
        pt["speed_rpm"] = float(n)
        pt["power_W"] = pt["torque"] * 2 * math.pi * n / 60.0
        pt["region"] = region_of(pt, drive.i_max, drive.v_max, envelope=True)
        out.append(pt)
    return out


def operating_point_losses(drive: Drive, pt: dict, speed_rpm: float, *, iron: Callable | None = None,
                           mech_const_W: float = 0.0, mech_W_per_rpm: float = 0.0) -> dict[str, float]:
    """Copper, iron (stator, rotor), mechanical loss and efficiency of one operating point.
    Torque axis = electromagnetic torque; shaft power = T w_m - P_mech; input = T w_m + P_cu +
    P_fe; efficiency = shaft / input."""
    wm = 2 * math.pi * speed_rpm / 60.0
    f_e = drive.p * speed_rpm / 60.0
    p_cu = 1.5 * drive.r * pt["i"] ** 2
    p_fs, p_fr = iron(pt["id"], pt["iq"], f_e) if iron is not None else (0.0, 0.0)
    p_m = mech_const_W + mech_W_per_rpm * speed_rpm if speed_rpm > 0 else 0.0
    p_em = pt["torque"] * wm
    shaft = p_em - p_m
    p_in = p_em + p_cu + p_fs + p_fr
    eta = shaft / p_in if p_in > 0 and shaft > 0 else float("nan")
    return {"P_cu_W": p_cu, "P_fe_stator_W": p_fs, "P_fe_rotor_W": p_fr, "P_mech_W": p_m, "P_shaft_W": shaft,
            "P_in_W": p_in, "efficiency": eta, "f_e_Hz": f_e}


def performance_map(drive: Drive, speeds_rpm: Sequence[float], torque_levels: Sequence[float], *,
                    iron: Callable | None = None, mech_const_W: float = 0.0,
                    mech_W_per_rpm: float = 0.0) -> list[dict[str, Any]]:
    """Every (speed, torque level) inside the envelope: minimum-current operating point and losses."""
    rows = []
    # the constant-torque loci do not depend on speed: once per torque level, not per (speed, torque)
    loci = [drive.torque_locus(float(t)) for t in torque_levels]
    for n in speeds_rpm:
        w = 2 * math.pi * n / 60.0 * drive.p
        for locus in loci:
            pt = drive.min_current_on_locus(locus, w)
            if pt is None:
                continue
            rec = {"speed_rpm": float(n), **pt}
            rec.update(operating_point_losses(drive, pt, float(n), iron=iron, mech_const_W=mech_const_W,
                                              mech_W_per_rpm=mech_W_per_rpm))
            rec["region"] = region_of(pt, drive.i_max, drive.v_max)
            rows.append(rec)
    return rows
