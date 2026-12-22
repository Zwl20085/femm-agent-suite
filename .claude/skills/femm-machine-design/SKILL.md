---
name: femm-machine-design
description: Hand sizing of electric machines and magnetic actuators, and turning it into a FEMM 5 model with femm_estimate and the parametric templates: slots and poles, winding factor, magnet load line, Carter factor, gap flux density, back-EMF constant, dq torque; SPM, IPM, outer-rotor, induction motor, inductor, transformer and solenoid templates. Use to design or sanity-check a motor or actuator or get a parametrised FEMM model fast.
---

# Machine design: numbers by hand, then a FEMM model

Hand formulas tell you what FEMM should roughly say; FEMM tells you what the formulas leave out
(fringing, leakage, slotting, saturation, harmonics). Do both, and explain the gap. Formulas
marked **textbook** are standard design relations, not FEMM behaviour verified by this project;
the `femm_estimate` names are implemented and unit tested. Every `femm_estimate` reply carries
`unit`, `assumptions` and `expected_fea_tolerance_pct`; pass your FEMM number as `fem_value=` to get
a verdict: `femm_estimate("spm_gap_b", {...}, fem_value=0.862)`. Pole count arguments are `poles`
(= 2p, e.g. 4); `pole_pairs` still works as an alias.

## 1. Slots and poles

- Poles 2p, slots Q, phases m = 3. Slots per pole per phase q = Q / (2p m).
  q = 1: integral-slot, full-pitch, large cogging and EMF harmonics with full-arc magnets (the
  12-slot / 4-pole benchmark: EMF THD 27 %). Fractional q (for example 12/10, 12/8, 9/8) with
  concentrated coils: shorter end windings, lower cogging (textbook).
- Cogging period = 360 / lcm(Q, 2p) mechanical degrees:
  `femm_estimate("cogging_period_deg", {"slots": 12, "poles": 4})` -> 30. A larger lcm generally
  means lower cogging amplitude (textbook).
- Electrical frequency f_e = p rpm / 60.

## 2. Winding factor (textbook)

k_w = k_d k_p, with distribution factor k_d = sin(q alpha / 2) / (q sin(alpha / 2)),
alpha = 2 pi p / Q (slot pitch in electrical radians), and pitch factor k_p = sin(pi y / (2 tau))
for a coil spanning y of a pole pitch tau. Full-pitch q = 1: k_w = 1 (the benchmark's single-layer
winding). Concentrated non-overlapping windings have k_w1 below 1 (about 0.87-0.95 for common
combinations); compute it for the winding you actually lay out.

## 3. Air gap, Carter and magnet sizing

- Carter factor for slot openings: `femm_estimate("carter_factor", {"slot_pitch": tau_s,
  "slot_opening": b0, "gap": g})` (`carter_coefficient` is an alias); effective gap g_eff = k_c g.
- Surface-PM gap flux density: `femm_estimate("spm_gap_b", {"br": 1.31, "mu_r": 1.05,
  "magnet_thickness": l_m, "gap": g, "carter": k_c})` = Br l_m / (l_m + mu_r k_c g). Benchmark:
  0.851 T formula (N42, Br 1.312 T) vs 0.862 T FEM.
- Interior-PM gap flux density (flat top over the pole arc): `femm_estimate("ipm_gap_b", {"br",
  "mu_r", "magnet_width", "magnet_thickness", "pole_arc", "gap", "carter", "leakage_flux"})`, all in
  m (magnet width per pole, both magnets of a V pole; `leakage_flux` = B_sat x total bridge and rib
  width, Wb/m). The `ipm` template uses it; its gap B1 reads 0.94 (V) / 0.97 (flat) of the estimate.
- Load line: `femm_estimate("pm_load_line", {"br", "mu_r", "magnet_length", "gap", "area_ratio",
  "leakage"})` -> Pc, B_m, H_m, B_g. `leakage` = magnet flux / gap flux, >= 1 (a smaller value is
  refused: pass 1 / it if your source defines it as gap / magnet flux); leakage raises Pc and lowers B_g. Keep B_m / Br well above 0.2 at the worst (hot, maximum
  d-axis current) case; the benchmark sits at 0.70 with Pc about 2.5.
- Grade conversions: `femm_units_convert("br_from_mgoe", 42)`, `"hc_from_br"` (mu_r 1.05 default).

## 4. Flux linkage, EMF, torque

- Peak PM flux linkage per phase (fundamental):
  `femm_estimate("spm_flux_linkage_fundamental", {"bg", "radius", "stack_length", "poles",
  "turns_per_phase", "winding_factor", "magnet_arc_fraction"})`, from B_1 = (4/pi) B_g sin(alpha pi/2)
  and Phi_1 = 2 B_1 r L / p. Benchmark: 51.5 mWb formula vs 47.6 mWb FEM (flat gap, no leakage).
- Back-EMF: `femm_estimate("emf_from_flux_linkage", {"psi_peak", "rpm", "poles"})`
  (E = omega_e psi).
- Torque (amplitude-invariant dq): `femm_estimate("dq_torque", {"poles", "psi_d", "psi_q",
  "i_d", "i_q"})` = 3/2 p (psi_d i_q - psi_q i_d); with inductances
  `dq_torque_from_inductances` = 3/2 p (psi_pm i_q + (L_d - L_q) i_d i_q). SPM: L_d close to L_q, so
  torque is almost all PM torque. Benchmark: 1.428 N*m from the formula vs 1.425 N*m FEM mean at
  iq = 10 A.
- First-cut rotor volume (textbook): T = 2 sigma_t V_r with air-gap shear stress sigma_t, or
  T = k D^2 L; take the shear-stress value from the user's application class, not from here.

## 5. Actuators

- C-core / gap circuits: `ccore_gap_b` (B_g = mu0 N I / (g + l_fe/mu_r), g = total gap),
  `ccore_inductance`, `reluctance`, and the pull `maxwell_force` (B^2 A / 2 mu0 per pole face; a
  two-gap armature sees twice that).
- Solenoids and coils: `solenoid_b_infinite`, `solenoid_b_axis_finite`, `thick_solenoid_b_center`,
  `loop_b_axis`, `solenoid_inductance_long`.
- Wire: `femm_units_convert("awg_diameter_mm", 18)`; copper resistance `bar_resistance` (S/m);
  `skin_depth` before an AC design.

## 6. From sizing to a FEMM model in one call

`femm_build_benchmark("spm", path="design1.fem", params={...})` builds the inner-rotor SPM from
these parameters (mm, defaults in brackets):

| Param | Meaning | Default |
|---|---|---|
| `slots`, `poles` | Q and 2p (`pole_pairs` is accepted as an alias) | 12, 4 |
| `rotor_r` | rotor iron radius | 20 |
| `magnet_t` | magnet thickness (full-arc magnets) | 3 |
| `gap` | mechanical air gap | 1.5 |
| `stator_or` | stator outer radius | 50 |
| `slot_open`, `tip_h`, `slot_w`, `slot_depth` | slot geometry | 2, 1, 5, 12 |
| `depth` | stack length | 50 |
| `turns_per_slot` | turns per coil side | 20 |
| `steel`, `magnet` | library names | "M-19 14 mil", "N42" |
| `rotor_method` | "rotate" (groups [1, 10]) or "age" (boundary `AGE`) | "rotate" |
| `mesh_gap`, `mesh_magnet`, `mesh_iron`, `mesh_coil` | mesh sizes | 0.5, 1.5, 2.5, 2.5 |
| `smartmesh`, `precision` | | false, 1e-8 |

It returns radii, groups (`rotate_groups`, `torque_groups` [1]), circuits A/B/C, the slot phase
table, and estimates (Br, Carter, gap B, turns per phase, psi_pm, cogging period, EMF at 1000 rpm).
The winding is single-layer, laid out by `spm_slot_phases` (phase A's axis and the rotor d-axis at
0 degrees). Only the 12-slot / 4-pole layout was validated against FEM; `femm_template_build("spm",
...)` refuses slot/pole counts for which that layout is not balanced.

### Templates: interior-PM and outer-rotor machines

`femm_template_list` lists every parametric template; `femm_template_describe(name)` gives each
parameter's type, unit, default, bounds and group; `femm_template_build(name, params)` checks the
parameters (unknown names, ranges, geometry that does not fit, infeasible windings) before FEMM
runs, builds, and returns the metadata, including `mesh_estimate`: an element count estimated before
any solve, with a `warning` above 200k (a 0.02 mm gap, a small mesh size, hundreds of poles). Tell
the user before solving such a model; it is valid, only slow. Besides the four benchmarks (ccore, coilgun, spm,
round_wire):

- `ipm`: inner-rotor interior-PM machine, `layout` "v" (two magnets per pole, `v_angle`, centre
  `rib`) or "flat" (one bar per pole), air pockets from the magnet ends to a `bridge` under the
  rotor surface, the SPM stator. Defaults: 24 slots, 4 poles, single layer, rotor 35 mm, gap 1 mm.
  Rotor moves through the air-gap element `AGE`: experiments `method="age"`,
  `gap_boundary="AGE"`; torque from `femm_gap_results`, not the WST block integral.
- `spm_outer`: outer-rotor surface PM, stator inside, magnets (`magnet_arc` of the pole pitch) on
  the rotor back-iron. Defaults: 12 slots, 10 poles, double-layer tooth coils (kw1 0.933). Rotor
  through the air-gap element `AGE` with the rotor on its OUTER side (`air_gap_rotor_side`
  "outer"): experiments `method="age"`, `gap_boundary="AGE"`, `gap_side="outer"`. Without
  `gap_side="outer"` the experiments turn the stator side and report the stator's torque (opposite
  sign). `rotor_method="rotate"` draws the rotate-and-remesh variant (`rotate_groups` [1, 10],
  `torque_groups` [1]); its cogging at the default gap mesh is re-meshing noise (0.79 vs 0.55 N m).

Both use a star-of-slots winding (`layers` 1 or 2, optional `coil_span`; the result has the slot
table and kw1), put phase A's axis and the d-axis at 0 degrees (`theta0_deg` 0, `drive` in the
result is ready for the experiments' drive/dq dicts) and draw the full machine only. Each returns an
`estimate` with its own `tolerance`. Measured with the defaults (FEMM 5 build 06Oct2026): mean torque
vs 3/2 p (psi_d i_q - psi_q i_d) within 0.01 % (air-gap element; 1.3 % for spm_outer rotate), Lq/Ld 2.5 (ipm v), 2.0 (ipm flat), 1.09 (spm_outer),
psi_pm 0.95 / 0.98 / 0.97 of the estimate. Anything else (SRM, sectors of these templates) is drawn
with `femm-geometry`.

The default `coil_span` is floor(Q / 2p). When Q / 2p has a fraction above 0.5 the next span up has the higher
kw1 (27 slots, 10 poles, double layer: 0.877 at the default 2, 0.941 at 3): pass `coil_span`.

### Templates: induction motor, inductor, transformer, solenoid

- `induction` (family induction-machine): three-phase squirrel-cage motor, the same parallel-slot
  stator and star-of-slots winding, `rotor_bars` closed or semi-closed bars (`bar_type`,
  `bar_conductivity` MS/m: 34.45 aluminium, 58 copper). Defaults 36 slots / 28 bars / 4 poles,
  double layer, 4 A peak at 50 Hz, slip 0.05. The model is the rotor frame at standstill,
  time-harmonic at the slip frequency s f: stator currents are balanced peak phasors, each bar a
  solid conductor in no circuit (shorted by ideal end rings; `end_ring_factor` lumps a referred
  end-ring resistance into the bars), skew and end leakage neglected (`modelling` in the result).
  Groups: rotor 1, stator 2, coils 3, bars 4; torque = WST on [1, 4]. Sweep the slip with
  `femm_experiment_torque_vs_slip(**result["slip_test"])` (femm-experiments). Estimates: magnetising
  inductance and psi at s -> 0 (15 %); breakdown slip and torque are upper-bound orientation values
  (rotor leakage, deep bars and saturation are not in them). A frozen rotor position unbalances the
  phase flux linkages at high slip (slot leakage): pass `rotor_angles=result["rotor_angles_one_pitch"]`.
  Bar counts divisible by 3p make the frozen model phase-symmetric but put the torque and bar-loss
  routes 9-12 % apart at s >= 0.5 (36/30; likely slot-harmonic rotor losses, not verified); 36/28
  stays within 5 %.
- `inductor_ei` (inductor): planar gapped EI core, coil around the centre leg filling both windows;
  `gap_location` "center" (centre leg only) or "all" (I-bar lifted over all legs); `core` library
  steel or "linear:<mu_r>". Estimate: gap permeance with Roters fringing plus window leakage
  (15 %); measured with a linear core L / estimate 0.97 ("center"), 1.00 ("all"). L(I) with the
  default M-19 falls from 6.0 mH (1 A) to 2.5 mH (30 A): `femm_experiment_inductance(currents=[...])`.
- `transformer` (transformer): single phase, two concentric windings (primary inner), `core_type`
  "shell" (centre-leg windings) or "core" (windings on one leg, one side outside the core); circuits
  `primary` / `secondary`, default open circuit at 0.2 A (about 1 T in M-19).
  `short_circuit_secondary_current` in the result gives ampere-turn balance for the leakage test.
  Estimates: turns ratio (1 %), leakage inductance by the classical window formula (10 % shell,
  15 % core); measured leakage / formula 1.025 (shell), 0.983 (core).
- `solenoid` (actuator): axisymmetric plunger solenoid, steel frame (shell, plates, a stop), coil,
  plunger through the bottom plate with `gap` to the stop. Plunger = group 1;
  `femm_experiment_force_vs_position(groups=[1], dy=0.2, steps=9)` closes the gap. Estimate: Maxwell
  pull with the working and the radial sleeve gap in series (25 %); measured 1.07 x at 2 mm.

With M-19 (or 1010 steel) at low flux density the coenergy is below the energy (initial-permeability
region); `femm_health_check`'s `energy_equals_coenergy` then reports it as informational (`ok: null`,
verdict CHECK), not FAIL; the field is fine.

Actuators: `femm_build_benchmark("ccore", params={"gap": 0.5, "turns": 100, "iron": "M-19 14 mil"})`
or `"coilgun"` (axisymmetric).

## 7. Design loop

1. Hand-size (sections 1-5), write the numbers down.
2. `femm_build_benchmark` (or draw it), `femm_solve`, `femm_health_check`.
3. Compare FEM with the estimates; explain each gap (Carter, leakage, saturation, harmonics).
4. `femm-experiments`: cogging, back-EMF, Ld/Lq, loaded torque, magnet operating point.
5. Iterate with `femm_experiment_parametric` or by rebuilding with new `params`; compare runs with
   `femm_compare_results`; finish with `femm_report`.
