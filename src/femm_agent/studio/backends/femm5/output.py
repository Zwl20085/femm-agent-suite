"""Output Data of a FEMM 5 job (pure apart from importing femm_agent's pure modules).

Sources, in the order of the sheet: the base solve read live after ``mi_loadsolution`` (``solve_facts``),
the health check facts, the field bundle (|B| per region class), the template metadata (model facts and
the template's analytic estimates), the calculation summaries (``calc_map``), and rows derived from
those with their formula. Every row says where it came from (schema 1.1 source vocabulary).
"""
from __future__ import annotations

import math
from typing import Any

from ...protocol import schema
from ...protocol.schema import OutputData
from ..base import build_output_data
from ..output_rules import Row, Skip, empty_group_hints, map_summary, rule_groups
from . import calc_map

PATH = calc_map.PATH
MS = "mesh_solver"

HEALTH_RULES: list[tuple[str, Row | Skip]] = [
    (r"model|solution", PATH),
    (r"elements", Row(MS, "mesh elements (engine)", graded=False)),
    (r"nodes", Row(MS, "mesh nodes (engine)", graded=False)),
    (r"B_max_T", Row("flux_density", "|B| max over elements (mo_getallb, health check)", "T")),
    (r"min_angle_deg", Row(MS, "smallest triangle angle", "deg", graded=False)),
    (r"nonlinear", Row("materials", "non-linear (B-H curve) material used", graded=False)),
    (r"has_magnets", Row("materials", "permanent magnets present", graded=False)),
    (r"frequency_Hz", Skip("the same number as the model's solver frequency row (solve.problem.frequency_Hz)")),
    (r"energy_J", Row("flux_voltage", "stored magnetic energy W (block integral 2, all blocks)", "J")),
    (r"coenergy_J", Row("flux_voltage", "magnetic coenergy W' (block integral 17, all blocks)", "J")),
    (r"torque_rotor_Nm", Row("torque", "rotor WST torque (health check)", "N*m")),
    (r"torque_stator_Nm", Row("torque", "stator WST torque (health check)", "N*m")),
    (r"torque_gap\[(\w+)\]_Nm", Row("torque", "torque on the inner side of air-gap element {0} (health check)", "N*m")),
    (r"force_N\[(\d)\]", Row("torque", "force on the health-check group, component {0} (0 = x, 1 = y)", "N")),
    (r"P_in_W", Row("losses", "input power 1/2 Re(V conj I), all circuits (health check)", "W")),
    (r"P_loss_W", Row("losses", "total losses, block integral 6 (health check)", "W")),
]

ESTIMATE_RULES: list[tuple[str, Row | Skip]] = [
    (r"tolerance\..*", Skip("tolerance used to grade the estimate against FEM")),
    (r"(notes|Br_source)", Row("other", "analytic estimate: {0}", graded=False)),
    (r"Br_T", Row("materials", "magnet remanence Br", "T")),
    (r"mu_r", Row("materials", "magnet recoil permeability mu_r")),
    (r"carter", Row("flux_density", "Carter factor (estimate)")),
    (r"gap_B_T", Row("flux_density", "air-gap flux density, flat top (estimate)", "T")),
    (r"gap_B1_peak_T", Row("flux_density", "air-gap flux density, fundamental peak (estimate)", "T")),
    (r"pole_arc_fraction", Row("winding", "pole arc fraction (estimate input)")),
    (r"turns_per_phase", Row("winding", "series turns per phase", graded=False)),
    (r"winding_factor", Row("winding", "fundamental winding factor (estimate input)")),
    (r"psi_pm_peak_Wb", Row("flux_voltage", "PM flux linkage, fundamental peak (estimate)", "Wb")),
    (r"cogging_period_deg", Row("torque", "cogging period (estimate)", "deg")),
    (r"emf_peak_V_at_1000rpm", Row("flux_voltage", "back-EMF peak at 1000 rpm (estimate)", "V")),
    (r"force_N", Row("torque", "force (estimate)", "N")),
    (r"inductance_H", Row("inductance", "inductance (estimate)", "mH", 1e3)),
    (r"psi_phase_peak_Wb_at_s0", Row("flux_voltage", "phase flux linkage at s -> 0 (estimate)", "Wb")),
]

_UNIT_OPT = {"1": "", "-": "", "degC": "", "": ""}


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _offers(meta: dict) -> list[dict]:
    try:
        from ... import offers

        return offers.offers(meta)
    except Exception:                       # noqa: BLE001 - no hints rather than no sheet
        return []


def _solve_rows(sf: dict, verdict: str | None) -> list[tuple[str, dict]]:
    items: list[tuple[str, dict]] = []
    freq = float((sf.get("problem") or {}).get("frequency_Hz") or 0.0)
    dc = freq == 0
    tot, n_r = 0.0, 0
    for c in sf.get("circuits") or []:
        n = c["name"]
        i, v, psi = (complex(c[k]["re"], c[k]["im"]) for k in ("current", "voltage", "flux"))
        base = {"source": "solve", "verdict": verdict}
        amp = "" if dc else " (peak phasor amplitude)"
        items.append(("operating_point", {**base, "key": f"solve.circuit.{n}.current", "label": f"circuit {n}: current{amp}",
                                          "value": i.real if dc else abs(i), "unit": "A", "verdict": None,
                                          "note": "mo_getcircuitproperties"}))
        items.append(("flux_voltage", {**base, "key": f"solve.circuit.{n}.flux", "label": f"circuit {n}: flux linkage{amp}",
                                       "value": psi.real if dc else abs(psi), "unit": "Wb",
                                       "note": "mo_getcircuitproperties; includes turns and depth (2D, no end turns)"}))
        items.append(("flux_voltage", {**base, "key": f"solve.circuit.{n}.voltage",
                                       "label": f"circuit {n}: voltage drop{amp}", "value": v.real if dc else abs(v),
                                       "unit": "V", "note": "mo_getcircuitproperties" + (
                                           ": resistive drop of the 2D conductors at DC" if dc else "")}))
        if c.get("turns"):
            items.append(("winding", {"key": f"solve.circuit.{n}.turns", "label": f"circuit {n}: turns (sum of |turns| "
                                      "over its block labels)", "value": c["turns"], "source": "model"}))
        if dc and i.real != 0:
            r = v.real / i.real
            p = v.real * i.real
            tot += p
            n_r += 1
            items.append(("winding", {"key": f"derived.circuit.{n}.R_dc", "label": f"circuit {n}: DC resistance of the "
                                      "2D conductors", "value": r, "unit": "ohm", "source": "derived",
                                      "formula": "R = V / I (magnetostatic solve, I != 0)", "verdict": verdict,
                                      "note": "active length only (depth); end turns are not in a 2D model"}))
            items.append(("losses", {"key": f"derived.circuit.{n}.P_cu", "label": f"circuit {n}: copper loss (2D conductors)",
                                     "value": p, "unit": "W", "source": "derived", "formula": "P = V I = I^2 R (DC)",
                                     "verdict": verdict}))
    if n_r:
        items.append(("losses", {"key": "derived.P_cu_total", "label": "copper loss, all circuits (2D conductors)",
                                 "value": tot, "unit": "W", "source": "derived", "formula": "sum over circuits of I^2 R",
                                 "verdict": verdict}))
    if _num(sf.get("resistive_loss_W")):
        items.append(("losses", {"key": "solve.resistive_loss_W", "label": "resistive loss, block integral 4 (all blocks)",
                                 "value": sf["resistive_loss_W"], "unit": "W", "source": "solve", "verdict": verdict}))
    t = sf.get("torque")
    if t and _num(t.get("value_Nm")):
        how = (f"mo_gapintegral({t['boundary']!r}, 0), rotor on the {t['side']} side" if t["route"] == "gap"
               else f"weighted stress tensor (block integral 22) on groups {t['groups']}")
        items.append(("torque", {"key": "solve.torque_Nm", "label": "torque on the rotor at the built position",
                                 "value": t["value_Nm"], "unit": "N*m", "source": "solve", "verdict": verdict,
                                 "note": how + "; counter-clockwise positive"}))
    f = sf.get("force")
    if f:
        for k, lab in (("Fx_N", "x"), ("Fy_N", "y")):
            if _num(f.get(k)):
                items.append(("torque", {"key": f"solve.force.{k}", "label": f"force on the moving part, {lab}",
                                         "value": f[k], "unit": "N", "source": "solve", "verdict": verdict,
                                         "note": f"block integral {18 if lab == 'x' else 19} on groups {f['groups']}"}))
    pr = sf.get("problem") or {}
    for key, label, unit in (("type", "problem type", ""), ("frequency_Hz", "solver frequency", "Hz"),
                             ("units", "length unit", ""), ("precision", "solver precision", ""),
                             ("min_angle_deg", "mesher minimum angle", "deg")):
        if pr.get(key) is not None and not isinstance(pr.get(key), (dict, list)):
            items.append((MS, {"key": f"solve.problem.{key}", "label": label, "value": pr[key], "unit": unit,
                               "source": "model"}))
    return items


def _model_rows(meta: dict) -> list[tuple[str, dict]]:
    items: list[tuple[str, dict]] = []
    for key, label, unit in (("current", "coil current of the built model", "A"),):
        if _num(meta.get(key)):
            items.append(("operating_point", {"key": f"model.{key}", "label": label, "value": meta[key], "unit": unit,
                                              "source": "model"}))
    if _num(meta.get("depth_mm")):
        items.append(("winding", {"key": "model.depth_mm", "label": "active (stack) length", "value": meta["depth_mm"],
                                  "unit": "mm", "source": "model"}))
    for key, label in (("slots", "slots"), ("poles", "poles"), ("pole_pairs", "pole pairs"),
                       ("turns_per_slot", "turns per slot"), ("turns", "turns"), ("layers", "winding layers"),
                       ("coil_span", "coil span (slots)")):
        if _num(meta.get(key)):
            items.append(("winding", {"key": f"model.{key}", "label": label, "value": meta[key], "source": "model"}))
    w = meta.get("winding") if isinstance(meta.get("winding"), dict) else {}
    for key, label in (("q", "slots per pole per phase q"), ("kw1", "fundamental winding factor kw1"),
                       ("method", "winding layout"), ("slot_offset_deg", "slot offset")):
        if w.get(key) is not None and not isinstance(w[key], (dict, list)):
            items.append(("winding", {"key": f"winding.{key}", "label": label, "value": w[key], "source": "model",
                                      "unit": "deg" if key.endswith("_deg") else ""}))
    for h, kw in sorted((w.get("kw") or {}).items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
        if _num(kw) and str(h) != "1":
            items.append(("winding", {"key": f"winding.kw.{h}", "label": f"winding factor, harmonic {h}", "value": kw,
                                      "source": "model"}))
    for key, label in (("steel", "steel"), ("magnet", "magnet"), ("iron", "core material")):
        if isinstance(meta.get(key), str):
            items.append(("materials", {"key": f"model.{key}", "label": label, "value": meta[key], "source": "model"}))
    items.extend(_resistance_estimate(meta))
    return items


def _resistance_estimate(meta: dict) -> list[tuple[str, dict]]:
    if not (meta.get("slots") and meta.get("turns_per_slot") and isinstance(meta.get("parameters"), dict)):
        return []
    try:
        from femm_agent import experiments_dqmap, performance

        w = experiments_dqmap.winding_from_template(meta)
        r = performance.phase_resistance(**{k: v for k, v in w.items() if k != "note"})
    except Exception:                       # noqa: BLE001 - metadata without the slot geometry: no estimate
        return []
    return [("winding", {"key": "estimate.R_phase_dc", "label": "phase resistance, DC estimate (fill 0.45, 20 C)",
                         "value": r["R_ohm"], "unit": "ohm", "source": "estimate",
                         "note": f"{r['assumptions']}; {w['note']}"})]


def _field_rows(f: dict, verdict: str | None) -> list[tuple[str, dict]]:
    items: list[tuple[str, dict]] = []
    for key, label in (("bundle_B_max_T", "|B| max over elements (field bundle)"),
                       ("B_p99_T", "|B| 99th percentile over elements")):
        if _num(f.get(key)):
            items.append(("flux_density", {"key": "field.B_max_T" if key == "bundle_B_max_T" else "field.B_p99_T",
                                           "label": label, "value": f[key], "unit": "T", "source": "solve",
                                           "verdict": verdict, "note": "curl of the nodal A in the .ans (planar) or "
                                           "mo_getallb (axisymmetric)"}))
    for r in (f.get("bundle_info") or {}).get("regions") or []:
        for k, lab in (("peak_T", "peak"), ("p99_T", "99th percentile"), ("mean_T", "area-weighted mean")):
            items.append(("flux_density", {"key": f"field.region.{r['region']}.{k}", "label": f"|B| {lab}, {r['label']}",
                                           "value": r[k], "unit": "T", "source": "solve", "verdict": verdict,
                                           "note": f"{r['elements']} elements of the field bundle; mean = sum(|B| a) / sum(a)"}))
    for key, label in (("elements", "mesh elements"), ("nodes", "mesh nodes")):
        if _num(f.get(key)):
            items.append((MS, {"key": f"field.{key}", "label": label, "value": f[key], "source": "mesh"}))
    return items


def femm_output_data(job_id: str, res: dict) -> OutputData:
    """Output Data of a FEMM 5 job: only numbers the job produced or the model states."""
    items: list[tuple[str, dict]] = []
    meta = res.get("meta") or {}
    verdict = res.get("verdict")
    offered = _offers(meta)
    spec = {o["id"]: {x["name"]: x for x in o.get("options") or []} for o in offered}
    opt_items: list[tuple[str, dict]] = []       # the options of the run, after the computed operating-point rows
    for oid, x in (res.get("experiments") or {}).items():
        for name, v in (x.get("options") or {}).items():
            o = (spec.get(oid) or {}).get(name) or {}
            unit = _UNIT_OPT.get(o.get("unit", ""), o.get("unit", ""))
            label = f"{oid.replace('_', ' ')}: {o.get('label') or name}" + (" (deg C)" if o.get("unit") == "degC" else "")
            opt_items.append(("operating_point", {"key": f"{oid}.option.{name}", "label": label, "value": v, "unit": unit,
                                              "source": f"calculation:{oid}", "note": "option of the run"}))
    items += _model_rows(meta)
    items += _solve_rows(res.get("solve_facts") or {}, verdict)
    items += _field_rows(res.get("field") or {}, verdict)
    probe = res.get("probe") or {}
    if _num(probe.get("B_T")):
        items.append(("flux_density", {"key": "probe.B_T", "label": "|B| at the gap probe point", "value": probe["B_T"],
                                       "unit": "T", "source": "solve", "verdict": verdict, "note": "mo_getpointvalues"}))
    hs = (res.get("health") or {}).get("summary") or {}
    if hs.get("verdict"):
        items.append((MS, {"key": "health.verdict", "label": "model health", "value": hs["verdict"], "source": "solve",
                           "verdict": hs["verdict"]}))
    items += [(g, {**r, "source": "solve"}) for g, r in
              map_summary("health", (res.get("health") or {}).get("facts") or {}, HEALTH_RULES, verdict).items]
    est = meta.get("estimate") if isinstance(meta.get("estimate"), dict) else {}
    items += [(g, {**r, "source": "estimate", "verdict": None, "key": r["key"].replace("estimate.", "estimate.model.", 1)})
              for g, r in map_summary("estimate", est, ESTIMATE_RULES, None).items]
    for e in res.get("estimates") or []:
        if _num(e.get("diff_pct")) and e.get("key"):
            items.append(("other", {"key": f"derived.estimate.{e['key']}.diff_pct",
                                    "label": f"FEM vs estimate, {e.get('label') or e['key']}", "value": e["diff_pct"],
                                    "unit": "%", "source": "derived", "verdict": e.get("verdict"),
                                    "formula": "|FEM - estimate| / |estimate| x 100",
                                    "note": f"FEM {e.get('fem')}, estimate {e.get('analytic')} {e.get('unit') or ''}"}))
    for oid, x in (res.get("experiments") or {}).items():
        rules = calc_map.rules_for(oid)
        v = x.get("verdict")
        items += map_summary(oid, x.get("summary") or {}, rules, v).items
        full = (x.get("full_machine") or {}).get("summary")
        if full:
            items += map_summary(oid, full, rules, v, prefix="full.", label_suffix=" (full machine)").items
        s = x.get("summary") or {}
        if oid == "torque_vs_angle" and _num(s.get("peak_to_peak_Nm")) and _num(s.get("mean_torque_Nm")) \
                and s["mean_torque_Nm"] != 0:
            items.append(("torque", {"key": "derived.torque_ripple_pct", "label": "torque ripple, peak to peak / |mean|",
                                     "value": 100.0 * s["peak_to_peak_Nm"] / abs(s["mean_torque_Nm"]), "unit": "%",
                                     "source": "derived", "formula": "100 x peak_to_peak_Nm / |mean_torque_Nm| "
                                     "(torque vs angle)", "verdict": v}))
    items += opt_items
    if _num(res.get("solve_s")):
        items.append((MS, {"key": "solve_s", "label": "mesh and solve time", "value": res["solve_s"], "unit": "s",
                           "source": "solve"}))
    present = {g if g in schema.OUTPUT_GROUP_IDS else "other" for g, r in items if r.get("value") is not None}
    hints = empty_group_hints(present, offered, {o["id"]: rule_groups(calc_map.rules_for(o["id"])) for o in offered},
                              set(res.get("experiments") or {}), schema.OUTPUT_GROUPS)
    return build_output_data(job_id, "femm5", False, items, hints)
