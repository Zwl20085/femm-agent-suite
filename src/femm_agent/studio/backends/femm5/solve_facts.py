"""Numbers read from the live FEMM 5 engine right after the base solve (the solution is loaded), for the
Output Data sheet. Each read is a handful of post-processor calls (milliseconds).

FEMM 5 behaviour relied on (docs/femm5-facts.md, build 06Oct2026; summarised in
docs/dev/studio-protocol.md, "FEMM facts this adapter relies on"):

* ``mo_getcircuitproperties(name)`` returns current, voltage drop and flux linkage of a circuit; the flux
  linkage includes turns and depth; for a time-harmonic solve the values are peak phasors.
* On a magnetostatic solve V / I of a circuit is its DC resistance and the block integral 4 (resistive
  loss) over the coils equals the sum of I^2 R over the circuits (measured on the SPM: 0.0229885 ohm,
  3.44828 W = 3/2 x 10^2 x 0.0229885 at iq = 10 A).
* Torque on the rotor: ``mo_gapintegral(<air-gap element>, 0)`` on a model with an air-gap element (the
  torque on the element's INNER side; minus that for a rotor on the outer side), else the weighted
  stress tensor block integral 22 on the rotor groups (about the origin, counter-clockwise positive).
* Force on a moving part: block integrals 18 / 19 on its groups.
"""
from __future__ import annotations

import math
from typing import Any

BI_LOSS = 4          # resistive losses (W)
BI_FX, BI_FY = 18, 19
BI_TORQUE = 22


def _c(z: Any) -> dict[str, float]:
    z = complex(z)
    return {"re": z.real, "im": z.imag}


def collect(link: Any, model_path: str, meta: dict) -> dict[str, Any]:
    """{problem, circuits [{name, current, voltage, flux (re/im), turns}], resistive_loss_W (DC only), torque
    {value_Nm, route, boundary|groups}, force {Fx_N, Fy_N, groups}, errors}. A read that fails is left out and
    its error kept in ``errors`` (absent means absent)."""
    from femm_agent import femfile
    from femm_agent.experiments_core import Ops, as_float

    ops = Ops(link)
    model = femfile.parse_file(model_path)
    out: dict[str, Any] = {"errors": {}}
    freq = float(model.frequency or 0.0)
    out["problem"] = {"type": model.problem_type, "frequency_Hz": freq, "units": model.units,
                      "depth": float(model.header.get("Depth") or 0.0), "precision": model.header.get("Precision"),
                      "min_angle_deg": model.header.get("MinAngle")}
    turns: dict[str, float] = {}
    for lab in model.block_labels():
        c = lab.get("circuit")
        if c:
            turns[c] = turns.get(c, 0.0) + abs(float(lab.get("turns") or 0.0))
    circuits = []
    for c in model.circuits():
        name = c.get("CircuitName")
        if not name:
            continue
        try:
            cp = ops.circuit(name)
            circuits.append({"name": name, "current": _c(cp["current"]), "voltage": _c(cp["voltage"]),
                             "flux": _c(cp["flux"]), "turns": turns.get(name, 0.0),
                             "series": int(c.get("CircuitType") or 0) == 1})
        except Exception as e:                       # noqa: BLE001 - recorded, the sheet leaves the row out
            out["errors"][f"circuit {name}"] = f"{type(e).__name__}: {e}"
    out["circuits"] = circuits
    if freq == 0 and circuits:
        try:
            out["resistive_loss_W"] = as_float(ops.block_integral(BI_LOSS))
        except Exception as e:                       # noqa: BLE001
            out["errors"]["resistive_loss"] = f"{type(e).__name__}: {e}"
    try:
        out["torque"] = _torque(ops, meta, as_float)
    except Exception as e:                           # noqa: BLE001
        out["errors"]["torque"] = f"{type(e).__name__}: {e}"
    motion = meta.get("motion") if isinstance(meta.get("motion"), dict) else None
    groups = [int(g) for g in (motion or {}).get("groups") or [] if isinstance(g, (int, float))]
    if groups:
        try:
            out["force"] = {"Fx_N": as_float(ops.block_integral(BI_FX, groups)),
                            "Fy_N": as_float(ops.block_integral(BI_FY, groups)), "groups": groups,
                            "direction": list((motion or {}).get("direction") or [])}
        except Exception as e:                       # noqa: BLE001
            out["errors"]["force"] = f"{type(e).__name__}: {e}"
    return out


def _torque(ops: Any, meta: dict, as_float) -> dict[str, Any] | None:
    if not meta.get("rotate_groups"):
        return None
    bdry = meta.get("air_gap_boundary")
    if (meta.get("rotor_method") == "age" or (meta.get("rotor_method") is None and bdry)) and bdry:
        side = "outer" if meta.get("air_gap_rotor_side") == "outer" else "inner"
        v = ops.rotor_gap_torque(str(bdry), side)
        return {"value_Nm": float(v), "route": "gap", "boundary": str(bdry), "side": side}
    groups = [int(g) for g in (meta.get("torque_groups") or meta.get("rotate_groups") or [])]
    v = as_float(ops.block_integral(BI_TORQUE, groups))
    if not math.isfinite(v):
        return None
    return {"value_Nm": float(v), "route": "wst", "groups": groups}
