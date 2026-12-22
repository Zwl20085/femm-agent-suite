"""A/B comparison of two result tables (pure, standard library only): the numeric core shared by
``reporting.compare_results`` (which adds the doubts) and the Studio's generic ``backends.base.compare_outputs``."""
from __future__ import annotations

import math
from typing import Any, Sequence

EMPTY_COMPARISON = ("nothing in common to compare: no shared numeric summary value and no row at the same point; "
                    "same_within_rtol is False because the comparison is empty")
NO_ROW_PAIRED = ("the two tables share columns but no row at the same point, so nothing in them could be compared: "
                 "same_within_rtol is False whatever the summary values say")
# first column of a table -> the further independent variables of its rows, for the experiments that sweep more than
# one: L(I) and the inductance matrix (experiments_sweeps.py), the dq map and the efficiency map
# (experiments_dqmap.py). A column that is not listed may be a result and is never used to pair rows.
KEY_COLUMNS = {"circuit": ("current_A",), "excited_circuit": ("current_A",), "id_A": ("iq_A",),
               "speed_rpm": ("torque_Nm",)}


def _part(v: Any) -> float:
    """One part of a {re, im} dict; null is a NaN or infinity that went through JSON."""
    return math.nan if v is None else float(v)


def _scalar(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict) and "re" in v:
        return _part(v["re"])
    return None


def _walk(prefix: str, v: Any, out: dict[str, float]) -> None:
    s = _scalar(v)
    if s is not None:
        out[prefix] = s
    elif isinstance(v, dict):
        for k, x in v.items():
            _walk(f"{prefix}.{k}" if prefix else str(k), x, out)
    if isinstance(v, dict) and "re" in v:
        out[f"{prefix}.im"] = _part(v.get("im", 0.0))


def _complex(v: Any) -> complex | None:
    s = _scalar(v)
    return None if s is None else complex(s, _part(v.get("im", 0.0)) if isinstance(v, dict) else 0.0)


def pair_rows(ca: Sequence[str], ra: Sequence[Sequence[Any]], cb: Sequence[str],
              rb: Sequence[Sequence[Any]]) -> list[tuple[Any, Any]]:
    """Rows of two tables (columns ``ca`` / ``cb``) that describe the same point: matched on the first column and,
    when that repeats in either table, also on the independent variables :data:`KEY_COLUMNS` lists for it. Rows
    whose key still repeats (a closed turn 0 ... 360 = 0 deg, a re-measured point) pair by occurrence, the k-th
    with the k-th."""
    def keys(rows: Sequence[Sequence[Any]], idx: Sequence[int]) -> list[tuple]:
        return [tuple(str(r[i]) if isinstance(r[i], (dict, list)) else r[i] for i in idx) for r in rows]

    def numbered(ks: list[tuple]) -> list[tuple]:
        seen: dict[tuple, int] = {}
        out = []
        for k in ks:
            n = seen.get(k, 0)
            out.append((k, n))
            seen[k] = n + 1
        return out

    ka, kb = keys(ra, [0]), keys(rb, [0])
    if len(set(ka)) < len(ka) or len(set(kb)) < len(kb):
        more = [c for c in KEY_COLUMNS.get(ca[0], ()) if ca[0] == cb[0] and c in ca and c in cb]
        ka, kb = keys(ra, [0, *map(ca.index, more)]), keys(rb, [0, *map(cb.index, more)])
    index = dict(zip(numbered(ka), ra))
    return [(index[k], r) for k, r in zip(numbered(kb), rb) if k in index]


def compare_tables(a: dict, b: dict, rtol: float = 0.02, label_a: str = "a", label_b: str = "b") -> dict[str, Any]:
    """Every numeric ``summary`` value and every common numeric column of two results. Rows are matched by
    :func:`pair_rows`. A difference counts when |a - b| > rtol * max(|a|, |b|) (columns: relative to the
    column's peak magnitude). Complex values: a summary value's imaginary part is listed as ``<key>.im`` and
    counts relative to the magnitude; columns compare |a - b| of the phasors. NaN or inf on either
    side counts as a difference. ``same_within_rtol`` is False when nothing was compared, and when both
    tables have rows and a column in common but no row could be paired; ``not_compared`` then says so (else None)."""
    sa, sb = {}, {}
    _walk("", a.get("summary") or {}, sa)
    _walk("", b.get("summary") or {}, sb)
    summ = []
    for sx, sy in ((sa, sb), (sb, sa)):        # an imaginary part of 0 is dropped when a result is written
        for k in [k for k in sx if k.endswith(".im") and k not in sy and k[:-3] in sy]:
            sy[k] = 0.0
    for k in sorted(set(sa) & set(sb)):
        x, y = sa[k], sb[k]
        den = max(abs(x), abs(y))
        if k.endswith(".im") and k[:-3] in sa and k[:-3] in sb:
            den = max(math.hypot(sa[k[:-3]], x), math.hypot(sb[k[:-3]], y))
        elif f"{k}.im" in sa and f"{k}.im" in sb:
            den = max(math.hypot(x, sa[f"{k}.im"]), math.hypot(y, sb[f"{k}.im"]))
        rel = abs(x - y) / den if den else 0.0
        summ.append({"key": k, label_a: x, label_b: y, "diff": y - x, "rel_diff": rel, "differs": not rel <= rtol})
    cols = []
    unpaired = False
    ca, cb = a.get("columns") or [], b.get("columns") or []
    ra, rb = a.get("rows") or [], b.get("rows") or []
    if ca and cb and ra and rb:
        common_rows = pair_rows(ca, ra, cb, rb)
        unpaired = not common_rows and not set(ca).isdisjoint(cb)
        for name in ca[1:]:
            if name not in cb:
                continue
            ia, ib = ca.index(name), cb.index(name)
            pairs = [(_complex(x[ia]), _complex(y[ib])) for x, y in common_rows]
            pairs = [(p, q) for p, q in pairs if p is not None and q is not None]
            if not pairs:
                continue
            peak = max(max(abs(p), abs(q)) for p, q in pairs) or 1.0
            gaps = [abs(p - q) for p, q in pairs]
            mx = max(gaps) if all(math.isfinite(g) for g in gaps) else math.nan      # max() can skip a NaN
            rms = math.sqrt(sum(g ** 2 for g in gaps) / len(gaps))
            cols.append({"column": name, "rows_compared": len(pairs), "max_abs_diff": mx, "rms_diff": rms,
                         "max_rel_to_peak": mx / peak, "differs": not mx / peak <= rtol})
    nd = sum(1 for s in summ if s["differs"]) + sum(1 for c in cols if c["differs"])
    why = EMPTY_COMPARISON if not (summ or cols) else NO_ROW_PAIRED if unpaired else None
    return {"rtol": rtol, "summary": summ, "columns": cols, "n_differences": nd,
            "same_within_rtol": nd == 0 and why is None, "not_compared": why}
