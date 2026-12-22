# Health rules: formulas, defaults, usual causes of failure

All rules live in `femm_agent.health` (pure functions, unit tested). `femm_check_rule(rule, args)`
runs any of the ones listed here on your own numbers.

| Rule (`femm_check_rule` name) | Formula / test | Default tolerance | Usual cause of a FAIL |
|---|---|---|---|
| `energy_consistency` | W = 1/2 sum I_k psi_k | 3 % | a current-carrying region outside every circuit; outer boundary too close; coarse coil mesh |
| `energy_coenergy_linear` | W = W' (codes 2 and 17), linear without magnets. Nonlinear: W' >= W passes (saturation); W' < W is informational (`ok: null`, CHECK, never FAIL): steel below its maximum-permeability point (initial-permeability region, M-19 or 1010 below about 1 T) has W' < W. Magnets: not applicable | 2 % (linear) | a nonlinear material is active in a "linear" model |
| `flux_conservation` | abs(flux in) = abs(flux out); planar flux across a cut = (A(P2) - A(P1)) x depth | 5 % (+ allowed leakage) | leakage, or a cut that crosses a different branch |
| `saturation` | area fraction of steel with B > b_limit | <= 5 % above 1.8 T | too many ampere-turns, wrong magnet grade, intended saturation (then report it) |
| `linear_material_overflux` | max B in linear iron | <= 2.2 T | linear iron hides saturation: use a library B-H steel |
| `mesh_size` | element count | 1 000 .. 200 000 | coarse gap (forces noisy) / needless refinement |
| `mesh_quality` | share of triangles with min angle < 10 deg | <= 0.1 % | tiny edges, near-coincident nodes |
| `solver_precision` | probdef precision | <= 1e-6 | loose precision makes forces and torques noisy |
| `boundary_distance` | max B at the outer boundary / max B | <= 2 % (x5 for open/mixed) | air box too small: make it 3-5x the device or use `mi_makeABC` |
| `force_consistency` | two estimates of one force or torque agree | 5 % | gap mesh too coarse; the selected group is wrong (air in the group) |
| `curve_consistency` | RMS(a - b) / peak of two sampled curves | 8 % | step too coarse for the virtual-work derivative; mesh noise |
| `torque_ripple` | peak-to-peak / mean | informational | |
| `zero_mean` | mean / peak of cogging | 5 % | a current left on; sweep not a whole number of periods |
| `power_balance_ac` (alias `power_balance`) | 1/2 Re(sum V conj I) = losses | 5 % | a conductor outside every circuit; an eddy region not counted |
| `skin_depth_resolution` | skin depth / element size | >= 1 | conductor mesh coarser than the skin depth |
| `pm_operating_point` | B_m / Br per magnet | >= 0.2 | thin magnet, big gap, strong d-axis current |
| `compare_to_estimate` | relative difference FEM vs formula | 15 % | wrong units, wrong formula, or a modelling error; the idealisation can explain only so much |

A rule answers CHECK (`ok: null`), never PASS, when it has nothing to judge: samples that do not span a
whole period plus the repeated end point, lists of different length, no field energy, an element size
of 0. NaN or inf in the data is a FAIL ("the solve or the reading failed").

Experiments add their own named checks built from these (for example
`force_wst_vs_virtual_work`, `cogging_vs_virtual_work`, `three_phase_balance`,
`half_wave_antisymmetry`, `mutual_reciprocity`, `torque_fem_vs_dq`, `mean_torque_vs_dq`,
`ac_power_balance[<f> Hz]`, `R_vs_analytic[<f> Hz]`, `parametric_errors`).

- `mutual_reciprocity` (inductance matrix): L_jk = L_kj within 3 %, a hard check whenever no
  material used by a block label has B-H curve data (linear iron), with or without magnets: a linear
  magnet only adds a constant flux that the 0 A solve subtracts (superposition). With nonlinear B-H
  data it is informational (`ok: null`) unless it is within 3 % anyway (then it passes): the matrix
  holds secant mutuals at one test current per winding, which is not the same ampere-turns when the
  turns differ, so the core works at different points (M-19 transformer, 100 / 50 turns: M12 / M21
  = 0.69 at 0.1 A; M12(0.1 A) = M21(0.05 A), reciprocal at equal ampere-turns).
- `cogging_vs_virtual_work`: RMS(T - dW'/dtheta) / peak to peak <= 15 %, rotate-and-remesh only
  (not run on the air-gap-element route, see femm_facts "Virtual-work check on the air-gap-element
  route"); needs >= 13 samples per cogging period.

## Rules that do not apply by design

`femm_health_check(not_applicable={rule_name: reason})` (and `diagnostics.run(not_applicable=...)`)
still computes the rule and lists it, but with `ok: null` and the reason in front of the computed
message, so it stays visible and never counts as a FAIL. Rule names are the ones the health check
reports (a `[...]` family such as `pm_operating_point` is named without the bracket); an unknown
name or an empty reason is an input error. Templates return the dict as `health_not_applicable`
(round_wire: `outer_boundary_far_enough`, because its A = 0 circle is the return conductor: 10.4 %
of max B at the boundary, FAIL without it) and the Studio passes it on. `femm_report` takes the
same `not_applicable` for its health section; without it, it reuses the map the last
`femm_health_check` on the same model was given, and says which in `health_not_applicable`.

## Measured margins (build 06Oct2026)

- C-core: W = W' = 1/2 L I^2 to all printed digits (0.0149452 J at 2 A); left/right gap flux 0.3 %;
  WST vs virtual work 1.6 % RMS.
- Coilgun (axisymmetric): WST vs virtual work 5 %.
- SPM cogging: WST vs dW'/dtheta 6.6 % RMS with 2 degree steps; rotate vs air-gap element 0.3 %;
  mutual inductances reciprocal to 0.4 %.
- Round wire AC: power balance 0.00 %.
- Thick solenoid self-test: 0.695 %.
- Electrostatics, heat and current-flow spot checks: within 1 %.

## Things the rules cannot see

- A wrong but self-consistent model (wrong material, wrong turns, wrong depth) passes every
  invariant. Only the analytic estimate and a review of `femm_file_summary` catch it.
- Inside `mi_makeABC` shells the field is not physical; do not judge field decay there.
- The WST block integral does not see across an air-gap element (reads about 1e-16 N*m); the health
  check reports the gap torque instead.

## Inventories (generated from the code)

Every rule `femm_check_rule` accepts, with its arguments:

<!-- BEGIN GENERATED: check-rule-names (scripts/sync_agent_docs.py; edit the source, not this table) -->
| `femm_check_rule` name | Arguments |
|---|---|
| `energy_consistency` | energy, flux_linkages, currents, linear, tolerance |
| `energy_coenergy_linear` | energy, coenergy, linear, tolerance, has_magnets |
| `flux_conservation` | flux_in, flux_out, tolerance, leakage_allowed |
| `saturation` | b_magnitude, areas, b_limit, max_fraction, region |
| `linear_material_overflux` | b_magnitude, b_limit |
| `mesh_size` | n_elements, min_elements, max_elements |
| `mesh_quality` | min_angles, requested_min_angle, bad_angle, max_bad_fraction |
| `solver_precision` | precision, max_precision |
| `boundary_distance` | b_boundary_max, b_max, max_ratio, has_open_boundary, flux_contained, abc_shells |
| `force_consistency` | f_a, f_b, label_a, label_b, tolerance, scale, name |
| `curve_consistency` | a, b, label_a, label_b, tolerance, name |
| `torque_ripple` | torque |
| `zero_mean` | values, tolerance, name |
| `skin_depth_resolution` | delta, min_element_size, min_ratio |
| `pm_operating_point` | bm, br, hm, min_fraction, label |
| `compare_to_estimate` | name, fem_value, estimate, tolerance, why |
| `power_balance_ac (alias: power_balance)` | p_input, p_losses, tolerance |
<!-- END GENERATED: check-rule-names -->

<!-- BEGIN GENERATED: health-check-rules (scripts/sync_agent_docs.py; edit the source, not this table) -->
Rule names `femm_health_check` reports (and accepts in `not_applicable`): `solution_matches_model`, `mesh_element_count`, `mesh_min_angle`, `solver_precision`, `energy_equals_coenergy`, `energy_vs_flux_linkage`, `saturation_steel`, `linear_iron_unphysical_B`, `outer_boundary_far_enough`, `torque_action_reaction`, `torque_route`, `force_x_action_reaction`, `force_y_action_reaction`, `ac_power_balance`, `flux_conservation`, `pm_operating_point`.
<!-- END GENERATED: health-check-rules -->

<!-- BEGIN GENERATED: estimates (scripts/sync_agent_docs.py; edit the source, not this table) -->
26 closed-form estimates (`femm_estimate`; SI units; aliases: `carter_factor` = `carter_coefficient`).

| Estimate | Unit | Expected FEM agreement | Arguments |
|---|---|---:|---|
| `solenoid_b_infinite` | T | 10 % (default) | turns, current, length |
| `solenoid_b_axis_finite` | T | 2 % | turns, current, length, radius, z |
| `thick_solenoid_b_center` | T | 2 % | current_density, r_inner, r_outer, length |
| `loop_b_axis` | T | 2 % | current, radius, z, turns |
| `solenoid_inductance_long` | H | 10 % (default) | turns, area, length, mu_r |
| `wire_inductance_per_length` | H/m | 2 % | radius, return_radius |
| `straight_wire_b` | T | 2 % | current, distance |
| `ccore_gap_b` | T | 2 % | turns, current, gap, iron_path, mu_r |
| `ccore_inductance` | H | 60 % | turns, area, gap, iron_path, mu_r |
| `reluctance` | A-turn/Wb | 10 % (default) | length, area, mu_r |
| `maxwell_force` | N | 6 % | b, area |
| `carter_coefficient` | - | 10 % (default) | slot_pitch, slot_opening, gap |
| `pm_load_line` | {Pc: -, Bm: T, Hm: A/m, Bg: T} | 10 % (default) | br, mu_r, magnet_length, gap, area_ratio, leakage, reluctance_factor |
| `spm_gap_b` | T | 15 % | br, mu_r, magnet_thickness, gap, carter |
| `spm_flux_linkage_fundamental` | Wb | 20 % | bg, radius, stack_length, poles (or pole_pairs), turns_per_phase, winding_factor, magnet_arc_fraction |
| `ipm_gap_b` | T | 25 % | br, mu_r, magnet_width, magnet_thickness, pole_arc, gap, carter, leakage_flux |
| `demag_margin` | - | 10 % (default) | bm, br |
| `dq_torque` | N*m | 8 % | poles (or pole_pairs), psi_d, psi_q, i_d, i_q |
| `dq_torque_from_inductances` | N*m | 15 % | poles (or pole_pairs), psi_pm, ld, lq, i_d, i_q |
| `emf_from_flux_linkage` | V | 10 % (default) | psi_peak, rpm, poles (or pole_pairs) |
| `cogging_period_deg` | deg (mechanical) | 10 % (default) | slots, poles (or pole_pairs) |
| `parallel_plate_capacitance` | F | 10 % (default) | area, gap, eps_r |
| `coax_capacitance_per_length` | F/m | 2 % | inner_radius, outer_radius, eps_r |
| `bar_resistance` | Ohm | 2 % | length, area, sigma |
| `skin_depth` | m | 10 % (default) | freq, sigma, mu_r |
| `round_wire_internal_impedance` | Ohm/m (complex) | 5 % | radius, sigma, freq, mu_r |

`femm_estimate(name)` returns the formula and its assumptions; `fem_value=` grades a FEM number.
<!-- END GENERATED: estimates -->
