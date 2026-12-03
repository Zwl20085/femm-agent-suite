"""Flux density statistics per region class, from the field arrays (pure: numpy only).

A region is what the field bundle's block table can tell apart: the material class of each block
(``steel``, ``magnet``, ``copper``) and, for steel, whether its group turns with the rotor
(``rotor_groups``, from the model metadata) or moves (``moving_groups``). Stator teeth and yoke are one
steel block in the models this serves, so they are not separated. Air is left out: it mixes the air
gap with the outer air.

Per region: peak |B| (largest element value), the 99th percentile of |B| over elements, and the
area-weighted mean |B| = sum(|B| a) / sum(a) over the cross-section (not volume-weighted: for an
axisymmetric model the areas are r-z areas).
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

import numpy as np

REGION_LABELS = {"stator_steel": "stator iron", "rotor_steel": "rotor iron", "moving_steel": "moving iron",
                 "fixed_steel": "fixed iron", "steel": "iron / core", "magnet": "magnets", "copper": "coil copper"}


def element_areas(nodes: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Triangle areas in (model length unit)^2, positive whatever the orientation."""
    p = np.asarray(nodes, dtype=float)
    t = np.asarray(tri, dtype=np.int64)
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    return 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))


def region_of_block(cls: str | None, group: int, rotor: set[int], moving: set[int]) -> str | None:
    if cls == "steel":
        if rotor:
            return "rotor_steel" if group in rotor else "stator_steel"
        if moving:
            return "moving_steel" if group in moving else "fixed_steel"
        return "steel"
    if cls in ("magnet", "copper"):
        return cls
    return None


def region_b_stats(nodes: Any, tri: Any, B: Any, block: Any, blocks: Iterable[Any],
                   rotor_groups: Sequence[int] = (), moving_groups: Sequence[int] = ()) -> list[dict[str, Any]]:
    """[{region, label, peak_T, p99_T, mean_T, elements}] for every region class present, in the order of
    REGION_LABELS. ``blocks``: the field bundle's block table (objects or dicts with class and group)."""
    rotor, moving = {int(g) for g in rotor_groups}, {int(g) for g in moving_groups}
    regs = []
    for b in blocks:
        cls = b.get("class") if isinstance(b, dict) else b.cls
        grp = b.get("group") if isinstance(b, dict) else b.group
        regs.append(region_of_block(cls, int(grp or 0), rotor, moving))
    blk = np.asarray(block, dtype=np.int64)
    bmag = np.hypot(np.asarray(B, dtype=float)[:, 0], np.asarray(B, dtype=float)[:, 1])
    area = element_areas(nodes, tri)
    region = np.array([regs[i] if 0 <= i < len(regs) else None for i in blk], dtype=object)
    out = []
    for key, label in REGION_LABELS.items():
        sel = region == key
        n = int(sel.sum())
        if not n:
            continue
        m, a = bmag[sel], area[sel]
        out.append({"region": key, "label": label, "peak_T": float(m.max()), "p99_T": float(np.percentile(m, 99)),
                    "mean_T": float((m * a).sum() / a.sum()) if a.sum() > 0 else float(m.mean()), "elements": n})
    return out
