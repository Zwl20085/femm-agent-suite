"""FEMM 5 solution -> field bundle.

Source: the solution file (``.ans``) read by ``femm_agent.femfile``: node table (x, y, A, ...), element
table (0-based nodes, block-label index, ...), the model's block labels, materials and circuits.

What the bundle gets, per case (verified facts from docs/femm5-facts.md, "Solution
files"; anything else is marked absent with the reason):

* planar magnetics: ``A`` = column 2 of the node table (Wb/m; real part for time-harmonic), ``B`` =
  element-constant curl of that A (``femfile.element_b_planar``: Bx = dA/dy, By = -dA/dx with
  coordinates in metres), which the facts record as matching ``mo_getallb`` to print precision;
* axisymmetric magnetics: ``B`` from the live engine's ``mo_getallb`` (the facts record that the .ans
  element order is the ``mo_getallelements`` order); ``A`` is left out, because what the .ans stores
  for axisymmetric problems (A or r*A) has not been measured on FEMM 5;
* other physics (electrostatics, heat flow, current flow): refused (no B field).

The air-gap element band is not meshed into the element table, so it is empty in the bundle.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from ...protocol.fields import b_stats, field_arrays, write_field
from ...protocol.schema import Block, FieldSetMeta
from ..region_stats import region_b_stats

UNIT_SYMBOL = {"millimeters": "mm", "centimeters": "cm", "meters": "m", "inches": "in", "mils": "mil",
               "micrometers": "um"}


def block_table(model: Any) -> tuple[Block, ...]:
    """One block per block label of the model, in label order (the element table's label index)."""
    from ...geometry import material_class

    mats = {m.get("BlockName"): m for m in model.materials()}
    out = []
    for i, lab in enumerate(model.block_labels()):
        turns = lab.get("turns")
        out.append(Block(i, lab.get("material"), material_class(mats.get(lab.get("material")), lab.get("material"),
                                                                lab.get("circuit")),
                         lab.get("circuit") or None, int(lab.get("group") or 0),
                         float(turns) if isinstance(turns, (int, float)) and not isinstance(turns, bool) else None))
    return tuple(out)


def build_field_bundle(ans_path: str | Path, out_path: str | Path,
                       live_b: Callable[[], np.ndarray] | None = None, rotor_groups: Sequence[int] = (),
                       moving_groups: Sequence[int] = ()) -> dict[str, Any]:
    """Parse ``ans_path`` and write the field bundle to ``out_path``. ``live_b`` returns the engine's
    element B (M, 2) and is called for axisymmetric problems only. Returns a summary with timings and
    ``regions``: |B| statistics per region class (``region_stats.region_b_stats`` on the bundle arrays,
    ``rotor_groups`` / ``moving_groups`` from the model metadata)."""
    from femm_agent import femfile

    t0 = time.perf_counter()
    model = femfile.parse_file(ans_path)
    if model.physics != "magnetics":
        raise ValueError(f"field bundle: {model.physics} solutions have no B field (magnetics only)")
    nodes_tab = model.nodes()
    el = model.elements()
    t_parse = time.perf_counter() - t0
    if nodes_tab.ndim != 2 or nodes_tab.shape[1] < 3 or el.ndim != 2 or el.shape[1] < 4:
        raise ValueError("field bundle: the solution has no node / element table")
    blocks = block_table(model)
    lab = el[:, 3].astype(np.int64)
    block = np.where((lab >= 0) & (lab < len(blocks)), lab, -1)
    absent: dict[str, str] = {}
    notes = ["the air-gap element band (if any) is not part of the FEMM element table and is empty here"]
    A = None
    if model.problem_type == "planar":
        B = model.element_b_planar()
        A = nodes_tab[:, 2]
        source = "FEMM 5 .ans: nodal A; B = curl A per element (femfile.element_b_planar)"
    else:
        if live_b is None:
            raise ValueError("field bundle: an axisymmetric solution needs the engine's element B (mo_getallb)")
        B = np.asarray(live_b(), dtype=float).reshape(-1, 2)
        if len(B) != len(el):
            raise ValueError(f"field bundle: mo_getallb returned {len(B)} elements, the .ans has {len(el)}")
        absent["A"] = "axisymmetric: what the .ans stores for A (A or r*A) is not verified on FEMM 5"
        source = "FEMM 5 .ans mesh; B from mo_getallb (element order = .ans order)"
    freq = float(model.frequency or 0.0)
    if freq:
        notes.append("time-harmonic solution: A and B are the real parts")
    arrays = field_arrays(nodes_tab[:, :2], el[:, :3], B, block, A)
    bmax, bp99 = b_stats(arrays["B"])
    depth = model.header.get("Depth")
    unit = UNIT_SYMBOL.get(str(model.units).lower(), str(model.units))
    meta = FieldSetMeta(length_unit=unit, problem_type=model.problem_type, n_nodes=len(arrays["nodes"]),
                        n_elements=len(arrays["triangles"]), blocks=blocks, B_max_T=bmax, B_p99_T=bp99,
                        source=source, synthetic=False,
                        depth=float(depth) if isinstance(depth, (int, float)) and model.problem_type == "planar" else None,
                        depth_unit=unit if model.problem_type == "planar" else "", frequency_Hz=freq,
                        field_part="real", absent=absent, notes=tuple(notes))
    t1 = time.perf_counter()
    nbytes = write_field(out_path, arrays, meta)
    t_write = time.perf_counter() - t1
    regions = region_b_stats(arrays["nodes"], arrays["triangles"], arrays["B"], arrays["block"], blocks,
                             rotor_groups, moving_groups)
    return {"bytes": nbytes, "B_max_T": bmax, "B_p99_T": bp99, "elements": meta.n_elements, "nodes": meta.n_nodes,
            "absent": absent, "regions": regions, "length_unit": unit, "problem_type": model.problem_type,
            "frequency_Hz": freq, "depth": meta.depth, "parse_s": round(t_parse, 4), "write_s": round(t_write, 4),
            "total_s": round(time.perf_counter() - t0, 4)}
