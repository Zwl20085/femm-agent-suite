# Every error hint the server gives

## FEMM errors translated by the server (`hint_for` in `tools/_common.py`)

When FEMM answers `error:<message>`, the tool returns `ok: false` with the message, the command that
failed, and one of these hints (first match wins):

| FEMM / link message contains | Hint (next action) |
|---|---|
| link error, "not found" | Install FEMM 5 from https://www.femm.info or set FEMM_DIR to its bin folder, then call femm_status. |
| any other link error | The engine is gone. Call femm_session_open to start a new one (unsaved work is lost). |
| `materials library` | Material name not in the FEMM 5 library (names changed since 4.2). Call femm_material_search with a partial name. |
| `name '...' isn't defined` / `not defined`, no document | No document is open. Call femm_new_document or femm_open first. |
| same, command of another physics (`ei_*` in a magnetics session): the hint names this session's prefixes, then | (femm_api_search finds them), or open a document of the other physics. |
| same, unknown `mi_*` / `mo_*` name of this physics: `femm_api_search(<name>)` | lists the closest ones. |
| same, a name that is no command | That name is defined neither by FEMM nor by this session. Check the spelling (femm_api_search for commands); script variables exist only after the line that sets them ran. |
| same, post-processor name and not solved | Postprocessor commands exist only after a solution is loaded. Call femm_solve (or femm_load_solution) first. |
| same, otherwise | Check the command name with femm_api_search. |
| `input in focus` / `output in focus` | That document was closed. Call femm_new_document or femm_open (pre-processor) or femm_solve/femm_load_solution (post-processor). |
| `no results file` | This model has no solution file yet. Call femm_solve. |
| `must be saved` | Save first with femm_save(path) (femm_solve and femm_create_mesh save automatically). |
| `no contour` | Pass contour points to femm_line_integral / femm_make_plot (at least two [x, y] points). |
| `no document` | Call femm_new_document(physics=...) or femm_open(path) first. |
| `could not open` / `no such file` / `cannot open` | Check the path (use forward slashes, absolute paths) and that the file was saved with femm_save. |
| `no material assigned` | A closed region has no block label. Add one with femm_add_block_label (use material '<No Mesh>' for holes and for the annulus of an air-gap element); femm_geometry_summary lists label counts. |
| `mesh` / `triang` / `tangle` | Meshing failed: look for overlapping segments, unclosed regions or labels outside regions (femm_geometry_summary helps). |
| `did not answer` / `timeout` | The call timed out: retry femm_solve(timeout=<2x the current value> s); if it times out again check femm_session_list for a stuck engine and femm_session_close it. |
| file error (folder missing, file open elsewhere) | File access failed: check that the folder exists and is writable and that no other program has the file open, or pass another path. |
| anything else | the first matching fragment of the message-hint table below, else: Look the command up with femm_api_get(name) to check its arguments, then retry with corrected values. |

An unexpected Python exception inside a tool still comes back as `ok: false` with
`TypeName: message`, a short `trace`, and "Check the argument types and units in the tool
description." The server never crashes on a bad call.

## Refused before anything runs, and fields that say something was changed

| Reply | Meaning | Do |
|---|---|---|
| `<tool> has no argument 'x' (did you mean 'y'?); nothing was run` | a misspelt argument name; it is never ignored | use the name in the hint |
| `invalid arguments for <tool>: ...` | an argument misses or has the wrong type (one entry per problem) | correct those and call again |
| `unknown tool '...'` | not a tool of this server, or not in the compact profile | the closest names are in the hint |
| `non_finite: [...]` in a reply | FEMM returned NaN or infinity at these places; they are `null` in the result | do not report them; check the solve and the point / region |
| `value_truncated: {file, total_length}` | the value was too large for a reply | read the JSON file |
| `overwrote_existing: "..."` | a save, solve or model builder replaced another existing file; an unnamed model is always `<work_dir>/model.<ext>`, so a second one replaces the first | tell the user; pass `path=` to keep both |
| `reused: true` + `warning` from `femm_session_open` | the session was already open with other options, which were not applied | another session name, or close it first |

## FEMM messages observed live (build 06Oct2026)

| Message | Where it comes from |
|---|---|
| `name 'mi_addnode' isn't defined` | no document yet, or a typo |
| `name 'mo_getb' isn't defined` | pyFEMM-only helper |
| `Couldn't load "NoSuchMat" from the materials library` | `mi_getmaterial` with an unknown name |
| `File must be saved before analysis` | `mi_analyze` on an unsaved model |
| `File must be saved before creating mesh` | `mi_createmesh` on an unsaved model |
| `Solver failed: a region has no material assigned ... (exit code 10)` | a region without a block label |
| `No results file: <path>.ans` | `mi_loadsolution` without a solution |
| `No current magnetics input in focus` | any `mi_*` after `mi_close()` |
| `No area selected for integration` | `mo_blockintegral` with nothing selected (block selection toggles) |
| `No contour defined for makeplot` | `mo_makeplot` without contour points |
| `femm-qt is already connected to another client` | a second TCP client on the same engine |
| `Script error: <message>` (stderr, exit code 1) | `femm_headless -run` script failure (batch mode) |

Not errors although they look like failures: `xo_savebitmap` in a headless engine (success, no
file), any air-gap command with an unknown boundary name (zeros), `mo_getpointvalues` outside the
mesh (empty reply -> `outside: true`).

## Message-fragment hints (`tools/_common.MESSAGE_HINTS`)

Used for a `ToolInputError` without its own hint, for FEMM errors no rule above matches, and for
value errors from the engineering modules; the first fragment found in the message wins.

<!-- BEGIN GENERATED: message-hints (scripts/sync_agent_docs.py; edit the source, not this table) -->
| Message contains (lower case) | Hint (next action) |
|---|---|
| `is busy with` | Another tool call is still running on this session (a solve or a sweep can take minutes). Retry when it has finished (femm_session_list shows the sessions), use another session name for independent work, or call femm_session_close to stop it (unsaved work is lost). |
| `still busy with an earlier call that timed out` | The engine is still finishing a call that timed out (a solve keeps running inside FEMM). Wait and retry the same tool (it answers once that call ends), or call femm_session_close to stop the engine (unsaved work is lost) and start again. |
| `no circuits` | Add one with femm_add_circuit(name=...), then put coil labels in it with femm_set_block_prop(x=, y=, material=, circuit=<name>, turns=<N>). |
| `needs gap_boundary` | Pass gap_boundary=<name of the periodic air-gap boundary from femm_geometry_summary().boundaries>, or use method='rotate'. |
| `no boundary named` | List them: femm_geometry_summary() and read result.boundaries; pass one of those names exactly. |
| `not a (anti)periodic air gap` | Pick the boundary of type 'periodic air gap' / 'antiperiodic air gap' in femm_geometry_summary().boundaries, or use method='rotate'. |
| `method must be` | Use method='rotate' (rotate the rotor groups and re-mesh) or method='age' (with gap_boundary=<air-gap boundary name>). |
| `no objects in group` | Use a group listed in the message (femm_geometry_summary().groups), or tag the moving parts first with femm_set_group. |
| `circuit not in the model` | Use a circuit listed in the message, or create it with femm_add_circuit. |
| `steps must be` | Pass steps >= 1 (>= 3 for the virtual-work check). |
| `dx and dy cannot both be zero` | Pass a non-zero step, e.g. dy=0.25 (problem units per step). |
| `setup command` | Only preprocessor commands (mi_*, ei_*, hi_*, ci_*) are allowed in case.commands; use outputs=[...] for post-processing. |
| `unknown point quantity` | Use quantity B, Bx, By, H, Hx, Hy, A, mu or J (or a raw field name such as Js). |
| `unknown output kind` | Use kind point, block, circuit, gap, line or expr. |
| `element count mismatch` | Re-solve with femm_solve, then repeat the call. |
| `magnetics (.fem) document` | Open or create a magnetics model: femm_new_document(physics='magnetics') or femm_open(path), or build one with femm_template_build(name) / femm_build_benchmark(kind). |
| `exactly one of poles` | Give exactly one of poles (number of poles, 2p, preferred) or pole_pairs (p). |
| `currents must` | Pass currents as a list of non-zero amps, e.g. currents=[1, 2, 5, 10]. |

No match: "Check the arguments against the tool description (units, list shapes, names)." (input errors) or the FEMM fallback in the table above.
<!-- END GENERATED: message-hints -->

## Input-error classes

The pure modules raise `ValueError` subclasses marked `tool_input = True` with a `hint`; the tools
raise `ToolInputError`. The envelope reports all of them as input errors:

<!-- BEGIN GENERATED: input-error-classes (scripts/sync_agent_docs.py; edit the source, not this table) -->
| Exception | Module | Raised for |
|---|---|---|
| `SectorError` | `femm_agent.benchmarks_sector` | The requested sector does not divide the machine; |
| `HealthInputError` | `femm_agent.diagnostics` | Bad health-check argument (reported as an input error with `hint`). |
| `EstimateInputError` | `femm_agent.estimate` | Bad analytic-layer input; |
| `ExperimentInputError` | `femm_agent.experiments_core` | Bad experiment input detected before (or instead of) solving. |
| `ArgumentError` | `femm_agent.ipc` | A value that cannot be sent to FEMM as inert data (the tool envelope reports an input error). |
| `PerformanceInputError` | `femm_agent.performance` | Bad input to the performance calculation; |
| `PreflightError` | `femm_agent.preflight` | Requested group/circuit absent; |
| `BackendInputError` | `femm_agent.studio.backends.base` | Bad input from the page (a parameter, an option, an unknown template): shown with its hint. |
| `MachineError` | `femm_agent.studio.backends.mock_model` | Mock backend parameters that cannot make a machine (the synthetic model of `--backend mock`). |
| `OptionError` | `femm_agent.studio.offers` | Bad experiment option from the page (shown next to the option). |
| `SchemaError` | `femm_agent.studio.protocol.schema` | A protocol object that breaks the schema. |
| `TemplateInputError` | `femm_agent.templates` | Bad template name or parameters; |
| `GeometryError` | `femm_agent.templates_pm` | Parameters that cannot be drawn (overlaps, negative widths); |
| `ToolInputError` | `femm_agent.tools._common` | Bad input or wrong state detected by a tool before FEMM is called; |
| `WindingInputError` | `femm_agent.winding` | Bad winding input (wrong type or value); |

All of them come back as `ok: false` with `error.message` and `error.hint` and no traceback; only an unexpected exception adds `TypeName: message` and a short `trace`.
<!-- END GENERATED: input-error-classes -->

## Input errors raised by the tools before FEMM is called

| Tool(s) | Message | Fix |
|---|---|---|
| any tool needing a model | no document is open in this session | `femm_new_document(physics=...)` or `femm_open(path)` |
| post-processing tools | no solution is loaded in the post-processor | `femm_solve` (or `femm_load_solution`) |
| complex inputs | cannot read ... as a number or complex | a number, `[re, im]` or `"1+2j"` |
| `femm_new_document`, `femm_material_search` | unknown physics | magnetics, electrostatics, heatflow, currentflow |
| `femm_problem_define` | unknown length unit / problem_type must be planar or axi | inches, millimeters, centimeters, mils, meters, micrometers (aliases mm, cm, m, in, um) |
| `femm_open` | file not found / unknown FEMM file type | relative paths resolve in the session work_dir; .fem .fee .feh .fec .ans .res .anh .anc |
| geometry tools | point must be [x, y]; segment must be ...; arc must be [x1,y1,x2,y2,angle,maxseg]; need at least 2 points; radius must be > 0 | pass the shape documented in the tool |
| `femm_select` | unknown selection kind; kind=group needs group; rectangle must be [x1, y1, x2, y2]; circle must be [cx, cy, R] | |
| move/copy/mirror/scale | unknown entity kind | nodes, segments, labels, arcs, group or all |
| `femm_delete_selected` | unknown kind | all, nodes, segments, arcs, labels |
| `femm_import_dxf` | DXF not found | an existing .dxf |
| `femm_add_boundary` | unknown boundary type / BdryFormat invalid for this physics | the per-physics list in the hint |
| electrostatics/heat values | must be real for this physics | a plain number |
| `femm_add_circuit` / `femm_add_conductor` | circuits are magnetics-only / magnetics uses circuits / unknown fixed | conductors for ES/heat/current; circuits for magnetics |
| `femm_modify_circuit` | nothing to change | pass current, series or new_name |
| `femm_material_get` | not in the library | "Did you mean ..." with the nearest names |
| `femm_material_add` / `femm_material_add_bh` | bh_points is magnetics-only / no nonlinear material curves | B-H for magnetics, T-k for heat flow only |
| `femm_material_modify` | unknown property | the key list for the physics |
| `femm_smartmesh` | state must be on/off/default; 'default' only applies to scope='global'; no document open | |
| `femm_block_integral` | nothing selected | points inside the blocks or `group=[n]` |
| `femm_line_integral`, `femm_make_plot` | a contour needs at least 2 points | |
| `femm_mesh_arrays` | not available for this physics | nodes, elements, plus b/a, v/d, t/f, v/j |
| `femm_mesh_arrays`, `femm_field_stats` | returned N values, not a multiple of ...; field values for ... elements | unexpected bulk layout: report it |
| `femm_field_stats` | bad region / unknown region / no elements in region | `'all'`, `'group:3'`, `'group:1,2'`; check the label group numbers |
| `femm_gap_results` | air-gap elements are magnetics-only | `femm_line_integral` for other physics |
| `femm_save_bitmap` | no solution loaded; give lower and upper with an explicit plot_type; FEMM wrote no image | solve; pass bounds or leave `plot_type` unset; open a GUI session (`headless=False`), re-open and solve there |
| `femm_call` | FEMM error + "Catalog warnings: ..." | the warnings usually name the wrong argument |
| `femm_eval` | expression must be a single line | `femm_run_script(code=...)` |
| `femm_run_script` | script not found; give code or path; result_var must be an identifier; batch script exceeded N s; unknown mode | |
| `femm_run_lua` | script not found; femm-lua launcher not found in the FEMM bin folder; femm-lua.bat goes through cmd.exe, which would interpret ... (unrecognised .bat only) | port the script to MicroPython; rename the script or pass the arguments in a file |
| experiment tools | experiments need a magnetics model / no document is open | open or create a magnetics model, or `femm_build_benchmark` |
| experiment tools (`ExperimentInputError` / `PreflightError`: plain message, no traceback) | method='age' needs gap_boundary; boundary ... is not a (anti)periodic air gap (BdryFormat 6/7); no boundary named ... in the model; method must be 'rotate' or 'age'; dx and dy cannot both be zero; no circuits in the model; setup command ... not allowed (pre-processor commands only); element count mismatch between the .ans file and the live mesh | pass the AGE name exactly as defined; use a BdryFormat 6/7 boundary; give a nonzero step; add circuits; use `mi_`/`ei_`/`hi_`/`ci_` setup commands; re-solve |
| `femm_build_benchmark` | unknown benchmark | ccore, coilgun, round_wire, spm |
| `femm_health_check` | covers magnetics models | other physics: `femm_check_rule` |
| `femm_file_summary` | no such file | an absolute path |
| `femm_estimate`, `femm_units_convert`, `femm_check_rule` | unknown estimate / conversion / rule; argument errors | call with no name, or `"list"`, to see names and arguments |
| `femm_manual_section` | manual not found; cannot extract (no pdftotext or pypdf); not found in the manual | `femm_api_search`; `pip install pypdf`; a shorter keyword or a section number |
| `femm_api_get` | not in the catalog | the closest names are in the hint |
| `femm_facts` | docs/femm5-facts.md not found | `femm_manual_section` / `femm_api_get` |
