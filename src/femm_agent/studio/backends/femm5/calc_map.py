"""Output Data rules for the summaries of the femm_agent calculations (pure).

One rule list per calculation id: (regex over the flattened summary key, Row | Skip), first match wins
(``output_rules``). Units are those of femm_agent's key suffixes (``_Nm`` N*m, ``_Wb`` Wb, ...) or of the
quantity the femm_agent docstring states for the key; a display factor (H -> mH, fraction -> %) is
stated in the row's note. ``C`` matches a circuit name. Every recorded summary key of every femm5
template is covered by tests/test_studio_output_map.py (tests/fixtures/femm5_calc_summaries.json).
"""
from __future__ import annotations

from ..output_rules import Row, Skip

C = r"([A-Za-z0-9_]+)"
N = r"(\d+)"
PATH = Skip("a file path on this machine (the job folder has the file)")
SIB = Skip("used in the label of its sibling row")
MS = "mesh_solver"

_METHOD = (r"method", Row(MS, "rotor motion method (rotate = rotate and re-mesh, age = air-gap element)", graded=False))
_NOTE = (r"note", Row("other", "note", graded=False))

RULES: dict[str, list[tuple[str, Row | Skip]]] = {
    "cogging": [
        (r"peak_to_peak_Nm", Row("torque", "cogging torque, peak to peak", "N*m")),
        (r"rms_Nm", Row("torque", "cogging torque, RMS", "N*m")),
        (r"period_deg", Row("torque", "cogging period (mechanical)", "deg")),
        (r"lcm_Q_2p", Row("winding", "LCM(slots, poles): cogging periods per revolution", graded=False)),
        (rf"harmonics\[{N}\]\.amplitude_Nm", Row("torque", "cogging harmonic, {sib:order_per_rev} per revolution, amplitude",
                                                  "N*m")),
        (rf"harmonics\[{N}\]\.order_per_(period|rev)", SIB),
        _METHOD,
    ],
    "back_emf": [
        (r"rpm", Row("operating_point", "speed (back-EMF test)", "rpm", graded=False)),
        (r"electrical_frequency_Hz", Row("operating_point", "electrical frequency at the back-EMF speed", "Hz",
                                         graded=False)),
        (rf"psi_fundamental_Wb\.{C}", Row("flux_voltage", "PM flux linkage, fundamental peak, phase {0}", "Wb")),
        (rf"emf_fundamental_peak_V\.{C}", Row("flux_voltage", "back-EMF fundamental, peak, phase {0}", "V")),
        (rf"emf_fundamental_rms_V\.{C}", Row("flux_voltage", "back-EMF fundamental, RMS, phase {0}", "V")),
        (rf"emf_thd\.{C}", Row("flux_voltage", "back-EMF THD, phase {0}", "%", 100.0,
                               "THD = sqrt(sum of harmonic amplitudes^2, orders >= 2) / fundamental")),
        (rf"ke_V_per_rad_s\.{C}", Row("flux_voltage", "EMF constant ke (fundamental peak per mechanical rad/s), "
                                      "phase {0}", "V/(rad/s)")),
        (r"emf_line_line_peak_V", Row("flux_voltage", "line-line back-EMF, peak", "V")),
        (r"emf_line_line_fundamental_V", Row("flux_voltage", "line-line back-EMF, fundamental peak", "V")),
        (rf"harmonics_phase1\[{N}\]\.amplitude_V", Row("flux_voltage", "back-EMF harmonic {sib:order}, peak, first phase",
                                                       "V", note="order 0 is the mean")),
        (rf"harmonics_phase1\[{N}\]\.order", SIB),
    ],
    "torque_vs_angle": [
        (r"mean_torque_Nm", Row("torque", "mean torque over the sweep (trapezoidal)", "N*m")),
        (r"max_torque_Nm", Row("torque", "max torque over the sweep", "N*m")),
        (r"min_torque_Nm", Row("torque", "min torque over the sweep", "N*m")),
        (r"peak_to_peak_Nm", Row("torque", "torque ripple, peak to peak", "N*m")),
        (r"angle_at_max_deg", Row("torque", "rotor angle at max torque", "deg")),
        _METHOD,
    ],
    "inductance_dq": [
        (r"Ld_H", Row("inductance", "Ld (d-axis, secant from the d case)", "mH", 1e3)),
        (r"Lq_H", Row("inductance", "Lq (q-axis, secant from the q case)", "mH", 1e3)),
        (r"saliency_Lq_over_Ld", Row("inductance", "saliency Lq / Ld")),
        (r"psi_pm_Wb", Row("flux_voltage", "PM flux linkage psi_pm (dq, zero current)", "Wb")),
        (r"torque_dq_at_id_iq_Nm", Row("torque", "torque from the dq formula at (i_d, i_q)", "N*m")),
        (r"torque_dq_at_iq_Nm", Row("torque", "torque from the dq formula at (0, i_q)", "N*m")),
        (r"torque_fem_at_id_iq_Nm", Row("torque", "FEM torque at (i_d, i_q)", "N*m")),
        (r"torque_fem_at_iq_Nm", Row("torque", "FEM torque at (0, i_q)", "N*m")),
        (rf"cases\.{C}\.(id|iq)", Row("inductance", "inductance test case {0}: {1}", "A", graded=False)),
        (rf"cases\.{C}\.(psi_d|psi_q)", Row("inductance", "inductance test case {0}: {1}", "Wb")),
        (rf"cases\.{C}\.torque", Row("inductance", "inductance test case {0}: FEM torque", "N*m")),
    ],
    "dq_map": [
        (r"psi_pm_Wb", Row("flux_voltage", "PM flux linkage psi_pm (map, zero current)", "Wb")),
        (r"Ld_incremental_at_0_H", Row("inductance", "Ld incremental at zero current (map)", "mH", 1e3)),
        (r"Lq_incremental_at_0_H", Row("inductance", "Lq incremental at zero current (map)", "mH", 1e3)),
        (r"saliency_Lq_over_Ld", Row("inductance", "saliency Lq / Ld (map)")),
        (r"characteristic_current_A", Row("operating_point", "characteristic current psi_pm / Ld", "A")),
        (r"mtpa_gamma_deg_at_i_max", Row("operating_point", "MTPA current angle at i_max (from the q axis)", "deg")),
        (r"mtpa_id_at_i_max_A", Row("operating_point", "MTPA i_d at i_max", "A")),
        (r"mtpa_iq_at_i_max_A", Row("operating_point", "MTPA i_q at i_max", "A")),
        (r"mtpa_torque_at_i_max_Nm", Row("torque", "MTPA torque at i_max (map)", "N*m")),
        (rf"grid\[{N}\]", Row(MS, "map grid points along axis {0} (0 = i_d, 1 = i_q)", graded=False)),
        (rf"angles_deg\[{N}\]", Row(MS, "map rotor position {0}", "deg", graded=False)),
        (r"positions", Row(MS, "rotor positions averaged per map point", graded=False)),
        (r"planned_solves", Row(MS, "solves planned for the map", graded=False)),
        (r"map_npz", PATH),
        _METHOD,
    ],
    "efficiency_map": [
        (r"peak_torque_Nm", Row("torque", "peak torque on the envelope", "N*m")),
        (r"mtpa_torque_at_i_max_Nm", Row("torque", "MTPA torque at i_max (efficiency map)", "N*m")),
        (r"mtpa_gamma_deg_at_i_max", Row("operating_point", "MTPA current angle at i_max (efficiency map)", "deg")),
        (r"base_speed_rpm", Row("operating_point", "base speed (corner of the envelope)", "rpm")),
        (r"max_speed_rpm", Row("operating_point", "max reachable speed", "rpm")),
        (r"speed_max_rpm", Row("operating_point", "top speed of the map", "rpm", graded=False)),
        (r"max_speed_note", Row("operating_point", "max speed note", graded=False)),
        (r"max_power_W", Row("operating_point", "max shaft power on the envelope", "kW", 1e-3)),
        (r"i_max_A", Row("operating_point", "current limit i_max (peak)", "A", graded=False)),
        (r"v_dc_V", Row("operating_point", "DC link voltage", "V", graded=False)),
        (r"v_max_V", Row("operating_point", "phase voltage limit (peak)", "V", graded=False)),
        (r"voltage_limit", Row("operating_point", "voltage limit rule", graded=False)),
        (r"pole_pairs", Row("winding", "pole pairs", graded=False)),
        (r"psi_pm_Wb", Row("flux_voltage", "PM flux linkage psi_pm (efficiency map)", "Wb")),
        (r"peak_efficiency", Row("losses", "peak efficiency (ESTIMATE)", "%", 100.0)),
        (r"peak_efficiency_at\.speed_rpm", Row("losses", "speed at peak efficiency", "rpm")),
        (r"peak_efficiency_at\.torque_Nm", Row("losses", "torque at peak efficiency", "N*m")),
        (r"estimate", Row("losses", "efficiency is an estimate", graded=False)),
        (r"loss_model", Row("losses", "loss model", graded=False)),
        (r"neglected_losses", Row("losses", "losses not in the model", graded=False)),
        (r"iron_loss_coefficients", Row("losses", "iron loss coefficients", graded=False)),
        (r"iron_loss_coefficients\.(\w+)", Row("losses", "iron loss coefficient {0}", graded=False)),
        (r"r_phase_ohm", Row("winding", "phase resistance used for the copper loss", "ohm",
                             note="DC estimate from the template geometry unless given (r_phase_source)")),
        (r"r_phase_source", Row("winding", "phase resistance source", graded=False)),
        (r"r_phase_estimate\.conductor_area_mm2", Row("winding", "conductor area (resistance estimate)", "mm^2")),
        (r"r_phase_estimate\.end_length_mm", Row("winding", "end-turn length per end (resistance estimate)", "mm")),
        (r"r_phase_estimate\.mean_turn_mm", Row("winding", "mean turn length (resistance estimate)", "mm")),
        (r"r_phase_estimate\.end_winding_share", Row("winding", "end-winding share of the resistance", "%", 100.0)),
        (r"r_phase_estimate\.(assumptions|note)", Row("winding", "resistance estimate: {0}", graded=False)),
        (r"speeds", Row(MS, "speed points of the map", graded=False)),
        (r"torque_levels", Row(MS, "torque levels of the map", graded=False)),
        (r"points", Row(MS, "operating points evaluated", graded=False)),
        (r"planned_solves", Row(MS, "solves planned for the flux map", graded=False)),
        (r"map", Row(MS, "flux map origin", graded=False)),
        (r"torque_source", Row(MS, "torque source of the map (dq formula or FEM)", graded=False)),
        (r"map_npz", PATH),
        _METHOD,
    ],
    "animation": [
        (r"B_max_T", Row("flux_density", "|B| max over the animation frames", "T")),
        (r"torque_mean_Nm", Row("torque", "mean torque over the animation frames", "N*m")),
        (r"frames", Row(MS, "animation frames", graded=False)),
        (r"A_source", Row(MS, "animation potential source", graded=False)),
        _METHOD, _NOTE,
    ],
    "force_vs_position": [
        (r"force_at_start_N", Row("torque", "force along the motion at the built position", "N")),
        (r"force_at_end_N", Row("torque", "force along the motion at the last position", "N")),
        (r"max_abs_force_N", Row("torque", "max |force| along the motion", "N")),
        (rf"direction\[{N}\]", Row("operating_point", "motion direction component {0} (0 = x, 1 = y)",
                                   graded=False)),
        (r"position_units", Row("operating_point", "position unit", graded=False)),
    ],
    "inductance": [
        (rf"self_H\.{C}", Row("inductance", "self inductance, {0}", "mH", 1e3)),
        (rf"L_matrix_H\[{N}\]\[{N}\]", Row("inductance", "inductance matrix L[{0}][{1}] (order of the circuits list)",
                                          "mH", 1e3)),
        (r"circuits", Row("inductance", "inductance matrix circuits, in matrix order", graded=False)),
        (r"linear_no_pm", Row("inductance", "linear model without magnets (L independent of current)", graded=False)),
    ],
    "inductance_vs_current": [
        (rf"L_secant_H\.{C}\[{N}\]", Row("inductance", "secant inductance {0} at current point {1}", "mH", 1e3)),
        (rf"L_incremental_H\.{C}\[{N}\]", Row("inductance", "incremental inductance {0} at current point {1}", "mH",
                                              1e3)),
        (rf"currents_A\[{N}\]", Row("operating_point", "L(I) test current {0}", "A", graded=False)),
        (rf"psi_at_zero_Wb\.{C}", Row("flux_voltage", "flux linkage of {0} at zero current", "Wb")),
        (r"circuits", Row("inductance", "L(I) circuits", graded=False)),
        (r"linear_no_pm", Row("inductance", "linear model without magnets", graded=False)),
        _NOTE,
    ],
    "torque_vs_slip": [
        (r"peak_torque_Nm", Row("torque", "breakdown (peak) torque", "N*m")),
        (r"slip_at_peak", Row("torque", "slip at peak torque")),
        (r"synchronous_speed_rpm", Row("operating_point", "synchronous speed", "rpm", graded=False)),
        (r"omega_sync_rad_s", Skip("the synchronous speed row in rpm states the same number")),
        (r"current_A_peak", Row("operating_point", "phase current (peak, constant over the sweep)", "A", graded=False)),
        (r"frequency_Hz", Row("operating_point", "supply frequency", "Hz", graded=False)),
        (r"pole_pairs", Row("winding", "pole pairs", graded=False)),
        (rf"rotor_angles_deg\[{N}\]", Row(MS, "rotor position averaged {0}", "deg", graded=False)),
        (r"slip_zero_solved_at", Row(MS, "slip used for the s = 0 point", graded=False)),
        (r"notes", Row("other", "torque vs slip notes", graded=False)),
    ],
}


def rules_for(calc_id: str) -> list[tuple[str, Row | Skip]]:
    return RULES.get(calc_id, [])
