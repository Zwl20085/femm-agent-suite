# Changelog

## Unreleased

An audit of the whole package, checked offline and with the live suite on FEMM 5.0.20261101 (build
1144); live checks of the changes are in `tests/live/test_live_audit_changes.py`.

Behaviour changes you may notice

- **Misspelt tool arguments are refused.** The MCP server used to drop an unknown argument silently
  and run with the default. It now answers `ok: false` with the closest name, before anything runs.
  Schema errors and unknown tools get the same envelope with a hint.
- **`femm_estimate` refuses impossible input** (zero or negative lengths, an outer radius inside the
  inner one, a magnet arc above 1, ...) instead of returning a number, and `pm_load_line` refuses
  `leakage` < 1. `leakage` is now magnet flux / gap flux: it raises the permeance coefficient (it
  lowered it before). Pass 1 / it if you used the inverse definition.
- **Health rules no longer pass on nothing.** Missing or mismatched data and samples that do not span a
  whole period give CHECK; NaN or infinity gives FAIL. Both could be PASS before.
- **A magnetostatic experiment on an AC model cannot PASS**: cogging, torque vs angle, back-EMF,
  inductance, dq map and `bh_check` warn and add an inconclusive `magnetostatic_model` check when the
  model's frequency is not 0.
- **Studio comparison details use the letters of the Output Data sheet**: A = the selected job, B = the
  compare job, difference = B - A. The details had them the other way round, so their signs flip.
- **Templates refuse slot and bar corners that cross the gap** (wide flat slots of `spm_outer`, wide
  bars of `induction`): a thin tip or bridge used to give a broken model.
- **The SPM reference uses the library magnet**: Br 1.312 T (N42) instead of 1.300, and the winding
  factor of the actual winding. The flat-gap flux linkage estimate becomes 51.5 mWb (was 51.0).
- An empty comparison is no longer "the same": `same_within_rtol` is false when two results have
  nothing in common, and also when their tables share columns but no row at the same point, even if the
  summaries agree (a doubt says so).

Fixed

- Physics: the round-wire AC resistance estimate misses no curvature term at high frequency (2.8 % low
  at the switch point); `inductor_ei` and `transformer` core reluctances sum each limb with its own
  width; the energy check works for currents below 1 A.
- Experiments: `ac_sweep` at 0 Hz uses P = V I (currents are DC values there) and is checked;
  cogging harmonics, mean and periodicity with a non-integer `periods` or sample count per period;
  currents are restored when a torque sweep stops half way; a failed parametric case is a gap in the
  plot instead of removing the curve; a failed save of the restored model is reported.
- Comparison (`femm_compare_results`, Studio): when the first column repeats, rows are matched on the
  inputs of the grid as well (circuit + current, id + iq, speed + torque), else the k-th occurrence with
  the k-th; phasors are compared as complex numbers, NaN is a difference. The Studio's generic backend
  shares the code (`compare.py`).
- Reports: `report.md` starts with every doubt the tool returns, including "health check not run" and
  missing estimates, shows each experiment's verdict, warnings and full-machine values above its
  numbers, and says CHECK when checks were inconclusive; figures of the same name no longer overwrite
  each other.
- Tools: arguments are checked before the first FEMM command, so a bad entry does not leave half an
  edit; a failed solve no longer leaves the old field marked as this model's solution; the session
  state follows raw commands in the order they ran, also in a script that fails; script runners close
  stdin and read UTF-8; `femm_run_script` returns a list or dict result whole (FEMM cuts its text at 255
  characters; `femm_eval` warns), and calls made at the same moment no longer share a script or result
  file; file names with a dot (`motor_1.5mm`) keep it; a failed screenshot keeps the
  existing image; block selections no longer toggle themselves off when a point is given twice;
  `femm_circuit_results` gives the resistance at any current.
- Sessions and IPC: session names that would leave the work folder are refused; `timeout` must be
  positive; attaching to a listener that is not FEMM fails in 15 s, not 600 s; launch errors have hints.
- mcp 1.x: the server starts and refuses bad arguments correctly on mcp 1.x as well as on 2.x
  (checked over stdio on 1.10.0, 1.13.1, 1.14.0, 1.18.0, 1.30.0 and 2.3.0; up to 1.13 the server could
  not start before).
- Studio: `queued` is always the first event and `done` is never dropped; a table or closing step that
  fails no longer loses the solved results; request bodies must be JSON objects; refusals by the HTTP
  layer have the JSON envelope and security headers; the token is not logged. On the page: a newer
  choice wins over a slower reply, a double click queues one job, lists keep focus and scroll position
  while a job runs, a broken event stream still ends in the result, and a new launch's address opened
  in the same tab reloads it.

Added

- MCP tool annotations (read-only / not destructive) for the client's permission dialog, and progress
  notifications during experiments (mcp 2.x).
- Reply fields: `non_finite` (where NaN or infinity became null), `value_truncated` (a large value is
  written to a file), `overwrote_existing`, and `reused` / `warning` from `femm_session_open`.
- README quick start and Claude Desktop setup; skills and developer docs follow the changes above.
- Known limits found by the audit (README, skills, `docs/studio.md`) and open follow-ups (`CONTRIBUTING.md`).

## 0.3.0 (2026-12-01)

The template library and FEMM Studio: a parameter schema per model that documentation, a web page
and agents share; six new parametric models (two PM machines, an induction motor, an inductor, a
transformer, a solenoid), a winding designer, an induction-motor torque-slip experiment, live
progress for every experiment, a rotor-rotation animation, and a local web GUI. Measured live on
FEMM 5 build 06Oct2026; numbers in `docs/femm5-facts.md` ("Machine templates", "Induction, inductor,
transformer and solenoid templates", "Air-gap element with the rotor outside"). 98 MCP tools.

Templates

- `templates.py` (pure): registry of parametric templates with a JSON schema per parameter (type,
  unit, default, bounds or choices, nullable, description, display group), `list_templates`,
  `describe`, `validate` (unknown names with suggestions, types, ranges, aliases such as
  `pole_pairs` -> `poles`, and each template's geometry rules: magnets that do not fit, teeth or
  yokes that vanish, infeasible windings, invalid sectors) and `build`. Bad input raises
  `TemplateInputError` (`tool_input`, `hint`). The four benchmarks (ccore, coilgun, spm,
  round_wire) are registered with full specs and explicit units (mesh sizes in problem units,
  verified live); `benchmarks.BUILDERS` and `femm_build_benchmark` are unchanged.
- `winding.py` (pure): star-of-slots designer for 3-phase windings (single or double layer, optional
  coil span): feasibility with a reason, q, periodicity t = gcd(Q, p), per-slot per-layer phase and
  sign, slot offset putting phase A's axis at 0 deg, winding factors for any harmonic order.
- Six new templates, each with an analytic `estimate` and its own `tolerance`:
  - `ipm` (`templates_pm.py`): inner-rotor interior PM, `layout` "flat" or "v", bridges, centre
    rib, air pockets, periodic air-gap element with the rotor inside;
  - `spm_outer`: outer-rotor surface PM, stator inside; by default a periodic air-gap element with
    the ROTOR on its OUTER side (`rotor_method` "age", metadata `air_gap_rotor_side` "outer"), or
    rotate-and-remesh (`rotor_method` "rotate");
  - `induction` (`templates_induction.py`): three-phase squirrel-cage motor, closed or semi-closed
    bars; rotor frame at standstill, time-harmonic at the slip frequency, bars as solid conductors
    in no circuit (ideal end rings, optional `end_ring_factor`), current-fed;
  - `inductor_ei` (`templates_devices.py`): planar gapped EI core, gap in the centre leg or all
    legs; Roters fringing and window leakage estimate (15 %);
  - `transformer`: single phase, two concentric windings, shell or core type; turns ratio (1 %) and
    leakage inductance by the window formula (10 % shell, 15 % core);
  - `solenoid`: axisymmetric plunger solenoid with frame, stop and sleeve gap; Maxwell pull (25 %).
  The PM machines share the SPM stator code (`benchmarks._draw_slotted_stator`; the SPM benchmark's
  command stream is byte-identical) and put the d-axis on phase A at rotor angle 0.
- Metadata keys that say what can be run: `slip_test` and `rotor_angles_one_pitch` (induction),
  `motion` = {groups, direction, step, steps} (solenoid, ccore, coilgun), `inductance_test`
  ({circuits, currents} for L(I) on inductor_ei, {circuits, current} on transformer),
  `air_gap_rotor_side` (ipm "inner", spm_outer "outer").
- MCP tools `femm_template_list`, `femm_template_describe`, `femm_template_build`.

Experiments

- `experiments_induction.torque_vs_slip` and `femm_experiment_torque_vs_slip`: per slip WST torque,
  bar and rotor loss, torque from the bar loss and from the stator flux linkages, psi per phase,
  V/A and power factor at the supply frequency; checks for the air-gap power balance (5 %), phase
  balance (3 %), T(0) and a single maximum; optional averaging over rotor positions
  (`rotor_angles`). At one frozen rotor position the phase balance above 3 % is informational
  (`ok: null`, with the spread and the hint to pass `rotor_angles_one_pitch`): slot leakage
  unbalances the phases at high slip (4.9 / 12.6 / 18.5 % at s = 0.2 / 0.5 / 1; 0.3-0.7 % averaged
  over four positions); it is a hard check when averaged. The air-gap power balance drifts to
  -4.4 % at s = 1 on the default (within 5 %); slot-harmonic rotor losses at the fundamental's slip
  are the likely, not verified, cause.
- Air-gap element with the rotor outside: `gap_side` ("inner" default, "outer") on `cogging`,
  `torque_vs_angle`, `back_emf`, `inductance` (dq) and the animation, and on their MCP tools.
  "outer" steps the outer angle (`mi_modifyboundprop(name, 11, angle)`) and negates
  `mo_gapintegral`, which is the torque on the inner side (both measured). spm_outer by air-gap
  element vs rotate-and-remesh at a 0.2 mm gap mesh: cogging peak to peak +0.05 %; mean torque at
  iq = 10 A vs the dq formula +0.001 % (rotate-and-remesh: +1.35 %); the default-mesh cogging is no
  longer re-meshing noise (0.554 vs 0.786 N m p-p; RMS against dW'/dtheta 4-7.5 % instead of 21.6 %).
- Progress hook `experiments_core.progress(callback)`: every experiment (and torque_vs_slip, one
  event per slip and rotor position) reports each measured step with the row just measured, then a
  done event; a context variable, so it follows the thread that runs the experiment; a raising
  callback never stops the experiment.
- An air-gap-element run whose `gap_side` is opposite to the side the `rotate_groups`' block labels
  sit on is refused before solving (`preflight.require_gap_side`; hint `gap_side='outer'` or the
  rotor's groups); when the side cannot be told (no labels in the groups, labels on both sides) it
  runs as before.
- `cogging` warns (not an error) below 13 samples per cogging period: the virtual-work check is too
  coarse there (SPM, rotate-and-remesh: 9 steps 32.7 % RMS FAIL, 13 steps 10.1 %, 31 steps 3.7 %).
- `torque_vs_angle`: `summary.mean_torque_Nm` is now the trapezoidal mean over the swept angle (the
  one-period mean for a sweep over whole periods with the end point included), and
  `mean_torque_vs_dq` compares the same mean of the FEM and dq torques. It used to average all
  rows, counting the repeated end point twice, so the reported number moves slightly: SPM
  benchmark, iq = 10 A, 0-30 deg, 13 points: 1.4154 -> 1.4249 N m (dq 1.4279; the README's
  1.415); SPM by the air-gap element, 4 points: 1.3961 -> 1.4230 N m; ipm v, 13 points: 3.5547 ->
  3.5355 N m.
- `femm_health_check` / `diagnostics.run` take `not_applicable={rule_name: reason}`: the rule is
  still computed and listed, with `ok: null` and the reason (unknown names are an input error).
  Templates return it as `health_not_applicable`; round_wire's A = 0 circle is its return
  conductor, so its `outer_boundary_far_enough` (10.4 %, FAIL before) is not applicable there.
  `femm_report` takes the same argument for its health section and, without it, reuses the map the
  last `femm_health_check` on the same model was given (`health_not_applicable` in its result says
  which); a report on round_wire no longer lists that rule as a FAIL.
- Pre-solve mesh size estimate (`mesh_estimate.py`, `templates.mesh_check`): the builder is replayed
  into a geometry recorder and the drawing's faces get area, perimeter and thin-gap terms fitted to
  FEMM 5 element counts (26 cases, estimate / actual 0.55-1.50; `docs/femm5-facts.md`, "Mesh size
  estimate"). `templates.build` adds `mesh_estimate` to the metadata (so `femm_template_build`
  returns it) and, above 200k estimated elements, a `warning` that is also in `warnings`; the Studio
  shows it under the form before a run. Nothing is refused: thin gaps, small mesh sizes and many
  poles remain valid parameters.
- Studio: the cogging `steps` field's minimum and hint follow `periods` (13 samples per period,
  `offers.COGGING_MIN_RULE`, the rule the server enforces) instead of a fixed 13.
- `femm_run_lua` no longer passes the script path and arguments through `cmd /c femm-lua.bat`, where
  an argument such as `& echo pwned > f` ran a second command (measured). On Windows it starts the
  bundled `lua4.exe` with the preamble the .bat builds (no shell; arguments arrive as text in the
  script's `arg` table); if the installed .bat does not have the known shape it falls back to cmd.exe
  and refuses the characters cmd.exe interprets. The POSIX launcher was already called with an
  argument list.
- `mutual_reciprocity` of the inductance matrix is informational for a model with nonlinear B-H
  data (secant mutuals at one test current per winding are not the same ampere-turns;
  M12(0.1 A) = M21(0.05 A) on the M-19 transformer) and stays a hard 3 % check for linear models,
  with or without magnets.

Torque-speed and efficiency map (PM machines)

- `dqmap.py` and `experiments_dqmap.dq_map` / `femm_experiment_dq_map`: flux-linkage map psi_d(id,
  iq), psi_q(id, iq) and the FEM torque on a grid, each point the mean of 3 rotor positions over 60
  electrical degrees (one period of the dq ripple; measured: 3 positions within 0.4 % of the
  full-period mean, one position up to 11 % off); iq < 0 mirrored and verified by 2 solves at -iq.
  Checks: `torque_dq_vs_fem` (2 % RMS), `dq_symmetry_in_iq` (2 %), `dq_map_integrability`
  (d psi_d/d iq = d psi_q/d id, 5 % of the self incremental inductance, fixed before measuring).
  Map saved as `flux_map.npz` + `.json` with its conventions.
- `performance.py` (pure, numpy): tensor cubic-spline interpolation of the map, MTPA, base speed,
  maximum speed (or unbounded), minimum-current operating point per (speed, torque) inside the
  current and voltage limits (MTPA, field weakening and MTPV from one rule), envelope, copper loss,
  DC phase resistance estimate with an end-winding length, iron-loss law (kh f + ke f^2) B^2 +
  kex (f B)^1.5 per harmonic with coefficients as inputs. Tested against closed forms of a linear
  machine (R = 0 and R > 0, both field-weakening cases) within 0.5 %.
- `experiments_dqmap.efficiency_map` / `femm_experiment_efficiency_map`: torque-speed envelope with
  power, efficiency estimate over speed and torque, operating trajectory, from a measured or reused
  map (`map_path`); V_max = V_dc / sqrt(3) (linear SVPWM, stated); iron loss optional, from element B
  waveforms over one electrical period at 3 x 3 operating points (air-gap element only), preset
  `m19_femm_example` = the coefficients of the core-loss example shipped with FEMM 5 (the materials
  library has none). Never PASS (`efficiency_is_an_estimate` is informational) and always `doubts`.
  Live on ipm / spm / spm_outer: every map check passes, 5 off-grid points within 0.003 % of a direct solve (the maps are nearly linear at the default currents), iron loss
  1.26 / 1.47 x a tooth-and-yoke hand estimate (`docs/femm5-facts.md`, "dq maps").
- Studio offers both for machines with poles, three circuits and a magnet (iron loss only with an
  air-gap element); `reporting.doubts` carries an experiment's own `doubts`; `Run.finish(extra=)`;
  example `examples/templates/run_efficiency_map.py`; gallery image `ipm_v_efficiency_map.png`. 98 tools.
- Under saturation (ipm map to 30 A, Lq falling to 45 % of its origin value) the 7-point spline still
  matches 5 off-grid direct solves within 0.022 %. Studio caps a dq / efficiency job at 1000 solves
  (cross-option check of grid and iron loss); every efficiency number carries "estimate" and the
  neglected losses (`summary.neglected_losses`, plot note, gallery caption, template page).
- Review fixes: iron loss on a 1/N sector is full machine (element volumes x N; was 1/N); dq_map /
  efficiency_map rows and summary are labelled full machine on a sector; partial-load rows are MTPA or
  FW, MTPV only on the envelope; MTPA angle bound for maps whose iq range is below i_max (and a clean
  refusal when the current circle misses the map); maps (format 2) carry their identity (model
  signature, sector factor, circuits, i_max, theta0) inside the .npz and a mismatching `map_path` is
  refused; iron loss needs `slots` or `loss_steps` and the doubt names the resolved harmonic orders;
  planned solves checked against `max_solves` (default 2000); `phase_resistance` takes series turns per
  path (R = rho N l / (a c) for c paths); doubts name the copper temperature (Studio: winding
  temperature option), minimum-current (not minimum-loss) points and the motoring-only quadrant.
- The MCP initialize handshake reports `serverInfo.version` = the package version (mcp 2 `version=`;
  the mcp 1.x fallback sets it on FastMCP's low-level server).

Animation

- `animation.py` and `femm_animate_rotation`: rotor-rotation GIF, one magnetostatic solve per angle
  (rotate-and-remesh or air-gap element, inner or outer rotor), fixed |B| colour scale and fixed
  flux-line levels, angle and torque per frame; the model is restored afterwards. Not a transient
  simulation.

FEMM Studio (`python -m femm_agent --studio`, console script `femm-studio`, `docs/studio.md`)

- A local web page (standard-library HTTP server on 127.0.0.1, vanilla HTML/CSS/JS, no external
  requests): template form generated from the registry with validation as you type, cached
  geometry preview, a job queue (one FEMM engine per job, cancel stops it), live progress and curve
  over Server-Sent Events, health verdict next to every number, analytic estimates vs FEM,
  downloads and a reproducing Python snippet. Host, Origin and per-launch token checks.
- Experiments offered from metadata keys, never template names: rotating machines (cogging,
  back-EMF, torque vs angle, Ld / Lq, animation; `gap_side` from `air_gap_rotor_side`), torque vs
  slip with a live curve (induction), force vs position (solenoid, ccore, coilgun), inductance vs
  current (inductor), inductance matrix (transformer, inductor, actuators).
- "Parameters used" next to the results (changed-from-default values highlighted, experiment
  options listed) and "Load these parameters into the form".
- Cogging steps are at least 13 per cogging period, with the reason in the field hint.
- Analytic estimates are graded PASS / CHECK / FAIL only against a tolerance the template states
  for that estimate; otherwise FEM, estimate and their ratio are shown as informational ("no
  tolerance stated"). The solenoid states 12 % for its gap flux density (force goes as B^2, force
  tolerance 25 %).
- A job reopened from the queue draws its curve from the chart spec stored with the job, not from
  the template currently in the form.

Security

- String arguments could leave their string literal and run as code inside FEMM. This flaw
  predates 0.3.0 (it is in `ipc.encode_arg` since 0.1.0) and reached every string argument of every
  tool; in 0.3.0 it also reached `femm_template_build` and the Studio's `/api/preview` and
  `/api/jobs` (for a holder of the token). The engine evaluates a request line as MicroPython
  source and the client doubles every backslash, so `encode_arg`'s `\"` arrived as `\\"` and the
  quote closed the literal (`mi_getmaterial('x",str(1/0))#')` answered "divide by zero"; a material
  name passed to a template wrote a file; measured, `docs/femm5-facts.md` "Request line escaping").
  `ipc.encode_str` now refuses `"` and control characters with an input error (`ipc.ArgumentError`,
  hint) instead of escaping them (no escape survives the doubling) and turns `\` into `/`; numbers
  are sent through `int`/`float`'s own repr; NaN and infinities are refused. Template name
  parameters (materials) are allow-listed in `templates.validate` (printable, no quotes or
  backslashes, at most 100 characters), so the Studio refuses them before FEMM. The parametric
  runner's `exec(open(...))` path is encoded the same way. `femm_eval`, `femm_run_script`,
  `femm_run_lua` and `femm_call` still run code by design; the Studio has no path to them.
- Studio: the browser is opened through a user-only launcher file, so the token is not on a
  command line other local users can read; on Windows the port is bound with `SO_EXCLUSIVEADDRUSE`;
  every connection has a 30 s socket timeout (idle connections no longer pin a thread).

Fixes

- Every count parameter of a template has a maximum (slots, poles, rotor bars, coil span, sector:
  1000; turns: 1e6): `validate("ipm", {"slots": 3e6})` took 16 s and the Studio validates on every
  keystroke. The machine checks run the geometry before the star-of-slots winding.
- `abc_radius` is checked against what the builder draws for inductor_ei, transformer and solenoid
  as well as ccore: `abc_radius = 5` validated and then failed at the solve with "a region has no
  material assigned". The computed extent is the measured meshing threshold (0.99 x fails, 1.01 x
  solves, all five layouts); validation asks for 1.1 x. A live audit of extreme-but-valid values
  (72 parameter sets over the ten templates, 65 of them valid) found two more models that validated and failed to
  mesh: round_wire now refuses an air annulus thinner than 1 % of the wire radius (0.02 % failed,
  0.1 % meshed) and induction a rotor bridge thinner than 0.2 mm (0.02 mm failed, 0.05 mm meshed).
- `experiments.sweep_mean` sorts the (angle, value) pairs and averages repeated angles:
  `sweep_mean([0, 20, 10], [1, 2, 3])` returned 0.5 instead of 2.25.
- `inductance_test` metadata (inductor_ei, transformer) holds exactly the keyword arguments of
  `femm_experiment_inductance`; its note moved to `inductance_test_note` and the 2 T current to
  `current_2T_centre_leg_A`, so the documented `femm_experiment_inductance(**inductance_test)` works.
- `mutual_reciprocity` decides linearity from the B-H data alone: a PM model with linear iron gets
  the hard 3 % check again (magnets add a constant flux the zero-current solve subtracts; measured
  on the SPM with linear iron: asymmetry below 1e-6).
- Studio: rotation animations are capped at 72 frames (the limit and the memory cost are in the
  field hint; frames are stored as int32 / float32); the cogging minimum scales with the number of
  periods (12 x periods + 1 steps); the preview cache's LRU update happens under a lock (a hit could
  be evicted between lookup and `move_to_end`: HTTP 500); a cancel that arrives while the job's
  engine is starting stops the job before the build; only the 20 most recent finished jobs stay in
  memory (their folders stay on disk).
- `energy_equals_coenergy` reported FAIL for W' < W in a nonlinear model, which is normal for steel
  below its maximum-permeability point (default inductor_ei and solenoid: W'/W = 0.984 / 0.980).
  It is now informational there (`ok: null`, CHECK); linear models keep W = W' (2 %).
- `femm_health_check` sent numpy booleans to MCP clients as the string `"True"` / `"False"`; check
  results now carry Python booleans.
- Build label: docs and messages said "build 20261101 (1144)", which has no source; they now use
  what the executable reports (`femm_headless.exe --version`: v5.0 06Oct2026), the same install.
- Checked, not a bug: the ipm air-gap annulus has its `<No Mesh>` label (FEMM stores it as a
  `[NumHoles]` row, which block-label listings do not show); without it the solve fails.

Build and tests

- Published on PyPI as `femm-studio` (`pip install femm-studio`); only the distribution name
  changed: the import package stays `femm_agent`, the MCP server `femm`, the console scripts
  `femm-mcp` and `femm-studio`. PyPI metadata (licence expression, classifiers, project URLs), the
  long description is README.md with absolute GitHub links (hatch-fancy-pypi-readme, build-time
  only), the sdist leaves out the video and GIFs, `--version` / `--doctor` name `femm-studio`.
  `.github/workflows/release.yml` publishes with Trusted Publishing on a GitHub release (tag must
  equal the version; TestPyPI by manual run); owner steps in `docs/releasing.md`.
  `femm-studio --mcp` runs the MCP stdio server only (as `femm-mcp`), so `uvx femm-studio --mcp`
  works; `server.json` describes it for the MCP registry (not yet published there).
- numpy is a core dependency (the experiments import it unconditionally); the `plots` / `dev`
  extras keep matplotlib; the `dev` extra adds pypdf (the manual-section tool and its live test).
- Offline: `test_winding.py`, `test_templates.py`, `test_templates2.py`, `test_gap_side.py`,
  `test_progress.py`, `test_animation.py`, `test_studio.py`. Live: `test_live_templates.py`,
  `test_live_templates2.py`, `test_live_spm_outer_age.py`, `test_live_studio.py` (a preview of every
  template, one job per machine and per new template through the HTTP API).
- Docs: README rewritten as a guide for engineers (three ways to use it, a gallery of the ten
  templates, how the suite talks to FEMM, the verdict system, limits); `scripts/make_gallery.py`
  builds `docs/images/gallery/` live (annotated geometry, |B| maps, rotation GIFs, curves,
  `headlines.json`); `scripts/gen_template_docs.py` writes one page per template in `docs/templates/`
  from the registry, checked by `tests/test_template_docs.py` (drift, links, image budgets);
  `examples/templates/run_*.py` for the six new templates.

Reliability, agent documentation and Studio UX (three review packages, integrated and tested together)

Measured on FEMM 5 build 06Oct2026; transport and engine facts in `docs/femm5-facts.md` ("Core
reliability"). No existing tolerance or computed result changed; the speed-ups are bit-identical.

Reliability and speed

- One request/reply exchange at a time per engine link (`FemmLink.lock`, re-entrant), and the
  session table is locked: parallel tool calls on one session no longer corrupt the wire framing
  (reproduced offline: 4 threads on one link got each other's replies). Opening a session from
  several threads launches one engine.
- Reply framing: chunks are collected and only the new one is searched (4.6 MB reply: 245 ms ->
  15 ms); a reply carrying newlines (a string value) is consumed whole; the late reply of a call that
  timed out is skipped instead of being taken as the next call's reply; `close()` from another thread
  stops a blocked call within `wait_lock` seconds.
- Bulk arrays (`mo_getallnodes/elements/b/a`): all-real replies are parsed by Python `float()` per
  token without the regex and double conversion, bit-identical (50k elements: 361 ms -> 56 ms for the
  element table), used by `Ops.bulk`, the iron-loss sweeps, the animation and `femm_mesh_arrays` /
  `femm_field_stats` (ints stay ints there). Complex (AC) replies keep the former parser.
- Ports: free-port checks bind instead of connecting (a connect probe cost 0.2 s per free port on
  Windows); `pick_free_port()` without a start asks the OS; `launch(port=0)` (and `None`) retries once
  on a fresh port when another process takes it during start-up; a launch takes 0.09 s instead of 0.76 s.
- Engines started by `launch()` die with their Python process even when it is killed hard: Windows
  kill-on-close job object (measured: before, an engine lingered > 120 s when the parent died during
  start-up or a solve; now gone within 1 s), plus an atexit close. Attached engines are never touched.
  macOS / Linux: atexit only (no stdlib equivalent; documented).
- Sweeps keep the post-processor open between steps: `mi_loadsolution` replaces the solution in place
  (identical replies measured, DC and AC) and every `mo_close` + reload cycle left about 9 MB in the
  engine; an experiment battery ended at 16.5 MB engine memory instead of 334 MB.
- `experiments_core.final_solve(False)` skips the closing re-solve of an experiment; FEMM Studio jobs
  use it (one solve less per experiment; health check and field map run before the experiments).
- `femfile`: solution arrays are built once and returned read-only; `read_solution_nodes` reads the
  node table only (ipm .ans: 283 ms -> 30 ms). Rotation animation with the air-gap element reads the
  mesh on two frames (compared by hash) and then only B; one figure, one LineCollection outline and ONE
  GIF palette for all frames (no shimmer; ipm 24 frames 2.67 MB -> 2.22 MB).
- `dqmap.waveform_sums`: one FFT per waveform set shared by the loss sums and B1 (bit-identical);
  `performance_map`: constant-torque loci once per torque level (bit-identical rows, 99 -> 22 ms).
- `femm_export_pyfemm_script` / `femm_journal` mark an export as incomplete when the 5000-line
  journal cap dropped commands (`FemmLink.journal_dropped`).
- End to end, identical numbers: an ipm Studio job (cogging + 24-frame animation) 64.5 s -> 48.8 s;
  `run_efficiency_map.py --quick` unchanged (176 s vs 183 s, solve-bound).
- Tool calls on one session are serialised: `run_tool` holds a per-session re-entrant lock
  (`SessionManager.call_lock`) for the whole call, so two parallel calls on one session run one after
  the other at command level (one cannot move geometry while another solves); calls on different
  sessions still run concurrently, a tool calling a tool on the same session re-enters, the order is
  always session lock -> link lock, and `femm_session_close` does not take it (closing interrupts a
  call in flight). `tests/test_session_call_lock.py`.

Agent documentation

- Factual fixes in the skills: the router lists all 98 tools (the templates, `dq_map`,
  `efficiency_map` and `femm_animate_rotation` were missing) and no longer calls winding layout and
  efficiency "not covered"; tool-map group counts follow the registry; femm-magnetics no longer
  calls BdryFormat 7, periodic boundaries and propnum 11 unexercised (measured in 0.2.1 / 0.3.0);
  the `mutual_reciprocity` text in femm-experiments and femm-health-check matches the code (hard
  check whenever the B-H data is linear, magnets or not); femm-troubleshooting starts with
  `femm_doctor`, its error reference quotes the current hints; `Aluminum, 1100` spelled as in the
  library; `data/commands_summary.md` marks the `getprobleminfo` and `modify*` indices verified
  since 0.2.0.
- `ipm_gap_b` is registered in `femm_estimate` (unit, assumptions, 25 % tolerance): 26 estimates.
- The FEMM 4.2 -> 5 material rename map moved from `materials.py` into
  `data/materials/name_index.json` (`fem42_legacy_map`); the lookup result is unchanged.
- The sdist now carries `.claude-plugin/`, `.mcp.json`, `CLAUDE.md` and `video/README.md`, so the
  offline tests pass from an unpacked sdist (links to the excluded GIF / MP4 files are skipped only
  there); CI runs that check (`tests.yml` job `sdist`, and in `release.yml`).
- `scripts/sync_agent_docs.py --write / --check` regenerates the tables in the skills that are
  projections of code or data, between `<!-- BEGIN GENERATED: id -->` markers: the router's tool
  table and the tool-map counts (from the registered tool groups), the FEMM 4.2 rename tables (from
  `name_index.json`), the message-hint and input-error-class tables (from `MESSAGE_HINTS` and every
  `tool_input` exception), the `femm_check_rule` and health-check rule names and the estimate
  inventory. `tests/test_agent_docs.py` runs it and checks in both directions what a generator
  cannot own: every registered tool has a tool-map row in its group's section and every `femm_*`
  name in any Markdown file is registered; relative links and `#anchors` resolve; skill reference
  files exist and none is orphaned; estimate registry parity and the counts in prose; the skills
  badge; every template in femm-machine-design and the examples README; rename targets exist in the
  material data; the hand-written hint table quotes the code; skill frontmatter.
- `AGENTS.md` is the vendor-neutral developer guide (names, commands, module map, invariants, a task
  router); `CLAUDE.md` imports it (`@AGENTS.md`) and keeps only Claude Code notes. Playbooks in
  `docs/dev/`: adding-a-template, adding-tools-and-checks (with the FEMM 5 facts the design rests on),
  studio-architecture, docs-and-skills. The sdist carries `AGENTS.md`.
- `femm_doctor` reports the skills as PASS when the packaged skills are intact (served by
  `femm_guide` and the resources) instead of warning that none is installed for Claude Code.
- `femm_facts()` without a query returns a section index (heading, slug, lines, hint) instead of the
  whole 69 kB file; `femm_facts(full=True)` returns the file.
- MCP resources `femm://skills`, `femm://skills/{topic}`, `femm://skills/{topic}/{reference}`,
  `femm://facts/index`, `femm://facts/{section}`, `femm://templates`, `femm://templates/{name}` and
  three prompts (`build_and_verify_device`, `audit_fem_model`, `port_femm42_script`); measured with a
  stdio client on mcp 2.3.0 and 1.30.0.
- `femm-mcp --profile compact` (also `python -m femm_agent --profile compact` and `femm-studio --mcp
  --profile compact`) registers 54 core tools; every other FEMM command stays reachable through
  `femm_call`. The default profile is unchanged (98).
- Every tool parameter is documented (docstring or `Field(description=...)`); the experiment tool
  descriptions are a short contract with per-parameter descriptions, the physics detail is in the
  femm-experiments skill. Skill descriptions are at most 450 characters, with their trigger phrases
  checked by a test.
- The advertised `tools/list` is leaner (validation unchanged): descriptions dedented, pydantic's
  generated schema titles dropped; long docstrings
  (`femm_animate_rotation`, `femm_health_check`, `femm_estimate`, the dq / efficiency maps) cut to a
  contract. Full profile 108,531 -> 96,396 bytes, compact 58,501 (stdio, mcp 2.3.0); a test caps both.
- The "no magnetics document" hint also names `femm_template_build`. `tests/test_security.py` finds
  the material data through the package, so the CI sdist job installs normally (not editable).
- `AGENTS.md` module map, `docs/dev/adding-tools-and-checks.md` (session and link locks, the bulk
  fast path, no `mo_close` between sweep steps and why) and `docs/dev/studio-architecture.md` (compare
  endpoint, dark image twins, `theme.js`, pane and storage state, `final_solve(False)`, OS-picked
  ports) describe the combined code.

FEMM Studio: layout, comparison, dark images

- Layout: draggable / keyboard splitters and hide buttons for the side panes (widths remembered per
  browser); below 900 px the panes stack with the views pinned on top while editing. Parameter
  groups collapse (mesh, domain, solver collapsed by default) and count changed / invalid fields;
  compact rows keep the parameter key; Ctrl+Enter runs.
- Geometry view: scale bar, r = 0 axis and r / z naming for axisymmetric models, cursor
  coordinates (x, y and r, theta), hover readout cleared on leave, a stated refit rule, parameter
  group hover highlighting the regions it shapes, magnets tinted by polarity (magnetisation against
  the radius). The preview graph splits edges at T-junctions as FEMM's mesher does.
- Run view: one live chart per experiment with a switcher; the flux-linkage and efficiency maps
  show the (i_d, i_q) grid filling in, coloured by torque; a job without a sweep opens the field
  map when it finishes; a notice when the form no longer matches the job on display.
- Results: compare with a previous job (`GET /api/jobs/<b>/compare/<a>`, read-only, token and
  job-id checks, no path input): parameters that differ, headline deltas each with the weaker
  verdict of its two numbers, `reporting.compare_results` per common experiment with both curves,
  both jobs' doubts. Click a plot, field map or animation to open it larger.
- Dark theme: the field map and plots are shown dark (every job PNG gets a `name.dark.png` twin
  from `plotting.py`'s new `theme="dark"`; downloads and reports stay light); one dark token block
  in `studio.css`, the theme set before first paint by `theme.js`. The plot palette follows the
  Studio tokens (chart blue, flux / copper orange) and `plot_field` draws outlines as one
  LineCollection.
- The rotation animation has a dark twin too: `animation.render_animation(theme=)` takes its colours
  from `plotting.PALETTES` (the light GIF now uses the same surface, inks and flux / copper orange as
  the other figures), and inside `plotting.dark_companions()` `animate_rotation` also writes
  `animation.dark.gif` from the same frames, |B| scale and levels. Measured on an ipm job (cogging + 24
  frames): the dark render takes 2.9 s, the job 51.5 s instead of 48.7 s (+5.7 %). An image without a
  dark twin is framed light in the dark theme.
- A builder's `GeometryError` (or any `tool_input` error raised while drawing) in a preview is a 400
  input error with its message and hint, like a `TemplateInputError`, and keeps the preview engine;
  it was a 500 "preview build failed". `docs/studio.md` now says what the code does: estimates are
  graded only against a tolerance the template states, otherwise shown as INFO.
- Compare tables never break a number mid-digit (labels wrap between words; a narrower pane scrolls).

Review of the integrated packages (twelve findings, each with a test that failed before the fix)

- Parallel launches: two threads with `launch(port=None)` both chose 48015; the loser's handshake was
  reset (not retried) and could kill the engine the other link used (2 of 4 trials). Launches are now
  serialised per process, every auto launch (`None` or `0`) takes an OS-picked port (48015 is left to
  batch runs and the user's femm_gui), any failure before the first answer is retried on a fresh port
  (3 tries), the first exchange watches the launched process (a connection that reached another
  listener fails within 0.1 s instead of 15 s), and only the process the launch started is killed.
- A reply whose first line exactly fills a 65536-byte receive (`"x"*65535+chr(10)+"y"`) no longer
  shifts every later reply: a zero-timeout select after the newline picks up the rest (about 7 us per
  call, measured); single-line replies never wait.
- `port_is_free` / `pick_free_port` raise `FemmLinkError` with a hint for ports outside 1..65535 and
  clamp a range at 65535 (were OverflowError). `FemmLinkError` carries an optional `hint`.
- "still busy with an earlier call that timed out" gets its own hint (wait and retry, or
  `femm_session_close`); a timeout gets the timeout hint; both were "the engine is gone".
- A tool call waits at most `SessionManager.busy_wait` s (`FEMM_AGENT_SESSION_WAIT`, default 5) for
  its session and then answers `ok: false` "session 'x' is busy with <tool> for N s"; status tools
  never wait.
- Compact profile: adds `femm_session_list`, `femm_session_close`, `femm_set_block_prop`,
  `femm_set_group`, `femm_create_mesh`, `femm_file_summary` (54 tools, tools/list 62,340 bytes; full
  96,230); any hint, `next` field or prompt naming a tool outside the profile says how to reach it.
- `femm-studio --mcp` accepts `--profile`, still refuses the Studio options (server.json unchanged).
- The Studio preview's T-junction search is near-linear (8000 co-circular nodes: 38.6 s -> 0.2 s),
  with identical graphs on the fixtures and all ten templates.
- The femm-scripting skill keeps the post-processor open between sweep steps (it advised `mo_close()`
  per step, about 9 MB leaked each).
- The two local review notes are excluded from the sdist. Tests: the performance-map reference is a
  verbatim copy of the pre-change code; wall-clock asserts removed; the attach test drives
  `ipc.connect()`; backticked paths in AGENTS.md and docs/dev resolve; Markdown docs are collected from
  git-tracked files, so untracked notes no longer change the test count (703 vs 705).

## 0.2.1 (2026-11-09)

Closes the last open item of 0.2.0 (sector models), measured on FEMM 5.0 build 06Oct2026.

- `femm_build_benchmark("spm", params={"sector": N})` (`benchmarks_sector.py`): 1/N of the SPM
  benchmark with one periodic / antiperiodic boundary per region on each cut line and an
  (anti)periodic air-gap element; refuses `rotor_method="rotate"` (rotate-and-remesh cannot keep
  the cut lines matched) and sectors that do not divide the slots, poles or winding.
- Measured scale rule (full machine vs N = 2 and N = 4, 12-slot 4-pole SPM): flux linkage, EMF,
  coenergy, energy, circuit resistance (DC and 50 Hz) and coil resistive loss of a sector are x N
  within 0.05 %, inductance x N within 0.12 %; the air-gap element torque (`mo_gapintegral`) of a
  sector is already the full-machine torque (within 0.05 %). Iron losses: x N expected,
  unmeasured. The 0.2.0 warning
  ("torque and flux linkage are for the sector as drawn; multiply by N") was wrong for the torque.
- Experiments on a 1/N sector add `full_machine` {factor, rule, summary, notes} (rows and summary
  stay as drawn). Virtual-work and dq torques are put on the full-machine footing of the gap torque,
  so `mean_torque_vs_dq`, `torque_vs_virtual_work`, `torque_fem_vs_dq` and `psi_pm_vs_analytic` no
  longer fail on sectors by the factor N; with WST torque on a sector the dq checks are not
  applicable. `inductance` and `ac_sweep` now detect sectors too.
- Pre-flight refusal no longer rewrites the session document: when the file on disk equals FEMM's
  state, FEMM is pointed back by close / re-open / reload instead of `mi_saveas` (it still saves
  when there are unsaved edits).
- Settled live: `ei_/hi_/ci_getprobleminfo` return `[type, depth, unit]` (no frequency, also for
  current flow; `data/commands.json` return text corrected), `mo_makeplot` returns the number of
  points, the 4.2 material-rename error path. docs/femm5-facts.md has no open questions left from
  the audit.
- Tests: `tests/test_sector.py` (fixture geometry from FEMM-written sector files, scale logic,
  builder commands, refusal path), `tests/live/test_live_sector.py` (sector x N vs full machine).

Review fixes (same release):
- `build_spm(sector=...)` validates its argument: None or 1 is the full machine, a whole number
  N >= 2 valid for the machine builds 1/N; anything else (2.5, 1.9, 0, -4, True, "2") raises
  `SectorError` listing the valid values (`benchmarks_sector.valid_sectors` / `resolve_sector`).
  Before, 2.5 built 1/2 and 1.9, 0, -4, True built the full machine without notice.
- The `build_spm` docstring said full-machine torque is N x the sector value; it now states the
  measured rule (air-gap element torque x 1).
- Experiments refuse `method="rotate"` on any detected sector before any geometry moves, with a
  hint naming `method="age"` and the model's air-gap boundary (it used to warn only). Measured: the
  rotated sector solves up to 7.5 deg, then fails with `a region has no material assigned` (exit
  code 10), part-way through a sweep. Live test: refusal, document bytes unchanged, the AGE run
  afterwards equals a run on a fresh model.
- `full_machine` gains `columns` {full_machine, as_drawn, same} and per-column `notes` (also the
  summary keys already full-machine, e.g. `torque_dq_*` beside as-drawn WST `torque_fem_*`), so a
  driven torque table no longer mixes footings silently (`preflight.footing`).
- A sector angle that does not divide 360: `mean_torque_vs_dq`, `torque_vs_virtual_work` (air-gap
  element torque), `torque_fem_vs_dq` and `psi_pm_vs_analytic` return not applicable with the
  reason instead of failing on mixed footings (`Run.scale_unknown`, `Run.sector_mismatch`).
- A failure while pointing FEMM back after a pre-flight refusal is no longer swallowed: it is in
  the error hint (with `femm_open(path=...)`) and `session.notes["point_back_error"]`, and when
  `mi_close` went through the session is marked as having no document open. The docstring states
  that a document FEMM did not write may be re-saved unedited.
- `inductance` / `ac_sweep` (and their tools) take `center` for sector detection, like the
  rotating experiments; `parameters.center` is reported.
- Stale text: `data/commands.json` `*_getprobleminfo` descriptions no longer say "unverified"; the
  back-EMF tool docstring states the 0.05 % bound of `SCALE_RULE`; docs/femm5-facts.md and the
  experiments / health-check skills describe the refusal, column footing and non-dividing sectors.
- Tests: `tests/test_sector_review.py`, including an offline check that the sector builder's
  boundaries, circuits, segment boundary counts, block labels, `<No Mesh>` holes and sector angle
  match the FEMM-written fixtures `tests/fixtures/spm_age_sector{2,4}.fem`.

## 0.2.0 (2026-11-08)

Theme: an agent must not get a wrong or unchecked number out of the server silently. Every
behaviour change has an offline test against the fake engines in `tests/`; the live suite
(`pytest -m live`, 28 tests) passes on FEMM 5.0 build 06Oct2026.

Breaking:
- Tool `femm_experiment_backemf` renamed `femm_experiment_back_emf` (no alias). The module function
  is `experiments.back_emf` (`experiments.backemf` kept as an alias); its result `experiment` is
  `"back_emf"`.
- `drive` / `dq` dicts (torque vs angle, inductance) now need `poles` or `pole_pairs`; a missing
  pole count used to default silently to p = 1.

Unchecked results are visible:
- `health.summarize` (every `health_summary`, `femm_health_check` summary) adds `verdict`: PASS (none
  failed, >= 1 passed, none inconclusive), CHECK (nothing applicable or some ok = null), FAIL.
- Sessions carry `checked` (in `femm_session_list`); it is reset by every solve / load / opened
  solution / experiment and set only by `femm_health_check`. `femm_solve` and `femm_load_solution`
  return `checked: false` and `next`, the exact health-check call (with the model's label groups).
- `femm_report` returns `doubts` ("health check not run on this session", "no analytic estimate
  attached", "planar depth left at default", experiments with failing checks);
  `femm_compare_results` returns per-side `doubts`. `femm_status` returns `next_steps` (the 7-step
  loop).
- Server instructions: the loop, "ok:false is a stop sign", "no number before femm_health_check /
  an experiment health_summary", and "call femm_guide if your client did not load the skills".

Experiments:
- Pre-flight before the first solve: a requested group with no objects or an absent circuit is
  refused, listing the groups / circuits present (`femm_set_group` / `femm_add_circuit` hints).
  `rotate_groups` is checked only for `method='rotate'`.
- Sector detection from periodic / antiperiodic boundaries: `warnings` says the torque and flux are
  for the sector as drawn and flags slots / poles that are not whole per sector.
- `femm_experiment_inductance(currents=[...])`: L(I) rows (circuit, current, psi, L_secant,
  L_incremental by finite differences through 0 A) with csv / json / png.
- `femm_experiment_force_vs_position`: `position` documented as the displacement from the model as
  saved (gap = g0 + position). The model is re-solved at the restored position as before, but the
  session's `solved` flag is now truthful: results carry `left_solved`, and a failed final solve
  leaves `solved` false with `next: femm_solve(...)` and a warning (it used to be swallowed).
- Every experiment result adds `warnings` and `left_solved`.
- `experiments.py` split: inductance / AC sweep / parametric moved to `experiments_sweeps.py`
  (re-exported, pure move) and the checks to `preflight.py`.

Hints are the next action:
- `ToolInputError` without a hint, unrecognised FEMM errors and plain `ValueError`s are looked up in
  a message -> hint table (`tools/_common.MESSAGE_HINTS`). Experiment input errors are
  `ExperimentInputError` / `PreflightError` (still `ValueError`s) and come back as input errors with a
  hint, without a traceback. Timeout hints name the parameter and a value (2x the current timeout).

Vocabulary aligned with the jmag suite:
- `poles` (= 2p, preferred) accepted wherever `pole_pairs` was (`femm_experiment_back_emf`, `drive`,
  `dq`, `femm_estimate` formulas); exactly one must be given.
- `femm_estimate`: `carter_factor` alias of `carter_coefficient`. `femm_check_rule`:
  `power_balance_ac` (alias `power_balance`).

Estimates:
- `femm_estimate(name, args)` returns `{name, value, unit, formula, assumptions,
  expected_fea_tolerance_pct}` (tolerances from the project benchmarks, 10 % where none exists).
  `fem_value=` adds `verdict` PASS (<= tol) / CHECK (<= 2 tol) / FAIL with `diff_pct` and the
  FEM / formula ratio. `femm_estimate()` lists every formula with its arguments.
- `femm_circuit_results` docstring: `inductance_H` is the secant psi / I and is meaningless with
  magnets.

Packaging and meta tools:
- `femm_guide(topic, reference)`: the skills for clients that did not load them; the skills and
  `docs/femm5-facts.md` ship in the wheel (`femm_agent/skills`, `femm_agent/docs`); `femm_facts`
  reads the packaged copy first.
- `femm_doctor` and `python -m femm_agent --doctor [--json]` / `--version`: PASS / WARN / FAIL rows
  with a `fix` (install, executables, port 48015, mcp, numpy / matplotlib / pypdf, state and work
  dirs, skills, catalogs).
- One-time, opt-in GitHub star offer (was Unreleased): on first use `femm_status` / `femm_selftest`
  carry `first_run_note` and `first_run_action`; `femm_star_repo` ("star" via `gh` with a browser
  fallback, "open", "dismiss") records the answer in `state.json` under `FEMM_AGENT_HOME`.
Verified live on FEMM 5.0 build 06Oct2026 and recorded in `docs/femm5-facts.md` /
`tests/live/test_live_v020.py`:
- WST torque (block integral 22) is about the origin, counter-clockwise positive.
- Planar conductor results (electrostatic charge, heat flux, current-flow current) are totals over
  the depth; unassigned outer edges are zero-normal-flux edges.
- `femm_build_benchmark("ccore", params={"gap": g})` sets each of the two gaps to g.
- `femm_experiment_force_vs_position` leaves the saved position solved (identical B and force).
- A single brace or missing key in a parametric template fails that case with KeyError; the other
  cases run. No command drift against the catalog on this build.
- 25 tool docstrings rewritten for LLM callers (units, examples, return keys, caveats);
  `femm_set_block_prop` / `femm_set_node_prop` document their full-replacement semantics.
- `tests/test_catalog_vs_pyfemm.py` finds pyFEMM through `FEMM_DIR`.

Review fixes (before release):
- A requested circuit with no coil labels (or zero turns) is refused before solving; default
  circuit lists skip such circuits with a warning. Renaming a circuit with mi_modifycircprop drops
  its label links on FEMM 5 (verified). `energy_consistency` fails when a current flows but the
  energy and 1/2 sum I psi are both ~0.
- `L_incremental` uses central differences inside and first-order one-sided ends (no negative
  slopes on sparse grids); L(I) rows are sorted by current; a warning flags increments <= 0 or
  > 1.5 x L_secant.
- A failed experiment leaves the session unsolved and unchecked; one refused by pre-flight keeps
  its state.
- `experiments_core.py` holds Ops / Run / helpers, so `experiments_sweeps` imports on its own.
- `poles` / `pole_pairs` both accepted by `build_spm` (default 4 poles), `cogging` /
  `femm_experiment_cogging` and `femm_estimate("cogging_period_deg")`.
- `femm_estimate(..., session=)` records the comparison; `femm_report` counts it as the analytic
  reference and lists CHECK / FAIL estimates and a FAIL health verdict among its doubts.
- Verdict bands get a 1e-9 relative slack (a difference of exactly the tolerance is PASS).
- WST force / torque groups must hold a block label; rotate / move groups may be geometry only.
- Sector detection requires radial periodic segments (a linear periodic model is not a sector).
- `force_vs_position` restores exactly the steps taken (and the offset) after a failure; steps < 1
  is refused.
- examples/README.md and run_spm.py use the new names; test_tool_names also scans CLAUDE.md and
  examples/*.md.

Plumbing:
- Version 0.2.0 in pyproject, `__init__` and the plugin manifest (`tests/test_versions.py`); README
  tool counts are checked against the registry.

## 0.1.0 (2026-10-17)

First release, built against FEMM 5.0 build 06Oct2026.

- TCP link to `femm_headless` / `femm_gui` speaking FEMM 5's newline protocol directly
  (no pyFEMM import needed), multi-instance sessions on separate ports.
- MCP server `femm` with tool groups: session, document, geometry, properties, materials,
  mesh/solve, post-processing, scripting, docs, experiments, health, report.
- Catalog of every FEMM 5 scripting command and all four material libraries as JSON.
- Physics health checks, analytic estimates, standard experiments (force vs position,
  torque vs angle, cogging, back-EMF, inductance, AC sweep, parametric).
- Claude skills, Claude Code plugin manifests, installer scripts for Windows and Unix.
