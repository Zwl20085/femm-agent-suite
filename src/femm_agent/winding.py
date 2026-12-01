"""Star-of-slots designer for 3-phase windings (pure, no FEMM, no numpy).

Conventions (the same as :func:`femm_agent.benchmarks.spm_slot_phases`):

* slot k sits at the mechanical angle ``theta_k = slot_offset_deg + k * 360 / Q`` (counter-clockwise),
  its electrical angle is ``phi_k = p * theta_k``;
* a coil side with sign +1 (current in +z, positive FEMM turns) at electrical angle phi and the
  matching -1 side at phi + 180 make a magnetic axis at phi - 90; a side (phase X, sign s) therefore
  contributes the phasor ``s * exp(j (phi - 90 deg))`` to phase X;
* the phase axes are A = 0, B = 120, C = 240 electrical degrees, so a positive phase sequence
  rotates counter-clockwise; :func:`design` places the slots so that the axis of phase A is at
  0 mechanical degrees (``slot_offset_deg``);
* each side is put in the 60-degree phase belt nearest to its phasor (A+, C-, B+, A-, C+, B-),
  which is the classical star-of-slots rule and gives the highest fundamental winding factor.

Layouts are lists over slots of lists over layers of ``[phase, sign]``. Double layer: layer 0 is
the go side of coil k (slot k) and layer 1 the return side of coil k - y (slot k carries the return
of the coil that starts y slots earlier); drawn side by side, layer 0 on the counter-clockwise half
of the slot. Single layer: one side per slot.

Winding factor of the mechanical harmonic nu (pole pairs): ``|sum_{A sides} s exp(j nu theta)| /
n_sides``; :func:`design` takes harmonic orders in *electrical* terms (order n means nu = n p pole
pairs, so n = 1 is the fundamental; fractional n is accepted when n p is a whole number, e.g.
sub-harmonics of fractional-slot windings).
"""
from __future__ import annotations

import cmath
import math
from fractions import Fraction
from typing import Any, Sequence

from . import estimate

PHASES = ("A", "B", "C")
AXES_DEG = {"A": 0.0, "B": 120.0, "C": 240.0}
_TOL = 1e-6


class WindingInputError(ValueError):
    """Bad winding input (wrong type or value); the tool envelope shows it with ``hint``."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ----------------------------------------------------------------------------- helpers

def _whole(v: Any, name: str, minimum: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v) or int(v) < minimum:
        raise WindingInputError(f"{name} must be a whole number >= {minimum}, got {v!r}")
    return int(v)


def belt(phi_deg: float) -> tuple[str, int, float]:
    """Phase belt of a coil side at electrical angle ``phi_deg``: (phase, sign, margin). The side gets
    the (phase, sign) whose axis is nearest to its phasor ``exp(j (phi - 90))``; ``margin`` is the
    difference between the best and the second-best cosine (0 = on a belt boundary, a tie)."""
    scores = []
    for ph in PHASES:
        v = math.cos(math.radians(phi_deg - AXES_DEG[ph] - 90.0))
        scores.append((v, ph, 1))
        scores.append((-v, ph, -1))
    scores.sort(key=lambda x: -x[0])
    return scores[0][1], scores[0][2], scores[0][0] - scores[1][0]


def _phasor(theta_deg: float, p: int, sign: int, order: float = 1.0) -> complex:
    return sign * cmath.exp(1j * math.radians(order * p * theta_deg - 90.0 * order))


def analyse(layout: Sequence[Sequence[Sequence[Any]]], slot_angles_deg: Sequence[float], pole_pairs: int,
            harmonics: Sequence[float] = (1,)) -> dict[str, Any]:
    """Check a layout and compute its winding factors. Returns ``{"balanced", "reason", "phase_axis_deg",
    "sides", "kw"}``: balanced means every phase has the same number of sides, as many +1 as -1 sides,
    fundamental phasors of equal length 120 deg apart in the order A, B, C (positive sequence).
    ``phase_axis_deg`` are electrical angles of the fundamental phasor sums; ``kw[str(n)]`` is the
    winding factor of electrical order n (mechanical nu = n p)."""
    p = int(pole_pairs)
    sides: dict[str, list[tuple[float, int]]] = {ph: [] for ph in PHASES}
    for k, layers in enumerate(layout):
        for ph, s in layers:
            if ph not in sides or s not in (1, -1):
                return {"balanced": False, "reason": f"slot {k}: bad side {[ph, s]!r} (phase A/B/C, sign +1/-1)"}
            sides[ph].append((float(slot_angles_deg[k]), int(s)))
    counts = {ph: len(v) for ph, v in sides.items()}
    out: dict[str, Any] = {"sides": counts}
    if min(counts.values()) == 0:
        out.update(balanced=False, reason=f"a phase has no coil sides: {counts}")
        return out
    if len(set(counts.values())) != 1:
        out.update(balanced=False, reason=f"phases have different numbers of coil sides: {counts}")
        return out
    for ph, v in sides.items():
        plus = sum(1 for _, s in v if s > 0)
        if plus * 2 != len(v):
            out.update(balanced=False, reason=f"phase {ph} has {plus} positive and {len(v) - plus} negative sides "
                                              "(coils need one of each)")
            return out
    sums = {ph: sum(_phasor(th, p, s) for th, s in v) for ph, v in sides.items()}
    mags = {ph: abs(z) for ph, z in sums.items()}
    axes = {ph: math.degrees(cmath.phase(z)) % 360.0 if abs(z) > _TOL else None for ph, z in sums.items()}
    out["phase_axis_deg"] = axes
    if mags["A"] < _TOL:
        out.update(balanced=False, reason="the fundamental of phase A cancels (winding factor 0)")
        return out
    if any(abs(mags[ph] - mags["A"]) > _TOL * max(1.0, mags["A"]) for ph in PHASES):
        out.update(balanced=False, reason=f"unequal phase fundamentals {mags}")
        return out
    for ph, shift in (("B", 120.0), ("C", 240.0)):
        d = (axes[ph] - axes["A"] - shift + 180.0) % 360.0 - 180.0
        if abs(d) > 1e-6:
            out.update(balanced=False, reason=f"phase {ph} axis is {axes[ph] - axes['A']:.3f} deg from A, "
                                              f"expected {shift:g} (positive sequence)")
            return out
    kw: dict[str, float] = {}
    n_a = counts["A"]
    for n in harmonics:
        nu = float(n) * p
        if abs(nu - round(nu)) > 1e-9 or round(nu) < 1:
            raise WindingInputError(f"harmonic order {n!r} gives {nu:g} pole pairs (must be a whole number >= 1)",
                                    f"Electrical order n means n * p pole pairs; with p = {p} use multiples of 1/{p}.")
        z = sum(s * cmath.exp(1j * math.radians(round(nu) * th)) for th, s in sides["A"])
        kw[_key(n)] = abs(z) / n_a
    out.update(balanced=True, reason=None, kw=kw)
    return out


def _key(n: float) -> str:
    f = float(n)
    return str(int(f)) if f.is_integer() else f"{f:g}"


# ----------------------------------------------------------------------------- construction

def _rotations(delta: float) -> list[float]:
    """Candidate belt rotations (deg electrical) that move the slot phasors off belt boundaries."""
    order = [8, 0, 4, 12, 2, 6, 10, 14, 1, 3, 5, 7, 9, 11, 13, 15]
    return [delta * j / 16.0 for j in order]


def _per_slot(Q: int, p: int, r: float) -> tuple[list[list[list[Any]]], float]:
    out, margin = [], 1.0
    for k in range(Q):
        ph, s, m = belt(p * k * 360.0 / Q + r)
        margin = min(margin, m)
        out.append([[ph, s]])
    return out, margin


def _coils(Q: int, p: int, y: int, r: float, starts: Sequence[int], layers: int) -> tuple[list[list[list[Any]]], float]:
    """Coils starting in ``starts`` with span y: go side (phase, s) in slot k, return (phase, -s) in k + y."""
    out: list[list[list[Any]]] = [[None] * layers for _ in range(Q)]  # type: ignore[list-item]
    margin = 1.0
    for k in starts:
        ph, s, m = belt(p * k * 360.0 / Q + r)
        margin = min(margin, m)
        kr = (k + y) % Q
        if layers == 2:
            out[k][0] = [ph, s]
            out[kr][1] = [ph, -s]
        else:
            if out[k][0] is not None or out[kr][0] is not None:
                return out, -1.0
            out[k][0] = [ph, s]
            out[kr][0] = [ph, -s]
    if any(side is None for sl in out for side in sl):
        return out, -1.0
    return out, margin


def _align(layout, Q: int, p: int, axis_a: float) -> tuple[list, float]:
    """Rotate the stator so the axis of phase A sits at 0 mech: returns (renumbered layout, offset)
    with slot k' at offset + k' * pitch and 0 <= offset < pitch. Among the equivalent offsets
    (multiples of 360/p) the one closest to half a slot pitch is used."""
    pitch = 360.0 / Q
    best = None
    for m in range(p):
        delta = -axis_a / p + m * 360.0 / p
        n = math.floor(delta / pitch + 1e-9)
        off = delta - n * pitch
        if off >= pitch - 1e-9:
            off, n = 0.0, n + 1
        key = (round(abs(off - pitch / 2), 9), round(off, 9))
        if best is None or key < best[0]:
            best = (key, n, off)
    _, n, off = best
    new = [None] * Q
    for k in range(Q):
        new[(k + n) % Q] = layout[k]
    return new, (0.0 if abs(off) < 1e-9 else off)


def design(slots: int, poles: int | None = None, pole_pairs: int | None = None, layers: int = 2,
           coil_span: int | None = None, harmonics: Sequence[float] = (1, 5, 7, 11, 13)) -> dict[str, Any]:
    """3-phase winding for ``slots`` and ``poles`` (2p, preferred) or ``pole_pairs`` (p), exactly one.

    ``layers`` 1 or 2; ``coil_span`` y in slot pitches (double layer only; default floor(Q / 2p),
    at least 1: full pitch for integral q, tooth coils for q < 1). Never raises for an infeasible
    combination: returns ``feasible: False`` with ``reason``. Raises :class:`WindingInputError` for
    malformed input (non-integers, layers not 1/2, coil_span with a single layer, ...).

    Returns {feasible, reason, slots, poles, pole_pairs, layers, phases, q, q_fraction, t (machine
    periodicity gcd(Q, p)), coil_span, method, slot_pitch_deg, slot_offset_deg, slot_angles_deg,
    layout, phase_axis_deg, kw1, kw, cogging_period_deg, lcm_Q_2p}. ``layout[k]`` holds one
    ``[phase, sign]`` per layer for the slot at ``slot_angles_deg[k]``; the axis of phase A is at 0
    mechanical degrees, so a rotor with its d-axis at 0 has ``theta0_deg = 0`` in
    :func:`femm_agent.experiments.dq_currents`."""
    Q = _whole(slots, "slots", 3)
    try:
        p = estimate.resolve_pole_pairs(poles, pole_pairs, "winding.design")
    except estimate.EstimateInputError as e:
        raise WindingInputError(str(e), e.hint) from None
    L = _whole(layers, "layers", 1)
    if L not in (1, 2):
        raise WindingInputError(f"layers must be 1 or 2, got {layers!r}", "Use layers=1 (single) or layers=2 (double).")
    if coil_span is not None:
        if L == 1:
            raise WindingInputError("coil_span applies to double-layer windings only",
                                    "Leave coil_span out for layers=1 (the slot contents follow the phase belts), "
                                    "or use layers=2.")
        y_in = _whole(coil_span, "coil_span", 1)
        if y_in >= Q:
            raise WindingInputError(f"coil_span={y_in} must be smaller than slots={Q}")
    try:
        hs = [float(h) for h in harmonics]
    except (TypeError, ValueError):
        raise WindingInputError(f"harmonics must be a list of numbers, got {harmonics!r}") from None
    if any(h <= 0 for h in hs):
        raise WindingInputError(f"harmonic orders must be > 0, got {list(harmonics)}")
    if 1.0 not in hs:
        hs = [1.0] + hs
    t = math.gcd(Q, p)
    q = Fraction(Q, 3 * 2 * p)
    y = coil_span if coil_span is not None else max(1, Q // (2 * p))
    base: dict[str, Any] = {
        "feasible": False, "reason": None, "slots": Q, "poles": 2 * p, "pole_pairs": p, "layers": L, "phases": 3,
        "q": float(q), "q_fraction": f"{q.numerator}/{q.denominator}" if q.denominator != 1 else str(q.numerator),
        "t": t, "coil_span": int(y) if L == 2 else None, "method": None, "slot_pitch_deg": 360.0 / Q,
        "slot_offset_deg": None, "slot_angles_deg": None, "layout": None, "phase_axis_deg": None, "kw1": None,
        "kw": None, "cogging_period_deg": estimate.cogging_period_deg(Q, 2 * p), "lcm_Q_2p": math.lcm(Q, 2 * p)}
    if Q % 3:
        base["reason"] = f"slots={Q} is not a multiple of 3 (each phase needs the same number of slots)"
        return base
    if (Q // 3) % t:
        base["reason"] = (f"Q / (3 t) = {Q}/(3*{t}) is not a whole number (t = gcd(Q, p) = {t}): the star of slots "
                          "cannot be split into three equal phases")
        return base
    delta = 360.0 * t / Q
    tries: list[tuple[str, Any]] = []
    if L == 2:
        tries.append(("double layer, 60 deg phase belts", lambda r: _coils(Q, p, y, r, range(Q), 2)))
    else:
        tries.append(("single layer, 60 deg phase belts per slot", lambda r: _per_slot(Q, p, r)))
        if Q % 2 == 0:
            ys = max(1, Q // (2 * p))
            ys = ys if ys % 2 else (ys - 1 if ys > 1 else ys + 1)
            tries.append((f"single layer, coils of span {ys} from every other slot",
                          lambda r, ys=ys: _coils(Q, p, ys, r, range(0, Q, 2), 1)))
    last = None
    for method, build in tries:
        for r in _rotations(delta):
            layout, margin = build(r)
            if margin < 1e-9:
                continue
            res = analyse(layout, [k * 360.0 / Q for k in range(Q)], p, hs)
            if not res["balanced"]:
                last = res["reason"]
                continue
            aligned, off = _align(layout, Q, p, res["phase_axis_deg"]["A"])
            angles = [off + k * 360.0 / Q for k in range(Q)]
            fin = analyse(aligned, angles, p, hs)
            assert fin["balanced"], fin
            axes = {ph: round(((a + 180.0) % 360.0) - 180.0, 9) for ph, a in fin["phase_axis_deg"].items()}
            base.update(feasible=True, method=method, slot_offset_deg=off, slot_angles_deg=angles, layout=aligned,
                        phase_axis_deg=axes, kw1=fin["kw"]["1"], kw=fin["kw"])
            if L == 2 and "span" in method:
                base["coil_span"] = int(y)
            return base
    base["reason"] = ("no balanced " + ("single" if L == 1 else "double") + "-layer winding found"
                      + (f" (last attempt: {last})" if last else "")
                      + (": a single-layer winding needs an even number of slots" if L == 1 and Q % 2 else ""))
    return base


def slot_phases(design_result: dict[str, Any], layer: int = 0) -> list[tuple[str, int]]:
    """(phase, sign) per slot for one layer of a feasible :func:`design` result (the
    :func:`femm_agent.benchmarks.spm_slot_phases` shape)."""
    if not design_result.get("feasible"):
        raise WindingInputError(f"infeasible winding: {design_result.get('reason')}")
    return [(sl[layer][0], int(sl[layer][1])) for sl in design_result["layout"]]
