"""The air gap of a machine from builder metadata (pure): ``ModelView.air_gap`` (schema 1.2).

Builders that draw a rotating machine about the origin state their radii in ``radii_mm`` (femm_agent's
templates and benchmarks, the mock): ``bore`` is the stator surface that faces the gap. With the rotor inside
(``air_gap_rotor_side`` 'inner' or not stated) the gap runs from the largest drawn radius below ``bore`` (the
rotor or magnet surface) to ``bore``; with the rotor outside ('outer', femm_agent's ``spm_outer``) from ``bore``
to the smallest drawn radius above it. The air-gap element annulus (``age_inner`` / ``age_outer``) and the
sliding radius lie inside the gap and do not bound it. ``probe_gap_radius_mm`` is the builder's own probe radius;
without it the probe is the middle of the gap. Anything that does not fit (no ``bore``, nothing on the rotor
side, a probe outside the gap) gives None: absent, never guessed.
"""
from __future__ import annotations

import math
from typing import Any

INSIDE_GAP = ("age_inner", "age_outer", "sliding")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def air_gap_from_meta(meta: dict[str, Any] | None, unit: str) -> dict[str, Any] | None:
    """``{unit, inner, outer, probe, source}`` in millimetres, or None. ``unit`` is the geometry's length unit
    string; the metadata radii are millimetres, so any other unit gives None (no conversion is guessed)."""
    if not isinstance(meta, dict) or unit not in ("millimeters", "mm"):
        return None
    radii = meta.get("radii_mm")
    if not isinstance(radii, dict):
        return None
    bore = _num(radii.get("bore"))
    drawn = {k: _num(v) for k, v in radii.items() if k != "bore" and k not in INSIDE_GAP}
    drawn = {k: v for k, v in drawn.items() if v is not None and v > 0}
    if bore is None or bore <= 0:
        return None
    if meta.get("air_gap_rotor_side") == "outer":
        above = {k: v for k, v in drawn.items() if v > bore}
        if not above:
            return None
        key = min(above, key=above.get)
        inner, outer, src = bore, above[key], f"radii_mm: bore {bore:g} to {key} {above[key]:g} (rotor outside)"
    else:
        below = {k: v for k, v in drawn.items() if v < bore}
        if not below:
            return None
        key = max(below, key=below.get)
        inner, outer, src = below[key], bore, f"radii_mm: {key} {below[key]:g} to bore {bore:g}"
    probe = _num(meta.get("probe_gap_radius_mm"))
    if probe is not None:
        if not inner <= probe <= outer:
            return None
        src += f"; probe_gap_radius_mm {probe:g}"
    else:
        probe = (inner + outer) / 2
        src += "; probe in the middle of the gap"
    return {"unit": unit, "inner": inner, "outer": outer, "probe": probe, "source": src}
