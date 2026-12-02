"""Generate docs/templates/<name>.md (one page per registered template) and docs/templates/README.md.

    python scripts/gen_template_docs.py [--check]

Pure and offline: the parameter tables come from ``femm_agent.templates.describe`` (the same schema
the Studio form and the MCP tools use), the measured numbers from ``docs/images/gallery/headlines.json``
(written by ``scripts/make_gallery.py`` on a live FEMM 5) and from the validation notes below, each
with its source. ``--check`` exits 1 if a committed page differs from what the registry gives now
(``tests/test_template_docs.py`` runs the same comparison).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "templates"
GALLERY = ROOT / "docs" / "images" / "gallery"
HEADLINES = GALLERY / "headlines.json"
FACTS = "../femm5-facts.md"

FAMILY = {"pm-machine": "PM machines", "induction-machine": "Induction machines", "inductor": "Inductors",
          "transformer": "Transformers", "actuator": "Actuators", "conductor": "Conductors"}
FAMILY_ORDER = ["pm-machine", "induction-machine", "inductor", "transformer", "actuator", "conductor"]
GROUP_TITLE = {"geometry": "Geometry", "stator": "Stator", "rotor": "Rotor", "magnets": "Magnets", "winding": "Winding",
               "excitation": "Excitation", "materials": "Materials", "domain": "Domain", "mesh": "Mesh",
               "solver": "Solver"}

# ----------------------------------------------------------------------------- hand-written page content
# experiments: (MCP tool, Python function, what it gives). validation: (quantity, measured, criterion or
# reference, source). Every number here is copied from the named source; nothing is rounded up.

_ROT = [("femm_experiment_cogging", "experiments.cogging", "zero-current torque over one cogging period, harmonics"),
        ("femm_experiment_back_emf", "experiments.back_emf", "open-circuit flux linkage, EMF and THD per phase"),
        ("femm_experiment_torque_vs_angle", "experiments.torque_vs_angle",
         "torque under a dq drive, checked against 3/2 p (psi_d i_q - psi_q i_d)"),
        ("femm_experiment_inductance", "experiments.inductance", "psi_pm, Ld, Lq from d- and q-axis currents"),
        ("femm_experiment_dq_map", "experiments_dqmap.dq_map",
         "psi_d, psi_q and torque over an id-iq grid, position-averaged, with integrability and symmetry checks"),
        ("femm_experiment_efficiency_map", "experiments_dqmap.efficiency_map",
         "torque-speed envelope (MTPA, field weakening, MTPV) and an efficiency estimate with its doubts"),
        ("femm_animate_rotation", "animation.animate_rotation", "|B| and flux lines over a rotor sweep as a GIF"),
        ("femm_experiment_bh_check", "experiments.bh_check", "magnet operating points (demagnetisation margin)")]
_FORCE = [("femm_experiment_force_vs_position", "experiments.force_vs_position",
           "force on the moving part per step, checked against virtual work dW'/dx"),
          ("femm_experiment_inductance", "experiments.inductance", "self inductance from flux linkage")]
_FACTS_TPL = "docs/femm5-facts.md, \"Machine templates\" (tests/live/test_live_templates.py)"
_FACTS_DEV = "docs/femm5-facts.md, \"Induction, inductor, transformer and solenoid templates\" (tests/live/test_live_templates2.py)"
_FACTS_AGE = "docs/femm5-facts.md, \"Air-gap element with the rotor outside\" (tests/live/test_live_spm_outer_age.py)"
_FACTS_ENG = "docs/femm5-facts.md, \"Verified by the engineering build\", accuracy against analytic references"
_FACTS_SECTOR = "docs/femm5-facts.md, \"Sector models\""
_FACTS_DQ = "docs/femm5-facts.md, \"dq maps, torque-speed envelope and efficiency estimate\" (tests/live/test_live_efficiency_map.py)"

PAGES: dict[str, dict] = {
    "spm": {
        "cases": ["spm"], "gif": "spm_rotation.gif", "curve": ("spm_cogging.png", "Cogging torque over one period (31 steps)"),
        "experiments": _ROT,
        "validation": [
            ("cogging peak to peak, rotate-and-remesh vs air-gap element", "0.3824 vs 0.3835 N m", "two routes agree, 0.3 %", _FACTS_ENG),
            ("mean torque at i_q = 10 A, 0-30 deg", "1.425 N m", "3/2 p psi_d i_q from the FEM flux linkages = 1.428 N m (0.2 %)", _FACTS_ENG),
            ("back-EMF fundamental at 1000 rpm, rotate vs air-gap element", "9.973 vs 9.977 V", "0.04 %", _FACTS_ENG),
            ("PM flux linkage fundamental", "47.6 mWb", "flat-gap estimate 51.0 mWb", _FACTS_ENG),
            ("Ld / Lq", "0.427 / 0.421 mH", "SPM: Ld close to Lq; mutuals reciprocal to 0.4 %", _FACTS_ENG),
            ("1/2 and 1/4 sectors vs full machine (flux linkage, EMF, torque)", "within 0.05 % (inductance 0.12 %)",
             "scale rule x N / x 1", _FACTS_SECTOR),
            ("dq map (rotor_method age, 7 x 7): dq vs FEM torque; symmetry; integrability", "0.43 %; 0.051 %; 0.015 %",
             "2 %; 2 %; 5 % of L", _FACTS_DQ),
        ],
        "prompt": "Build the spm template with 36 slots and 6 poles, run cogging with the air-gap element and "
                  "back-EMF at 3000 rpm, and tell me whether the numbers pass the health checks.",
        "snippet_exp": 'r = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,\n'
                       '                       torque_groups=meta["torque_groups"], out_dir=out, restore_path=model)\n'
                       'print("cogging p-p", r["summary"]["peak_to_peak_Nm"], "N m", r["health_summary"]["verdict"])',
    },
    "ipm": {
        "cases": ["ipm_v", "ipm_flat"], "gif": "ipm_v_rotation.gif", "curve": ("ipm_v_cogging.png", "Cogging torque, V magnets"),
        "extra": ("ipm_v_efficiency_map.png", "Efficiency estimate over speed and torque (copper + iron loss, FEMM 5 example "
                  "coefficients; magnet eddy, PWM, AC copper, stray and mechanical loss neglected; see the result's doubts) and the MTPA / field-weakening trajectory, V magnets, "
                  "12 A peak, 170 V dc"),
        "experiments": _ROT,
        "validation": [
            ("mean torque, i_d 0 / i_q 10 A: FEM vs dq formula (V)", "3.53545 / 3.53508 N m", "+0.011 %", _FACTS_TPL),
            ("mean torque, i_d 0 / i_q 10 A: FEM vs dq formula (flat)", "2.20646 / 2.20639 N m", "+0.003 %", _FACTS_TPL),
            ("mean torque, i_d -10 / i_q 10 A (V; flat)", "4.44736 / 4.44734 N m; 2.97903 / 2.97924 N m",
             "+0.0004 %; -0.007 %", _FACTS_TPL),
            ("open-circuit psi fundamental, phase A (V; flat)", "0.117369 Wb; 0.0704972 Wb", "phase balance 0.02 %", _FACTS_TPL),
            ("Ld / Lq at i_d = +5, i_q = 5 A (V; flat)", "2.131 / 5.352 mH; 2.654 / 5.392 mH", "saliency Lq/Ld 2.51; 2.03", _FACTS_TPL),
            ("cogging period, peak to peak (V; flat)", "15 deg, 0.695 N m; 15 deg, 0.266 N m", "", _FACTS_TPL),
            ("psi_pm FEM / estimate (V; flat)", "0.951; 0.979", "tolerance 25 %", _FACTS_TPL),
            ("dq map (V, 7 x 7): dq vs FEM torque; symmetry; integrability", "0.081 %; 0.19 %; 0.0074 %",
             "2 %; 2 %; 5 % of L", _FACTS_DQ),
            ("efficiency map (V, 12 A, 170 V dc): base / max speed, peak torque, peak efficiency (ESTIMATE: copper + "
             "iron; magnet eddy, PWM, AC copper, stray and mechanical loss neglected)",
             "3566 / 5152 rpm, 4.434 N m, 96.3 % (estimate)",
             "iron-loss estimate 1.26 x a tooth-and-yoke hand estimate (factor 2)", _FACTS_DQ),
        ],
        "prompt": "Build an interior-PM motor with V magnets (ipm template, v_angle 110 deg), compute Ld and Lq at "
                  "id = -5 A, iq = 5 A and the torque-angle curve at 10 A, and check the torque against the dq formula.",
        "snippet_exp": 'r = experiments.torque_vs_angle(link, meta["rotate_groups"], start=0, stop=30, steps=13,\n'
                       '                               drive={**meta["drive"], "id": 0.0, "iq": 10.0}, method="age",\n'
                       '                               gap_boundary=meta["air_gap_boundary"], out_dir=out, restore_path=model)\n'
                       'c = next(c for c in r["health"] if c["name"] == "mean_torque_vs_dq")   # one period vs the dq formula\n'
                       'print(c["message"], r["health_summary"]["verdict"])',
    },
    "spm_outer": {
        "cases": ["spm_outer"], "gif": "spm_outer_rotation.gif", "curve": ("spm_outer_cogging.png", "Cogging torque over one period"),
        "experiments": _ROT,
        "validation": [
            ("mean torque at i_d 0 / i_q 10 A, air-gap element vs dq formula", "5.32365 vs 5.32360 N m", "+0.001 %", _FACTS_AGE),
            ("cogging peak to peak, air-gap element, gap mesh 0.35 / 0.2 / 0.1 mm", "0.5543 / 0.5376 / 0.5234 N m",
             "converges from above; torque vs virtual work 4.0-4.3 % RMS", _FACTS_AGE),
            ("open-circuit psi fundamental, phase A", "0.0710927 Wb", "phase balance 0.01 %", _FACTS_TPL),
            ("psi_pm FEM / estimate; gap B1 FEM / estimate", "0.969; 0.978", "tolerance 20 %; 15 %", _FACTS_TPL),
            ("dq map (7 x 7, gap_side outer): dq vs FEM torque; symmetry; integrability", "0.24 %; 0.34 %; 0.0084 %",
             "2 %; 2 %; 5 % of L", _FACTS_DQ),
        ],
        "prompt": "Build the outer-rotor spm_outer template with 18 slots and 16 poles, run back-EMF at 500 rpm and "
                  "cogging, and report the winding factor and the health verdict.",
        "snippet_exp": 'r = experiments.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=31,\n'
                       '                       method="age", gap_boundary=meta["air_gap_boundary"], gap_side="outer",\n'
                       '                       out_dir=out, restore_path=model)\n'
                       'print("cogging p-p", r["summary"]["peak_to_peak_Nm"], "N m", r["health_summary"]["verdict"])',
    },
    "induction": {
        "cases": ["induction"], "curve": ("induction_torque_slip.png", "Torque vs slip at constant current"),
        "experiments": [("femm_experiment_torque_vs_slip", "experiments_induction.torque_vs_slip",
                         "torque, bar loss, flux linkage and power factor per slip; air-gap power balance checked")],
        "validation": [
            ("T w_sync s / bar loss - 1, s = 0.005 ... 1", "+3.13 % ... -4.38 %", "5 %", _FACTS_DEV),
            ("torque from flux linkages / from bar loss - 1", "0.005 % (s <= 0.1) to 0.05 % (s = 1)", "route agreement", _FACTS_DEV),
            ("peak torque, slip at peak; T(s = 0) / peak", "2.4803 N m at s = 0.03; 0.35 %", "< 1 %, one maximum", _FACTS_DEV),
            ("bar currents: one bar; sum over 28 bars (s = 0.05)", "124.07 A; 0.010 A", "sum ~0", _FACTS_DEV),
            ("psi_A at s -> 0, FEM / L_m I", "0.971", "15 %", _FACTS_DEV),
            ("phase flux spread at s = 1: one rotor position; 4 positions averaged", "18.5 %; 0.71 %", "3 % (averaged)", _FACTS_DEV),
        ],
        "notes": ("Model assumptions (from the template description): time-harmonic at the slip frequency with the "
                  "rotor at standstill (rotor frame), current-fed, bars shorted by ideal end rings "
                  "(`end_ring_factor` lumps an end-ring resistance into the bars), skew and end leakage neglected. "
                  "Every stator space harmonic sees the fundamental's slip in this frozen-rotor model; the air-gap "
                  "power balance drifts to -4.4 % at s = 1 (cause not isolated, see the facts file)."),
        "prompt": "Build the induction template with copper bars (58 MS/m), sweep torque vs slip from 0 to 1 at 6 A, "
                  "average over rotor positions above s = 0.2 and give me the breakdown torque and slip.",
        "snippet_exp": 'r = experiments_induction.torque_vs_slip(link, None, **meta["slip_test"], out_dir=out, restore_path=model)\n'
                       'print("peak torque", r["summary"]["peak_torque_Nm"], "N m at s =", r["summary"]["slip_at_peak"])',
    },
    "inductor_ei": {
        "cases": ["inductor_ei"], "curve": ("inductor_ei_L_of_I.png", "Secant inductance vs current (M-19 core)"),
        "experiments": [("femm_experiment_inductance", "experiments.inductance",
                         "L(I) with `currents=[...]` (secant and incremental), or the matrix at one current")],
        "validation": [
            ("W / (1/2 L I^2) - 1 and W' / W - 1, linear:2000 core, 1 A", "5e-14 / 6e-14 and 0", "0.1 %", _FACTS_DEV),
            ("L / estimate, gap 'center' / 'all' (linear core)", "5.788 / 5.975 mH = 0.969; 3.361 / 3.351 mH = 1.003", "15 %", _FACTS_DEV),
            ("L without fringing / L", "0.815 / 0.724", "fringing matters", _FACTS_DEV),
            ("L secant at 1 / 5 / 10 / 15 / 20 / 30 A, M-19", "5.955 / 6.035 / 5.595 / 4.254 / 3.404 / 2.463 mH",
             "falls with I", _FACTS_DEV),
        ],
        "prompt": "Build a gapped EI inductor with a 0.5 mm gap in all three legs and 60 turns, plot L(I) up to "
                  "saturation and compare the small-current inductance with the reluctance estimate.",
        "snippet_exp": 'it = meta["inductance_test"]\n'
                       'r = experiments.inductance(link, it["circuits"], currents=it["currents"], out_dir=out, restore_path=model)\n'
                       'print(r["summary"]["L_secant_H"], r["health_summary"]["verdict"])',
    },
    "transformer": {
        "cases": ["transformer"], "extra": ("transformer_field_short_circuit.png", "Short circuit: the leakage field between the windings"),
        "experiments": [("femm_experiment_inductance", "experiments.inductance",
                         "self and mutual inductances (use a linear core for reciprocal mutuals)")],
        "validation": [
            ("open circuit psi2 / psi1 / (N2 / N1) - 1, shell / core type", "-0.016 % / -0.031 %", "1 %", _FACTS_DEV),
            ("leakage 2W / I1^2 vs window formula, shell / core type", "0.12021 / 0.11729 mH = 1.025; 0.11605 / 0.11804 mH = 0.983",
             "10 % / 15 %", _FACTS_DEV),
            ("M12 / M21 - 1 and coupling k, linear:2000 core (shell; core)", "7e-14, 0.9996; -3e-13, 0.9994", "0.5 %", _FACTS_DEV),
        ],
        "notes": ("With a library steel the secant mutual inductances are not reciprocal at equal test current "
                  "(M12 / M21 = 0.69 at 0.1 A on the M-19 shell core): one current in either winding is not the same "
                  "ampere-turns (M12(0.1 A) = M21(0.05 A): reciprocal at equal ampere-turns). The inductance "
                  "experiment therefore reports `mutual_reciprocity` as informational for a nonlinear core, a hard "
                  "check only for a linear one. Use `core='linear:2000'` for a reciprocal matrix."),
        "prompt": "Build a core-type transformer with 200 / 20 turns, check the open-circuit turns ratio, then short "
                  "the secondary and give me the leakage inductance against the window formula.",
        "snippet_exp": 'ops = Ops(link)\n'
                       'ops.set_current("secondary", meta["short_circuit_secondary_current"])   # ampere-turn balance\n'
                       'ops.solve()\n'
                       'w = float(ops.block_integral(2))                                       # magnetic energy (J)\n'
                       'print("leakage", 2 * w / meta["current_primary"] ** 2, "H vs", meta["estimate"]["leakage_inductance_H"])',
        "snippet_import": "from femm_agent.experiments_core import Ops",
    },
    "solenoid": {
        "cases": ["solenoid"], "curve": ("solenoid_force_stroke.png", "Pull force vs gap: stress tensor and virtual work"),
        "experiments": _FORCE,
        "validation": [
            ("WST force at the 2 mm gap / magnetic-circuit estimate", "2.4610 / 2.3079 N = 1.066", "25 %", _FACTS_DEV),
            ("WST vs virtual work over 2.0 -> 0.4 mm, 0.2 mm steps", "3.64 % RMS of the peak (28.99 N)", "5 % RMS", _FACTS_DEV),
            ("force along the stroke", "2.46, 2.92, 3.50, 4.34, 5.55, 7.40, 10.48, 16.31, 28.99 N", "rising", _FACTS_DEV),
        ],
        "prompt": "Build the solenoid template with 600 turns at 0.5 A and a 3 mm stroke, plot the force-stroke "
                  "curve and tell me where the steel starts to saturate.",
        "snippet_exp": 'r = experiments.force_vs_position(link, meta["motion"]["groups"], dy=0.2, steps=9,\n'
                       '                                 out_dir=out, restore_path=model)\n'
                       'print("force at start", r["summary"]["force_at_start_N"], "N", r["health_summary"]["verdict"])',
    },
    "ccore": {
        "cases": ["ccore"],
        "experiments": _FORCE,
        "validation": [
            ("gap flux density", "0.238 T", "mu0 N I / (2g + l_fe/mu_r) = 0.2405 T (fringing)", _FACTS_ENG),
            ("energy = coenergy = 1/2 L I^2 (linear)", "0.0149452 J", "identity, 0.00 %", _FACTS_ENG),
            ("force at 1 mm; WST vs virtual work over 1-3 mm", "-9.74 N; 1.6 % RMS", "2 B^2 A / 2 mu0 = -9.21 N", _FACTS_ENG),
            ("inductance", "7.47 mH", "4.81 mH without fringing and leakage (a reference, not a target)", _FACTS_ENG),
        ],
        "prompt": "Build a C-core actuator with a 1.5 mm gap and 300 turns at 1 A, sweep the force from 1.5 to 3.5 mm "
                  "and compare it with the magnetic-circuit formula.",
        "snippet_exp": 'r = experiments.force_vs_position(link, [1], dy=0.25, steps=9, out_dir=out, restore_path=model)\n'
                       'print(r["summary"], r["health_summary"]["verdict"])',
    },
    "coilgun": {
        "cases": ["coilgun"],
        "experiments": _FORCE,
        "validation": [
            ("thick-solenoid centre field (no slug)", "0.2305 T", "closed form 0.2289 T (+0.7 %)", _FACTS_ENG),
            ("WST force vs virtual work along z", "5 % RMS", "", _FACTS_ENG),
        ],
        "prompt": "Build the coilgun template, move the slug from z = -1 in to +1 in in 0.1 in steps and plot the "
                  "axial force.",
        "snippet_exp": 'r = experiments.force_vs_position(link, [1], dy=0.1, steps=21, out_dir=out, restore_path=model)\n'
                       'print(r["summary"], r["health_summary"]["verdict"])',
    },
    "round_wire": {
        "cases": ["round_wire"],
        "experiments": [("femm_experiment_ac_sweep", "experiments_sweeps.ac_sweep",
                         "R(f) and L(f) against the exact Bessel internal impedance; power balance")],
        "validation": [
            ("R(f) vs exact Bessel internal impedance", "0.0 % at 1-100 Hz, 0.1 % at 1 kHz, 0.4 % at 3 kHz, 1.3 % at 10 kHz",
             "0.25 mm mesh, skin depth 0.66 mm at 10 kHz", _FACTS_ENG),
            ("L_dc", "0.509 uH", "0.5105 uH", _FACTS_ENG),
            ("1/2 Re(V conj I) vs block-integral total losses", "0.00 %", "identity", _FACTS_ENG),
        ],
        "notes": ("The A = 0 circle at 10 x the wire radius is the return conductor by design, not a truncated open "
                  "boundary, so `outer_boundary_far_enough` does not describe this model. The template says so in its "
                  "metadata (`health_not_applicable`); the health check, the Studio and the gallery pass it on, and the "
                  "rule is listed as not applicable with that reason (10.4 % of max B at the boundary, a FAIL "
                  "without it)."),
        "prompt": "Sweep the round_wire template from 1 Hz to 10 kHz and compare R(f) with the Bessel solution; does "
                  "the input power match the losses?",
        "snippet_exp": 'from femm_agent.experiments_core import Ops\n'
                       'c = Ops(link).circuit("wire")\n'
                       'print("R at 50 Hz", (c["voltage"] / c["current"]).real, "ohm")',
    },
}


# ----------------------------------------------------------------------------- rendering

def _num(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _range(q: dict) -> str:
    if q.get("choices"):
        s = " / ".join(f"`{c}`" for c in q["choices"])
    elif q["type"] == "bool":
        s = "true / false"
    elif q["type"] == "str":
        s = "material name"
    else:
        lo, hi = q.get("min"), q.get("max")
        if lo is not None and hi is not None:
            s = f"{'>' if q.get('exclusive_min') else '>='} {_num(lo)}, <= {_num(hi)}"
        elif lo is not None:
            s = f"{'>' if q.get('exclusive_min') else '>='} {_num(lo)}"
        elif hi is not None:
            s = f"<= {_num(hi)}"
        else:
            s = "any"
    if q.get("nullable"):
        s += ", or null"
    return s


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def parameter_tables(d: dict) -> str:
    """Markdown parameter tables of one template, one per display group, straight from describe()."""
    out = []
    for grp in d["groups"]:
        out.append(f"**{GROUP_TITLE.get(grp, grp.title())}**\n")
        out.append("| Parameter | Unit | Default | Range | Description |")
        out.append("|---|---|---|---|---|")
        for q in d["parameters"]:
            if q["group"] != grp:
                continue
            default = f"`{q['default']}`" if isinstance(q["default"], str) else _num(q["default"])
            out.append(f"| `{q['name']}` | {_cell(q['unit'])} | {default} | {_cell(_range(q))} | {_cell(q['description'])} |")
        out.append("")
    return "\n".join(out)


def _headlines() -> dict:
    return json.loads(HEADLINES.read_text(encoding="utf-8")) if HEADLINES.is_file() else {}


def _fmt_list(xs, unit=""):
    return ", ".join(f"{x:g}" for x in xs) + (f" {unit}" if unit else "")


def _health_text(h: dict) -> str:
    c = h.get("health_checks") or {}
    s = f"{h['health_verdict']}: {c.get('passed', '?')} rules pass, {c.get('failed', '?')} fail"
    if h.get("health_failing"):
        s += f" ({', '.join(h['health_failing'])})"
    inc = h.get("health_inconclusive") or {}
    if inc:
        s += "; " + ", ".join(f"{k} {v}" for k, v in sorted(inc.items()))
    return s


def gallery_rows(case: str, h: dict) -> list[tuple[str, str]]:
    """(quantity, value) rows of one gallery case, as measured by scripts/make_gallery.py."""
    rows = [("mesh elements", f"{h['elements']}"), ("|B| max in the model", f"{h['B_max_T']:g} T"),
            ("femm_health_check", _health_text(h))]
    if "cogging" in h:
        c = h["cogging"]
        rows.append((f"cogging peak to peak ({c['steps']} steps, {METHOD.get(c['method'], c['method'])})",
                     f"{c['peak_to_peak_Nm']:g} N m, period {c['period_deg']:g} deg, verdict {c['verdict']}"))
    if "animation" in h:
        a = h["animation"]
        rows.append(("rotation animation", f"{a['frames']} static solves over {a['electrical_period_deg']:g} deg "
                                           f"(one electrical period), open circuit, "
                                           f"{METHOD.get(a['method'], a['method'])}"))
    if "torque_vs_slip" in h:
        t = h["torque_vs_slip"]
        rows.append(("peak torque, slip at peak", f"{t['peak_torque_Nm']:g} N m at s = {t['slip_at_peak']:g}"))
        rows.append(("slips solved", _fmt_list(t["slips"]) + f"; verdict {t['verdict']}"))
    if "L_of_I" in h:
        t = h["L_of_I"]
        rows.append(("currents", _fmt_list(t["currents_A"], "A")))
        rows.append(("L secant", _fmt_list(t["L_secant_mH"], "mH") + f"; verdict {t['verdict']}"))
        rows.append(("reluctance estimate (ideal iron)", f"{t['estimate_mH_ideal_iron']:g} mH"))
    if "force_stroke" in h:
        t = h["force_stroke"]
        rows.append(("gap", _fmt_list(t["gap_mm"], "mm")))
        rows.append(("force, stress tensor", _fmt_list(t["F_wst_N"], "N")))
        rows.append(("force, virtual work", _fmt_list(t["F_virtual_work_N"], "N")))
        rows.append(("force at the built gap / estimate", f"{t['F_at_built_gap_N']:g} / {t['estimate_N']:g} N = "
                                                         f"{t['F_over_estimate']:g}; verdict {t['verdict']}"))
    if "transformer" in h:
        t = h["transformer"]
        rows.append(("open-circuit psi2 / psi1 / (N2 / N1) - 1", f"{t['open_circuit_ratio_error'] * 100:.3g} %"))
        rows.append(("leakage inductance 2W / I1^2 / window formula",
                     f"{t['leakage_H'] * 1e3:g} / {t['leakage_estimate_H'] * 1e3:g} mH = {t['leakage_over_estimate']:g}"))
    if "ccore" in h:
        t = h["ccore"]
        rows.append(("gap |B| at the probe / estimate", f"{t['gap_B_T']:g} / {t['gap_B_estimate_T']:g} T"))
        rows.append(("inductance / no-fringing formula", f"{t['L_H'] * 1e3:g} / {t['L_estimate_no_fringing_H'] * 1e3:g} mH"))
    if "coilgun" in h:
        t = h["coilgun"]
        rows.append(("inductance", f"{t['L_H'] * 1e3:g} mH"))
        rows.append(("coil current density", f"{t['J_A_per_mm2']:g} A/mm^2"))
    if "round_wire" in h:
        t = h["round_wire"]
        rows.append((f"AC resistance at {t['frequency_Hz']:g} Hz / Bessel", f"{t['R_ohm']:g} / {t['R_bessel_ohm']:g} ohm "
                                                                          f"({t['R_diff'] * 100:+.2g} %)"))
    return rows


METHOD = {"age": "air-gap element", "rotate": "rotate and re-mesh"}
CASE_TITLE = {"ipm_v": "layout 'v' (default)", "ipm_flat": "layout 'flat'"}


def snippet(name: str, page: dict, d: dict) -> str:
    imports = "from femm_agent import diagnostics, experiments, experiments_induction, ipc, templates"
    extra = page.get("snippet_import")
    lines = ["from pathlib import Path", "", imports]
    if extra:
        lines.append(extra)
    lines += ["", f'out = Path("{name}-run").resolve()', "out.mkdir(exist_ok=True)", f'model = (out / "{name}.fem").as_posix()',
              "link = ipc.launch(port=ipc.pick_free_port())          # headless FEMM 5 engine", "try:",
              f'    meta = templates.build(link, "{name}", model)     # defaults; pass name=value to change any parameter',
              '    link.call("mi_analyze", 1)', '    link.call("mi_loadsolution")',
              '    hc = diagnostics.run(link, model, not_applicable=meta.get("health_not_applicable"))',
              '    print("health", hc["summary"]["verdict"])']
    lines += ["    " + ln for ln in page["snippet_exp"].split("\n")]
    lines += ["finally:", "    link.close()                                       # the engine exits with it"]
    return "\n".join(lines)


def render_page(name: str) -> str:
    from femm_agent import templates

    d = templates.describe(name)
    page = PAGES[name]
    heads = _headlines()
    run = heads.get("_run", {})
    L = [f"# {d['title']}", "",
         f"Template `{name}` · family {FAMILY.get(d['family'], d['family'])} · units: {d['units']} · "
         f"[all templates](README.md)", "", d["description"], ""]
    for case in page["cases"]:
        cap = f" ({CASE_TITLE[case]})" if case in CASE_TITLE else ""
        L.append(f'<img src="../images/gallery/{case}_geometry.png" width="49%" alt="{name}{cap}: geometry with the main '
                 f'parameters"> <img src="../images/gallery/{case}_field.png" width="49%" alt="{name}{cap}: |B| and flux lines">')
        L.append("")
    L.append("<sub>Left: the default model as built by FEMM, drawn from the same preview the Studio shows, with the "
             "main parameters. Right: |B| and flux lines of the solved model.</sub>")
    L.append("")
    if page.get("gif"):
        L += [f'<img src="../images/gallery/{page["gif"]}" width="420" alt="{name}: rotor turning through one electrical '
              f'period, |B| and flux lines">', "",
              "<sub>One electrical period at open circuit: each frame is a separate magnetostatic solve at that rotor "
              "angle (not a transient simulation), on a fixed colour scale.</sub>", ""]
    if page.get("curve"):
        L += [f'<img src="../images/gallery/{page["curve"][0]}" width="560" alt="{page["curve"][1]}">', "",
              f"<sub>{page['curve'][1]}.</sub>", ""]
    if page.get("extra"):
        L += [f'<img src="../images/gallery/{page["extra"][0]}" width="420" alt="{page["extra"][1]}">', "",
              f"<sub>{page['extra'][1]}.</sub>", ""]
    L += ["## Parameters", "",
          "Lengths are in the problem units above. Every parameter has a default; pass only the ones you change. "
          "`templates.validate` checks types, ranges and the template's geometry rules before FEMM is touched.", "",
          parameter_tables(d)]
    if d["aliases"]:
        L += ["Aliases: " + ", ".join(f"`{a}` for `{t}`" for a, t in d["aliases"].items()) + ".", ""]
    L += ["## What the build returns", "", _cell(d["returns"]) + ".", "",
          "## Experiments that apply", "", "| MCP tool | Python | What you get |", "|---|---|---|"]
    for tool, fn, what in page["experiments"]:
        L.append(f"| `{tool}` | `{fn}` | {what} |")
    L += ["", "Every model also gets `femm_health_check` (`diagnostics.run`) and a field map (`femm_plot_field`).", ""]
    L += ["## Validation", "", "Measured on FEMM 5 with the suite; the source of each line is given.", "",
          "| Quantity | Measured | Reference or criterion | Source |", "|---|---|---|---|"]
    for q, m, c, s in page["validation"]:
        L.append(f"| {_cell(q)} | {_cell(m)} | {_cell(c)} | {_cell(s)} |")
    L.append("")
    if any(c in heads for c in page["cases"]):
        L += [f"Gallery run at the defaults (`scripts/make_gallery.py`, suite {run.get('suite_version', '?')}, "
              f"{run.get('femm_version') or 'FEMM 5'}, {run.get('date', '')}; numbers in "
              "[`headlines.json`](../images/gallery/headlines.json)):", ""]
        for case in page["cases"]:
            if case not in heads:
                continue
            if len(page["cases"]) > 1:
                L += [f"*{CASE_TITLE.get(case, case)}*", ""]
            L += ["| Quantity | Value |", "|---|---|"]
            L += [f"| {_cell(q)} | {_cell(v)} |" for q, v in gallery_rows(case, heads[case])]
            L.append("")
    if page.get("notes"):
        L += ["**Limits of this model.** " + page["notes"], ""]
    L += ["## Use it", "", "Python (needs FEMM 5 installed):", "", "```python", snippet(name, page, d), "```", "",
          f"MCP: `femm_template_build(name=\"{name}\", params={{...}})`, then the experiments above. "
          f"FEMM Studio: pick *{d['title']}* in the template list.", "",
          "Ask an agent:", "", f"> *{page['prompt']}*", ""]
    return "\n".join(L)


def render_index() -> str:
    from femm_agent import templates

    heads = _headlines()
    L = ["# Template gallery", "",
         "Parametric FEMM 5 models you can build in one call (`templates.build` in Python, `femm_template_build` "
         "over MCP, or the template list in FEMM Studio). Each page lists every parameter with its unit, default and "
         "range, what the build returns, the experiments that apply and the validation numbers with their source.",
         "", "| | Template | Family | What it is |", "|---|---|---|---|"]
    by_family = sorted(templates.list_templates(), key=lambda t: (FAMILY_ORDER.index(t["family"])
                                                                  if t["family"] in FAMILY_ORDER else 99))
    for t in by_family:
        case = PAGES[t["name"]]["cases"][0]
        img = f'<img src="../images/gallery/{case}_geometry.png" width="160" alt="{t["name"]} geometry">' \
            if case in heads or (GALLERY / f"{case}_geometry.png").is_file() else ""
        L.append(f"| {img} | [`{t['name']}`]({t['name']}.md) | {FAMILY.get(t['family'], t['family'])} | {_cell(t['summary'])} |")
    L += ["", "Generated by `scripts/gen_template_docs.py` from the template registry; "
              "`tests/test_template_docs.py` fails when a page no longer matches it.", ""]
    return "\n".join(L)


def expected_files() -> dict[Path, str]:
    from femm_agent import templates

    files = {DOCS / "README.md": render_index()}
    for name in templates.TEMPLATES:
        files[DOCS / f"{name}.md"] = render_page(name)
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="compare with the committed pages instead of writing")
    args = ap.parse_args(argv)
    files = expected_files()
    stale = []
    for path, text in files.items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    if stale:
        print("out of date:", ", ".join(stale), "(run python scripts/gen_template_docs.py)", file=sys.stderr)
        return 1
    print(f"{'checked' if args.check else 'wrote'} {len(files)} pages in {DOCS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
