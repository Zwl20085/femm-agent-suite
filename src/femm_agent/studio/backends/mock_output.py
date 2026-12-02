"""Output Data of a mock job: the same sheet shape as the FEMM 5 backend, every number SYNTHETIC.

The mock has no solver: its "solve" numbers are made-up constants of ``mock_model`` (labelled
"(synthetic)"), its field statistics are computed for real from the synthetic field arrays, and its
calculation summaries go through the same rule mechanism as FEMM 5 (``output_rules``).
"""
from __future__ import annotations

import math
from typing import Any

from ..protocol import schema
from ..protocol.schema import OutputData
from . import mock_model as mm
from .base import build_output_data
from .output_rules import Row, empty_group_hints, map_summary, rule_groups

R_PHASE_SYNTHETIC_OHM = 0.05      # made-up phase resistance of the mock machine (no conductor is modelled)
SYN = " (synthetic)"

RULES: dict[str, list[tuple[str, Row]]] = {
    "cogging": [(r"peak_to_peak_Nm", Row("torque", "cogging torque, peak to peak" + SYN, "N*m")),
                (r"period_deg", Row("torque", "cogging period" + SYN, "deg"))],
    "back_emf": [(r"emf_peak_V", Row("flux_voltage", "back-EMF peak, phase A" + SYN, "V")),
                 (r"emf_rms_V", Row("flux_voltage", "back-EMF RMS, phase A" + SYN, "V")),
                 (r"thd_pct", Row("flux_voltage", "back-EMF THD, phase A" + SYN, "%")),
                 (r"psi_peak_Wb", Row("flux_voltage", "flux linkage peak, phase A" + SYN, "Wb")),
                 (r"rpm", Row("operating_point", "speed (back-EMF test)", "rpm", graded=False))],
    "torque_vs_angle": [(r"peak_torque_Nm", Row("torque", "peak torque" + SYN, "N*m")),
                        (r"angle_at_peak_deg", Row("torque", "current angle at peak torque" + SYN, "deg")),
                        (r"current_A", Row("operating_point", "phase current amplitude (torque vs angle)", "A", graded=False)),
                        (r"psi_m_Wb", Row("flux_voltage", "PM flux linkage psi_m (synthetic constant)", "Wb")),
                        (r"Ld_H", Row("inductance", "Ld (synthetic constant)", "mH", 1e3)),
                        (r"Lq_H", Row("inductance", "Lq (synthetic constant)", "mH", 1e3))],
}
OPTION_UNITS = {"rpm": "rpm", "current": "A"}


def mock_output_data(job_id: str, res: dict, m: mm.Machine, offered: list[dict]) -> OutputData:
    items: list[tuple[str, dict[str, Any]]] = []
    v = res.get("verdict")

    def add(group: str, key: str, label: str, value: Any, unit: str = "", source: str = "model", **kw: Any) -> None:
        items.append((group, {"key": key, "label": label, "value": value, "unit": unit, "source": source, **kw}))

    add("operating_point", "model.current", "phase current amplitude", m.current, "A")
    for oid, x in (res.get("experiments") or {}).items():
        for name, val in (x.get("options") or {}).items():
            add("operating_point", f"{oid}.option.{name}", f"{oid.replace('_', ' ')}: {name}", val,
                OPTION_UNITS.get(name, ""), f"calculation:{oid}", note="option of the run")
    psi = mm.phase_flux_linkage(m)
    total = 0.0
    for ph in ("A", "B", "C"):
        add("operating_point", f"solve.circuit.{ph}.current", f"circuit {ph}: current (synthetic)", m.current, "A",
            "solve", note="the mock's circuit current (made up)")
        add("flux_voltage", f"solve.circuit.{ph}.flux", f"circuit {ph}: flux linkage amplitude (synthetic)", psi, "Wb",
            "solve", verdict=v, note="mock_model.phase_flux_linkage (made-up machine constant)")
        p = m.current ** 2 * R_PHASE_SYNTHETIC_OHM
        total += p
        add("losses", f"derived.circuit.{ph}.P_cu", f"circuit {ph}: copper loss (synthetic)", p, "W", "derived",
            formula="P = I^2 R with the made-up R of the mock", verdict=v)
    add("winding", "model.R_phase", "phase resistance (synthetic constant)", R_PHASE_SYNTHETIC_OHM, "ohm")
    add("losses", "derived.P_cu_total", "copper loss, all circuits (synthetic)", total, "W", "derived",
        formula="sum over circuits of I^2 R", verdict=v)
    f = res.get("field") or {}
    add("flux_density", "field.B_max_T", "|B| max over elements (synthetic field)", f.get("B_max_T"), "T", "solve",
        verdict=v)
    add("flux_density", "field.B_p99_T", "|B| 99th percentile (synthetic field)", f.get("B_p99_T"), "T", "solve",
        verdict=v)
    for r in f.get("regions") or []:
        for k, lab in (("peak_T", "peak"), ("p99_T", "99th percentile"), ("mean_T", "area-weighted mean")):
            add("flux_density", f"field.region.{r['region']}.{k}", f"|B| {lab}, {r['label']} (synthetic field)", r[k],
                "T", "solve", verdict=v, note=f"{r['elements']} elements; mean = sum(|B| a) / sum(a)")
    add("winding", "model.depth_mm", "active (stack) length", m.depth, "mm")
    add("winding", "model.slots", "slots", m.slots)
    add("winding", "model.poles", "poles", m.poles)
    add("winding", "model.turns_per_slot", "turns per slot", m.turns_per_slot)
    add("winding", "model.turns_per_phase", "turns in series per phase", m.slots * m.turns_per_slot // 6)
    add("winding", "model.q", "slots per pole per phase q", m.slots / (3 * m.poles))
    for name, cls in mm.MATERIALS.items():
        if cls in ("steel", "magnet", "copper"):
            add("materials", f"material.{cls}", f"{cls} material", name)
    add("mesh_solver", "field.elements", "mesh elements", f.get("elements"), "", "mesh")
    add("mesh_solver", "field.nodes", "mesh nodes", f.get("nodes"), "", "mesh")
    add("mesh_solver", "solve_s", "solve time (synthetic delay)", res.get("solve_s"), "s", "solve")
    hs = (res.get("health") or {}).get("summary") or {}
    if hs.get("verdict"):
        add("mesh_solver", "health.verdict", "model health (mock checks)", hs["verdict"], "", "solve",
            verdict=hs["verdict"])
    for oid, x in (res.get("experiments") or {}).items():
        items += map_summary(oid, x.get("summary") or {}, RULES.get(oid, []), x.get("verdict")).items
    present = {g for g, r in items if r.get("value") is not None and not (isinstance(r["value"], float)
                                                                           and not math.isfinite(r["value"]))}
    hints = empty_group_hints(present, offered, {k: rule_groups(r) for k, r in RULES.items()},
                              set(res.get("experiments") or {}), schema.OUTPUT_GROUPS)
    return build_output_data(job_id, "mock", True, items, hints)
