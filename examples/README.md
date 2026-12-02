# Examples

Scripts that drive FEMM 5 through the suite's Python API (no MCP client needed). They need FEMM 5
installed (found automatically, or set `FEMM_DIR`) and the dev install (`pip install -e ".[dev]"`,
which brings numpy and matplotlib). Outputs go to an `out/` folder next to each script
(git-ignored).

## One script per template: `templates/`

Short scripts that build a template at its defaults, solve, run the health check and the experiment
that characterises the device, and print the headline numbers with their verdicts. Output measured on
FEMM 5 (v5.0 06Oct2026, Windows, headless) with suite 0.3.0:

| Script | What it prints | Measured | Time |
|---|---|---|---|
| `templates/run_ipm.py [--layout flat]` | cogging; mean torque at iq = 10 A over 60 deg elec and the dq check | V: cogging 0.7029 N m (PASS); mean torque 3.53545 N m vs dq formula 3.53508 N m (PASS). Flat: 0.2653 N m; 2.20646 vs 2.20639 N m | about 1 min each |
| `templates/run_spm_outer.py` | winding factor, back-EMF at 1000 rpm vs the estimate, cogging | kw1 0.933; 37.234 V peak, psi_pm 0.07111 Wb vs 0.07338 Wb (PASS); cogging 0.5543 N m (PASS) | about 1 min |
| `templates/run_induction.py [--quick]` | torque vs slip at 4 A, 50 Hz | peak 2.4803 N m at s = 0.03, 1500 rpm synchronous (verdict CHECK) | about 2.5 min |
| `templates/run_inductor_ei.py [--gap 0.5]` | L vs the reluctance estimate, L(I) | 5.955 mH vs 6.397 mH (0.931); L secant 6.031 mH at 3.37 A to 3.378 mH at 20.2 A | 5 s |
| `templates/run_transformer.py [--core-type core]` | open-circuit turns ratio, leakage inductance at short circuit | ratio error -0.016 %; leakage 0.12021 mH vs 0.11729 mH (1.025) | 2 s |
| `templates/run_efficiency_map.py [--quick] [--no-iron]` | dq flux-linkage map of the ipm (V) template, torque-speed envelope (MTPA, field weakening, MTPV) and an efficiency ESTIMATE with copper and iron loss; verdict never PASS, `doubts` listed | this script's own output was not recorded; the efficiency-map experiment at the ipm defaults (12 A / 170 V) gave base speed 3566 rpm, peak torque 4.434 N m, peak efficiency 96.3 % (estimate), see `docs/femm5-facts.md` | about 6 min (`--quick` less) |
| `templates/run_solenoid.py` | force along the stroke, stress tensor vs virtual work, vs the estimate | 2.461 N at 2 mm (1.066 x estimate) to 28.993 N at 0.4 mm (PASS) | 5 s |

The two remaining templates, `coilgun` (axisymmetric) and `round_wire` (AC skin effect), have no
script of their own: `femm_build_benchmark` / `femm_template_build` or FEMM Studio build them, and
their measured numbers are on their pages in [`docs/templates/`](../docs/templates/README.md).

The same steps are one call each for an agent (`femm_template_build`, then
`femm_experiment_cogging`, `femm_experiment_torque_vs_slip`, ...) and one click each in FEMM Studio.
Every template's parameters are listed in [`docs/templates/`](../docs/templates/README.md).

The two scripts below build their models from scratch, run every standard experiment and write a
Markdown report to `examples/<name>/out/report/report.md`.

## C-core actuator: `ccore/run_ccore.py`

```powershell
.venv\Scripts\python examples\ccore\run_ccore.py
.venv\Scripts\python examples\ccore\run_ccore.py --iron "1010 Steel (hot rolled)"   # nonlinear steel
```

A planar U-core with an I-armature (two 1 mm gaps), 200 turns, 2 A, 20 mm deep, open boundary from
`mi_makeABC`. What the script does and what it found on FEMM 5 (build 06Oct2026):

| step | result | analytic reference |
|---|---|---|
| gap flux density | 0.238 T | mu0 N I / (2g + l_fe/mu_r) = 0.2405 T |
| health check | all 10 applicable rules pass (W = W' = 1/2 L I^2 to 0.00 %, left/right gap flux equal to 0.3 %) | |
| force vs gap, 1 to 3 mm (9 solves) | -9.74 N at 1 mm, WST vs virtual work within 1.6 % RMS | 2 B^2 A / 2 mu0 = -9.21 N |
| inductance | 7.47 mH | N^2 mu0 A / (2g + l_fe/mu_r) = 4.81 mH (fringing and leakage are not in the formula) |

![C-core force vs gap](../docs/images/ccore_force_vs_gap.png)

## Surface-PM motor: `spm_motor/run_spm.py`

```powershell
.venv\Scripts\python examples\spm_motor\run_spm.py           # about 25 s, about 130 solves
.venv\Scripts\python examples\spm_motor\run_spm.py --quick
```

A 12-slot, 4-pole inner-rotor SPM machine (M-19 14 mil, N42, 50 mm outer radius, 50 mm stack,
about 9.7k elements). It is modelled twice: once with the rotor rotated and re-meshed each step,
once with FEMM 5's periodic air-gap element (`BdryFormat 6`, stepped with
`mi_modifyboundprop("AGE", 10, angle)`).

| quantity | FEMM 5 | reference |
|---|---|---|
| cogging torque, peak to peak | 0.382 N*m (rotate) / 0.384 N*m (air-gap element) | the two methods agree to 0.3 % |
| PM flux linkage, fundamental | 47.6 mWb | flat-gap estimate 51.0 mWb |
| back-EMF at 1000 rpm | 9.97 V peak, THD 27 % (full-pitch winding, full-arc magnets) | |
| Ld / Lq | 0.427 / 0.421 mH | SPM: Ld close to Lq |
| mean torque at iq = 10 A | 1.425 N*m | 3/2 p psi_d iq from the FEM flux linkages = 1.428 N*m |
| magnet operating point | B_m / Br = 0.70, Pc about 2.5 | load line: B_m = Br Pc / (Pc + mu_r) |

![SPM open-circuit flux density](../docs/images/spm_field_B.png)

The same steps are available to an agent as MCP tools: `femm_build_benchmark`,
`femm_health_check`, `femm_experiment_cogging`, `femm_experiment_back_emf`,
`femm_experiment_inductance`, `femm_experiment_torque_vs_angle`, `femm_experiment_bh_check`,
`femm_compare_results` and `femm_report`.
