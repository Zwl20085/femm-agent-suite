---
name: femm-experiments
description: Standard FEMM 5 magnetics experiments with the femm MCP tools and how to read them: force vs position, torque vs angle, cogging torque, back-EMF and THD, inductance, Ld/Lq, L(I), dq flux maps, torque-speed and efficiency maps, AC sweeps, induction motor torque-slip, parametric sweeps, magnet operating points. Use for any sweep or characterisation of an actuator, solenoid, inductor or motor in FEMM.
---

# FEMM experiments: standard tests with built-in checks

Every experiment tool works on the open **magnetics** model, saves its own copy under
`<work_dir>/experiments/`, sweeps, restores geometry, currents and frequency at the end, and
returns:

```
{"experiment", "model", "parameters", "columns", "rows", "summary", "health", "health_summary",
 "files": {"csv", "json", "png"}, "timing": {"total_s", "solves", "per_solve_s"}}
```

Read `health_summary` first (`verdict` PASS / CHECK / FAIL): each experiment carries its own
consistency checks. Then `warnings`, and on a 1/N sector model `full_machine` {factor, rule,
summary, notes}: rows and summary are as drawn; flux linkage, EMF, Ke, coenergy, energy, circuit
resistance and copper loss are x N for the full machine (measured within 0.05 %), inductance x N
(within 0.12 %); iron losses x N expected but unmeasured; the air-gap element torque
(`method="age"`) is already full-machine (within 0.05 %), and the derived torques in the rows (virtual work, dq) are put on that footing.
`full_machine.columns` / `notes` say for every row column and summary key whether it is already
full-machine, as drawn or the same for both. `method="rotate"` is refused on a sector (use
`method="age"` with `gap_boundary`); `inductance` and `ac_sweep` take `center` like the rotating
experiments. Report the `full_machine` values for a machine, the as-drawn ones only for the sector itself. A requested group with no objects or a circuit that is not in the model is
refused before the first solve, with the groups / circuits present in the message. More than 120 rows
are thinned in the reply (the CSV has all). The JSON paths feed `femm_report` and
`femm_compare_results`.

## Before any experiment

1. A solved, checked model: run `femm_solve` and `femm_health_check` once at the start position.
2. Moving parts in their own groups (nodes, edges and labels): `femm-geometry`.
3. Rotating machines need either a mid-gap circle that splits the air (rotate route; the rotor and
   the rotor-side air layer in groups, the air layer **left out** of `torque_groups`) or an
   air-gap element boundary (`method="age"`, `gap_boundary=...`).
4. Precision 1e-8 and at least 3 element layers across the gap; forces and torques are
   differences of large numbers.
5. Estimate the cost: solves x per-solve time (0.15-0.2 s for a 10k-element machine). Ask before
   hundreds of solves.

## The tools

| Tool | Key arguments | What you get | Built-in checks |
|---|---|---|---|
| `femm_experiment_force_vs_position` | `groups`, `dx`/`dy` per step (problem units), `steps`, `force_groups`, `start_offset` | position (displacement from the model as saved, not the gap), Fx, Fy, force along motion, virtual-work force, coenergy, psi per circuit; the model is re-solved at the saved position (`left_solved`) | WST force vs virtual work dW'/ds (8 % RMS of peak) |
| `femm_experiment_torque_vs_angle` | `rotate_groups`, `start`/`stop`/`steps` or `angles`, `center`, `method` ("rotate"/"age"), `gap_boundary`, `torque_groups`, `drive` | torque, gap torque, virtual-work torque, coenergy, psi, currents (driven), dq torque | torque vs virtual work (10 % RMS of peak, fixed currents only), WST vs gap torque (10 %), ripple (informational), mean torque vs 3/2 p (psi_d iq - psi_q id) (8 %, driven) |
| `femm_experiment_cogging` | `rotate_groups`, `slots`, `poles` (= 2p), `steps`, `periods`, `method`, `gap_boundary`, `torque_groups` | cogging torque over 360/lcm(Q, 2p) degrees, peak to peak, rms, harmonics per period and per revolution | zero mean (5 %), periodic end points (10 %), WST vs virtual work (15 %, rotate route) |
| `femm_experiment_back_emf` | `rotate_groups`, `poles` (= 2p), `rpm`, `steps`, `circuits`, `method`, `gap_boundary`, `psi_estimate` | psi and EMF per phase over one electrical period, fundamental (peak, rms), THD, harmonics, line-line EMF, Ke | three-phase balance (3 %), half-wave antisymmetry (5 %), psi vs analytic (20 %) |
| `femm_experiment_inductance` | `circuits`, `current`, or `dq` = {circuits, poles, theta0_deg, id, iq}, `torque_groups`/`gap_boundary` | L matrix from (psi(I) - psi(0)) / I; or psi_pm, Ld, Lq, saliency, dq torque vs FEM torque | W = 1/2 L I^2 (linear, no magnets), mutual reciprocity (3 %; a hard check whenever the iron B-H data is linear, magnets or not; informational with nonlinear B-H data, whose secant mutuals at one test current are not reciprocal), FEM torque vs dq (15 %) |
| `femm_experiment_ac_sweep` | `frequencies` (Hz), `circuits`, `current` | Z, R(f), L(f) = Im Z / omega, losses total/resistive/hysteresis | 1/2 Re(V conj I) = total losses per frequency (5 %); at 0 Hz V I, currents are DC values there |
| `femm_experiment_inductance(currents=[...])` | `currents` list of distinct non-zero amps, `circuits` | rows [circuit, current_A, psi_Wb, L_secant_H, L_incremental_H]: secant (psi(I) - psi(0)) / I and incremental dpsi/dI by finite differences through the 0 A point; each circuit alone, one solve per current (a saturating core shows both falling with I) | energy check per point (W = 1/2 L I^2 for linear models without magnets) |
| `femm_experiment_parametric` | `cases` [{name, params, commands}], `outputs` [{kind: point/block/circuit/gap/line/expr, ...}], `template` | one row per case | collected errors per case |
| `femm_experiment_bh_check` | `min_fraction` (0.2) | per magnet label: mean and min B_m along magdir, H_m, Pc, B_m/Br | min B_m >= 0.2 Br (demagnetisation risk) |
| `femm_experiment_torque_vs_slip` | `slips` (>= 0), `frequency` (supply Hz), `current` (peak A), `poles`, `circuits`, `rotor_groups`, `bar_groups`, `rotor_angles` | per slip: WST torque, torque from bar loss / (s w_sync), torque from the stator flux linkages, bar and rotor loss, psi per phase, psi/A, V/A and power factor at the supply frequency, phase R | T w_sync s = bar loss (5 %), three-phase flux balance (3 %), T(0) <= 1 % of peak, single maximum on 0 < s <= 1 |
| `femm_experiment_dq_map` | `i_max` (peak A), `poles`, `n_id`/`n_iq` (7), `positions` (3), `method`, `gap_boundary`, `gap_side`, `slots` | psi_d, psi_q, FEM and dq torque per grid point (id_min..0 x 0..iq_max, iq < 0 mirrored), psi_pm, incremental Ld/Lq, MTPA torque at i_max, `files.map_npz` | dq vs FEM torque (2 % RMS), symmetry in iq at 2 solved points (2 %), integrability d psi_d/d iq = d psi_q/d id (5 % of L) |
| `femm_experiment_efficiency_map` | `i_max`, `v_dc` or `v_max`, `r_phase` or `winding`, `iron_loss` (null / "m19_femm_example" / {kh, ke, kex}), `speed_max_rpm`, `map_path` or the dq_map options | per (speed, torque): id, iq, \|i\|, \|v\|, pf, losses, efficiency, region; `envelope`, `mtpa`, base / max speed, `doubts` | the map checks + map vs full-period mean at the loss points (2 %); `efficiency_is_an_estimate` (always informational: never PASS) |
| `femm_build_benchmark` | `kind` (ccore, coilgun, spm, round_wire), `path`, `params` (spm: `{"sector": N}` for 1/N of the machine, AGE route) | a saved, validated model + groups, circuits, analytic estimates (sector: `scale_to_full_machine`) | (the anchors below) |

Two verdicts to read with care:

- `femm_experiment_force_vs_position` does not check that the model is magnetostatic (the rotating
  experiments, `inductance`, `dq_map` and `bh_check` do), so it can PASS at a non-zero frequency. Set
  frequency 0 with `femm_problem_define` first.
- The ripple check of `femm_experiment_torque_vs_angle` never fails on the size of the ripple. When no other
  check ran (a driven sweep whose `circuits` leaves out a driven phase, or an undriven sweep of fewer than
  three angles, without a WST vs gap comparison), the verdict is PASS on ripple alone: do not report that torque as checked.

Units: moves in problem units, angles in mechanical degrees, forces N, torque N*m, flux linkage
Wb-turn, inductance H. Planar results include the model depth.

## Force and L vs a cut gap, and foreign models

- **Force / L vs a cut gap** (no dedicated tool): `femm_experiment_parametric` moving the armature
  group per case, outputs force on the group and L of the circuit. Exact call and the
  `str.format` brace caveat: `references/anchors.md` ("Parametric: force and L vs gap").
  `femm_experiment_force_vs_position` is the direct tool when one run per position of the same
  model suffices: its `position` is the displacement from the model as saved, so gap = g0 + position.
- **Foreign .fem (a model you did not build)**, in this order:
  1. `femm_open(path)`, then `femm_save(path=<copy>.fem)` (never experiment on the original);
  2. `femm_file_summary(<copy>, arrays=False)`: find the air-gap circle (radius), circuits,
     groups, materials, boundaries;
  3. put the rotor and the rotor-side air layer in groups: `femm_select(kind="circle",
     circle=[cx, cy, R_gap_mid], entities="all")` then `femm_set_group(n)` (check `femm_select`'s
     `picked`; group, rectangle and circle selections return it empty, so confirm with
     `femm_file_summary` afterwards);
  4. `femm_solve()`;
  5. `femm_health_check(rotor_groups=[...], stator_groups=[...])`;
  6. then the experiment.
  The rotate route needs a mid-gap circle that splits the air gap (otherwise rotating tears the
  mesh). `slots` and `poles` are full-machine counts, even when the model is a sector. Sectors need
  `method="age"` (rotate-and-remesh cannot keep the periodic cut lines matched).

## Choosing the rotor route

| | rotate and re-mesh (`method="rotate"`) | air-gap element (`method="age"`) |
|---|---|---|
| model | mid-gap circle splits the air; rotor + rotor-side air in groups | two mid-gap circles with BdryFormat 6 + `<No Mesh>` annulus |
| per step | rotate groups, re-mesh, solve (0.15 s on the SPM) | `mi_modifyboundprop(name, 10, angle)`, solve (0.19 s) |
| torque | WST block integral 22 on `torque_groups` | `mo_gapintegral(name, 0)` (WST reads ~0 here) |
| mesh noise | mesh changes every step | mesh fixed |
| agreement on the SPM | cogging 0.3824 N*m p-p | 0.3835 N*m p-p (0.3 %) |
| outer rotor (spm_outer) | cogging re-meshing noise at a 0.35 mm gap mesh (0.79 N*m p-p, VW check FAIL); 0.5373 at 0.2 mm | `gap_side="outer"`: outer angle (propnum 11) stepped, torque = -mo_gapintegral; 0.5543 at 0.35 mm, 0.5376 at 0.2 mm (+0.05 %) |

`gap_side` ("inner" default, "outer") exists on the cogging, torque-vs-angle, back-EMF,
inductance (dq) and animation tools; templates return it as `air_gap_rotor_side`. With the rotor
outside and the default "inner", the stator side turns and the torque has the wrong sign; the
experiments refuse that before solving when the `rotate_groups`' block labels are all on the
other side of the element (pass the rotor's groups as `rotate_groups` even for `method="age"`).

Run both on important results and compare with `femm_compare_results(a_json, b_json, rtol=0.05)`.

## Interpreting results

- **Force vs position**: the WST force and the virtual-work force (derivative of coenergy at
  constant current) are independent; agreement within a few % RMS is the real check. Sign: the
  force on `force_groups`; an attracting armature moved away from the core shows negative force.
- **Cogging**: the period is 360 / lcm(Q, 2p) mechanical degrees (`femm_estimate
  ("cogging_period_deg")`). A non-zero mean means a current is still on or the sweep does not span
  whole periods. Use enough steps per period (31 by default; at least 13, below which the
  virtual-work check fails: 9 steps 32.7 % RMS on the SPM, and the result warns; the check runs on
  rotate-and-remesh only: by the air-gap element the SPM would give 19.1 % at 13 steps, 6.5 % at 31)
  and both routes
  when the number matters. `periods` >= 1: whole periods with the end point included are used as they
  are; when the samples do not divide a period evenly the harmonics come from one interpolated period
  and a warning says so (use `periods=1`). Below one period there are no harmonics and
  `cogging_zero_mean` / `cogging_periodic` are not applicable, so the verdict cannot rest on them.
- **Back-EMF**: EMF = omega x dpsi/dtheta by spectral derivative. A large THD is normal for full-pitch
  windings with full-arc magnets (27 % on the SPM). Use the fundamental for dq work.
- **Ld / Lq**: subtracting the zero-current solve removes magnet flux; with saturating iron these are
  secant inductances about the PM operating point. At a single rotor position the FEM torque can
  differ from the dq value (12 % on the SPM because of the 27 % THD); the driven
  `femm_experiment_torque_vs_angle` mean is the fair comparison.
- **Loaded torque**: `drive={"circuits": ["A","B","C"], "poles": 2 * p, "id": 0, "iq": 10,
  "theta0_deg": 0}` makes the currents follow the rotor (amplitude-invariant dq, theta_e = p x angle +
  theta0, theta0 = electrical angle of the d-axis from phase A). The SPM benchmark has phase A's axis
  and the d-axis both at 0 degrees, so theta0 = 0 there.
- **AC sweep**: phasors are peak, except at 0 Hz: FEMM solves a magnetostatic problem there and `current` is
  the DC value, so P_in = V I (= I^2 R) without the factor 1/2. Mesh must resolve the skin depth (`femm_estimate("skin_depth")`).
- **AC model in a static experiment**: torque vs angle, cogging, back-EMF, inductance, dq map and
  `bh_check` are defined on magnetostatic solves. On a model whose frequency is not 0 they run, warn and
  add an inconclusive `magnetostatic_model` check, so the verdict cannot be PASS: set
  `femm_problem_define(frequency=0)` and repeat.
- **Parametric**: setup commands must be pre-processor commands (`mi_`/`ei_`/`hi_`/`ci_`); every case
  re-opens the same saved base model, so cases do not leak into each other.
- **Torque vs slip** (induction): build with `femm_template_build("induction")` and pass its
  `slip_test` dict. Each slip is a frozen-rotor time-harmonic solve at s x f (slip 0 at 1e-6 x f;
  FEMM's 0 Hz is magnetostatic), so torque and losses are time averages. Three routes to the air-gap
  power: WST torque x w_sync, bar loss / s, and 1/2 Re(j w psi conj I) over the phases; the last two
  agree to 0.1 %, the WST torque within 5 % (36/28 defaults). The gap between them grows at high
  slip: 4.4 % at s = 1 with 28 semi-closed bars, 1.9 % with closed bars, 9-12 % with 30 bars; the
  likely (not verified) cause is that slot-harmonic rotor currents are solved at the fundamental's
  slip. At high slip the stator flux is mostly slot leakage and depends on the frozen rotor
  position (phase spread 18 % at s = 1); without `rotor_angles` the `three_phase_flux_balance`
  check is then informational (`ok: null`, CHECK) with the hint below. Average with `rotor_angles`
  over one bar pitch (template result `rotor_angles_one_pitch`, 4 x the solves) to get balanced
  phases (0.7 %); the check is a hard one then. The gap mesh decides T(0): 0.15 mm (3 layers in 0.5 mm)
  gives 0.35 % of the peak. About 9 s per solve on the 60k-element default; ten slips take 1.5 min.
  Stator V/A and power factor leave out end-winding leakage and end rings.

## Torque-speed and efficiency map (PM machines)

- **Arguments that differ.** Unlike the other rotating experiments, `femm_experiment_dq_map` and
  `femm_experiment_efficiency_map` default to `method="age"`: pass `gap_boundary` (and
  `gap_side="outer"` for an outer rotor), or `method="rotate"`. Iron loss also needs `slots`.
- **What it is.** Static solves only (FEMM has no transient solver): `femm_experiment_dq_map` measures
  psi_d(id, iq), psi_q(id, iq) and the FEM torque on a grid; `femm_experiment_efficiency_map` uses it
  (measured in the same call, or `map_path` = a dq_map's `files.map_npz`) with the drive limits:
  `i_max` (peak phase A), `v_dc` (V_max = V_dc / sqrt(3), linear SVPWM) or `v_max`, and `r_phase` or
  `winding` (DC estimate; the 2D model has no end winding, so `end_length_mm` must be given;
  `experiments_dqmap.winding_from_template(meta)` assumes semicircular end turns). Every (speed,
  torque) takes the minimum-current point inside both limits, so MTPA, field weakening and MTPV come
  out of one rule; rows carry `region`.
- **Positions.** Each grid point is the mean over 3 rotor positions across 60 deg elec, NOT one slot
  pitch: the dq torque ripples with the 6th harmonic, a single position is up to 11 % off the mean
  (the dq formula misses dW'/dtheta), 3 positions are within 0.4 %.
- **Checks you will see**: `torque_dq_vs_fem` (2 %), `dq_symmetry_in_iq` (2 solves at -iq, 2 %),
  `dq_map_integrability` (5 % of L), `dq_map_vs_period_mean` (2 %, with iron loss). On ipm, spm and
  spm_outer all are below 0.5 %. A FAIL means the map itself is wrong (convention, rotor side,
  circuits): fix it before reading efficiencies.
- **Losses are an estimate.** `iron_loss=None` gives a copper-loss-only map, labelled so in the
  summary, plot title and `doubts`. `iron_loss="m19_femm_example"` uses the only citable coefficients
  available (the core-loss example shipped with FEMM 5; the materials library has no loss data); pass
  `{kh, ke, kex, source}` for your steel. Iron loss needs `method="age"` (fixed mesh) and costs
  loss_grid^2 x one electrical period of solves (ipm: 324 of 478 solves, 6 min in all; spm 1.5 min).
  The verdict is CHECK at best (`efficiency_is_an_estimate` is informational); report the
  efficiency with its `doubts` (magnet eddy, PWM, AC copper, stray loss neglected; R estimated).
- **Regions.** Partial-load rows are `MTPA` (unconstrained minimum current) or `FW` (voltage-limited);
  `MTPV` appears only on the envelope (voltage limit with the current below I_max). Points minimise
  current, not total loss; motoring only.
- **Cost and reuse.** The planned solve count (map + loss sweeps + 1) is checked before any solve
  against `max_solves` (default 2000) and reported as `summary.planned_solves`. Iron loss needs `slots`
  (or `loss_steps`): the doubt names the resolved harmonic orders. A `map_path` carries its model's
  signature, sector factor, circuits and poles and is refused on another model. On a 1/N sector every
  number is already full machine (iron-loss volumes x N too); `full_machine` says so.
- **Iron-loss model.** At each of the loss_grid x loss_grid (id, iq) points one electrical period is
  swept with `loss_steps` rotor positions (default >= 24 and >= 3 Q/p, hence `slots`); each element's
  B harmonics give (kh f + ke f^2) |B_k|^2 per harmonic, and the sum is interpolated over id-iq.
- **Air-gap element on an outer rotor.** With `gap_side="outer"` the experiments step the outer
  angle (propnum 11) and report torque = -mo_gapintegral, because `mo_gapintegral` is the torque on
  the inner side of the element (measured).
- **Torque axis** is the electromagnetic torque (`torque_source` "dq" default, keeps P_in = P_mech + P_cu
  exactly; "fem" interpolates the FEM torque). Motoring only.

Calls and anchors for each benchmark: `references/anchors.md`.

## After the experiment

Report: what was swept, the table or plot (`files.png`), every check in `health` with its value and
tolerance, the analytic anchor, and the run time. Then `femm_report(title=...)` bundles the model
summary, health check, field map and this session's experiments into report.md.
