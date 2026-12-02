# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

FEMM Agent Suite (repo `femm-agent-suite`, PyPI distribution `femm-studio`, Python package
`femm_agent`, MCP server name `femm`, console scripts `femm-mcp` and `femm-studio`): an MCP server
plus a family of Claude skills (`.claude/skills/`) that let an agent drive **FEMM 5** (Finite Element Method Magnetics, femm-qt, by David Meeker; MIT app +
GPL solvers; Windows / macOS / Linux) across all four physics (magnetics, electrostatics, heat
flow, current flow), and judge whether a result is physically sane. Target: FEMM 5.0 build
06Oct2026 or newer. The skills are the operating manual for *using* the tools; this file is for
*changing* the code. Verified FEMM 5 behaviour lives in `docs/femm5-facts.md`.

## Commands

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev]"   # dev install (Python >= 3.10)
.venv\Scripts\python -m pytest                                 # offline tests (no FEMM needed)
.venv\Scripts\python -m pytest -m live                         # live tests (need FEMM 5 installed)
.venv\Scripts\python -m femm_agent                             # run the MCP server (stdio)
.venv\Scripts\python -m femm_agent --doctor [--json]           # environment diagnosis (also --version)
.venv\Scripts\python -m femm_agent --studio [--port N] [--no-browser]   # FEMM Studio web GUI (also femm-studio)
python -m build; python -m twine check --strict dist/*         # sdist + wheel (in a throwaway venv)
```

Releases go to PyPI as `femm-studio` from `.github/workflows/release.yml` (Trusted Publishing on a
GitHub release); the steps are in `docs/releasing.md`. The PyPI page is README.md with its relative
links made absolute at build time (hatch-fancy-pypi-readme substitutions in pyproject.toml).

Live tests need `FEMM_DIR` (or a default install) and stay marked `@pytest.mark.live` so CI is
FEMM-free; `tests/live/test_live_v020.py` re-measures the facts settled in 0.2.0.

FEMM 5 is found via `FEMM_DIR` (bin folder) or the default install locations
(`C:\femm-qt\bin`, `/Applications/femm_gui.app/Contents/MacOS`, `~/.local/opt/femm-qt/bin`).

## Architecture

```
MCP client --stdio--> server.py (mcp>=2 MCPServer, falls back to mcp 1.x FastMCP; Python >= 3.10)
                        |-- sessions.py   named FEMM instances (port, pid, physics, open doc, cwd)
                        |     `-- ipc.py  FemmLink: TCP newline protocol, launch/connect, timeouts, journal
                        |-- catalog.py    loads data/commands.json (every FEMM command, args, docs)
                        |-- materials.py  loads data/materials/*.json + the installed .dat libraries
                        |-- tools/*.py    tool groups, each `register(mcp, ctx)`:
                        |      session, document, geometry, properties, materials, mesh_solve,
                        |      postproc, scripting, docs, experiments, health, report
                        |-- experiments.py  standard tests (cogging, torque-angle, back-EMF, force-vs-position)
                        |     |-- experiments_sweeps.py  inductance / L(I), AC sweep, parametric
                        |     |-- experiments_induction.py  torque vs slip (rotor-frame cage model; imports
                        |     |                          experiments_core and templates_induction only)
                        |     |-- experiments_dqmap.py   dq_map, efficiency_map (PM machines); uses dqmap.py
                        |     |                          (FEMM-driving flux map, iron-loss waveforms, map file +
                        |     |                          identity) and performance.py (pure: spline, MTPA / FW /
                        |     |                          MTPV, envelope, losses). Efficiency is always an estimate
                        |     |-- experiments_core.py    Ops, Run, ExperimentInputError, value/current helpers,
                        |     |                          progress(callback): contextvar hook, one event per step;
                        |     |                          imported by both modules above, imports neither
                        |     `-- preflight.py   groups (labels for WST groups) / circuits with coil labels exist,
                        |                        rotational-sector detection (before any solve)
                        |-- benchmarks.py / benchmarks_sector.py  validated models (ccore, coilgun, spm, round_wire;
                        |                   spm sector=N: 1/N with (anti)periodic cut lines + air-gap element)
                        |-- templates.py   registry: parameter schema (type, unit, default, bounds, group) +
                        |                   validate/build for every model; templates_pm.py: ipm (flat/V,
                        |                   AGE rotor), spm_outer (AGE with the rotor OUTSIDE: gap_side='outer',
                        |                   or rotate); winding.py: star of slots;
                        |                   templates_induction.py: cage induction motor (slip frequency,
                        |                   bars in no circuit); templates_devices.py: inductor_ei,
                        |                   transformer (shell/core), axisymmetric plunger solenoid
                        |-- health.py      pure physics invariants / sanity rules (unit tested)
                        |-- femfile.py     parse .fem/.fee/.feh/.fec text files to JSON summaries
                        |-- plotting.py / reporting.py  post-processing (pure, optional matplotlib)
                        |-- animation.py   rotor-rotation frames (one static solve per angle, model restored) +
                        |                   GIF render with fixed |B| scale and flux-line levels
                        |-- units.py / estimate.py / estimate_meta.py  analytic layer (pure; meta = unit,
                        |                   assumptions, expected FEM tolerance, PASS/CHECK/FAIL verdict)
                        |-- config.py      FEMM install detection (FEMM_DIR, default locations), PHYSICS
                        |-- diagnostics.py live health check on the loaded solution (RULE_NAMES, not_applicable)
                        |-- star.py        one-time GitHub star offer state (first_run_note)
                        |-- __main__.py    python -m femm_agent: MCP server, --doctor, --version, --studio
                        `-- guide.py / doctor.py  skills for skill-less clients (femm_guide), environment
                                            diagnosis (femm_doctor, --doctor); both import no mcp

browser --http 127.0.0.1--> studio/ (FEMM Studio, stdlib only, imports no mcp; docs/studio.md)
                        |-- server.py    ThreadingHTTPServer: Host / Origin / token checks, JSON API, SSE,
                        |                 files confined to the job folder, static/ (vanilla HTML/CSS/JS)
                        |-- app.py       Studio: validate, cached preview (one preview engine), job queue
                        |                 (one engine per job, one job at a time, cancel kills the engine)
                        |-- offers.py    experiments offered from builder metadata keys (rotate_groups, slip_test,
                        |                 motion, inductance_test, air_gap_rotor_side; never template names),
                        |                 option checks, call spec shared by the run and the snippet, headlines
                        `-- geometry.py  .fem -> planar faces filled by material class, labels, boundaries
```

`server.build_server()` creates the server and a `ToolContext` (`tools/_common.py`), then imports
each group in `CORE_GROUPS` (failure is fatal) and `ENGINEERING_GROUPS` (missing or broken modules
are skipped and listed in `ctx.extras["skipped_groups"]`, shown by `femm_status`). Groups receive a
thin wrapper of the server whose `@mcp.tool()` also records the plain function in
`ctx.extras["tools"]` (name -> callable) and `ctx.extras["groups"]`; tests call tools through that
registry. Tool bodies use `run_tool(ctx, session, fn, need=None|"document"|"solution")`, which opens
the session lazily *inside* the envelope (so "FEMM not installed" is an `ok: false` reply), checks
document/solution state, and raises `ToolInputError(message, hint)` for bad input. Every FEMM line a
session sends is in `FemmLink.journal` (refused ones prefixed `#! `); `femm_journal` and
`femm_export_pyfemm_script` turn it into replayable scripts.

### Hard facts behind this design (verified live on build 06Oct2026)

- **Transport.** FEMM 5's bindings all speak one protocol: TCP to `127.0.0.1:48015` (default),
  one request line = one MicroPython expression evaluated inside FEMM, one reply line =
  `error:<msg>` or tab-separated values. The engine evaluates the line as MicroPython source and
  does no unescaping of its own; `FemmLink.raw` (like pyFEMM) doubles every backslash, so a typed
  backslash arrives literally and no escape sequence can be expressed. `ipc.encode_str` therefore
  turns `\` into `/` and refuses strings containing `"` or control characters (docs/femm5-facts.md,
  "Request line escaping"). `femm_agent.ipc.FemmLink`
  implements it directly (no pyFEMM import needed). `femm_headlessw.exe --port N` (Windows,
  no console) / `femm_headless --port N` is spawned per session; several instances run on
  different ports. The engine exits when it receives `quit()`.
- **Errors are explicit.** Unlike most commercial FEA APIs, FEMM raises: a bad material name answers
  `error:Couldn't load "X" from the materials library`. `FemmError` carries the message and the
  command. Tools must convert it to `{"ok": false, "error": {"message", "hint"}}`.
- **Commands only exist once a document exists.** `newdocument`/`opendocument` are always
  defined; `mi_*` appears after a magnetics document is created, `mo_*` after `mi_loadsolution`.
  Calling `mo_getb` without a solution gives a NameError-style error. Tools should set the hint
  accordingly ("call femm_solve / femm_load_solution first").
- **Materials were renamed in FEMM 5** (282 magnetic entries). `M-19 Steel` -> `M-19 14 mil`
  (or `M-19`), `Pure Iron` -> `ARMCO Pure Iron`, `1010 Steel` -> `1010 Steel (hot rolled)`,
  `NdFeB 32 MGOe` has no library entry (nearest `N33`). `data/materials/name_index.json` holds
  the index; the materials tool must do fuzzy lookup and propose the nearest names.
- **Single line per call.** Multi-line MicroPython scripts cannot be sent as one request; write
  them to a temp file and send `exec(open(path).read())`, or use `femm_headless -run script.py`.
  Statements return `None`; expressions return their value.
- **Bulk getters** (`mo_getallnodes`, `mo_getallelements`, `mo_getallb`, `mo_getalla`, gap
  variants, and the eo/ho/co equivalents) return flat tab-separated arrays (nodes 2/row,
  elements 7/row, B 2/row). 10k elements come back in ~0.1 s. Tools must never dump these into
  the MCP reply: write `.npz`/`.csv` to the work dir and return path + shape + summary stats.
- **Speed.** A 10k-element magnetostatic solve takes ~0.25 s, launch ~0.5 s. Timeouts: default
  600 s per call, solve calls take an explicit `timeout`.
- **Lengths** are in problem units (`mi_probdef` units argument), angles in degrees,
  frequency in Hz; `mi_probdef(freq, units, type, precision, depth, minangle, acsolver)`;
  `ci_probdef` puts frequency third, `ei_/hi_probdef` have none. `mi_addboundprop` takes 12
  positional args (name + 11; `ia`, `oa` optional), `mi_addmaterial` 14 (name + 13),
  `mi_setblockprop` 7 but the ei/hi/ci versions 4. `mi_analyze` needs the model saved first.
  Complex replies look like `1+I*2`; a second TCP client is rejected; the engine exits when
  its client disconnects. All of this is in `data/commands.json` / `data/commands_summary.md`.
- **`mo_getpointvalues(x,y)`** returns 14 values: A, B1, B2, Sig, E, H1, H2, Je, Js, Mu1, Mu2,
  Pe, Ph, ff (see manual 3.7). `mo_blockintegral(k)` integer codes are in `data/commands.json`.

### Tool envelope (every tool, no exceptions)

```json
{"ok": true, "result": ..., "session": "main", "seconds": 0.01}
{"ok": false, "error": {"message": "...", "hint": "next action for the agent"}, "session": "main"}
```

Hints are part of the UX: write them as the next action the agent should take. Docstrings are
written for an LLM caller: units, examples, pitfalls, which tool to call before/after.
`ToolInputError(message)` without a hint, unrecognised FEMM errors and plain `ValueError`s are
looked up in `tools/_common.MESSAGE_HINTS`; pure modules raise `ValueError` subclasses with
`tool_input = True` and a `hint` (`ExperimentInputError`, `PreflightError`, `EstimateInputError`),
which the envelope reports as input errors without a traceback.

Unchecked numbers must stay visible: `Session.checked` is reset whenever `solved` is assigned and
set only by `femm_health_check`; solves return `checked: false` + `next`; `femm_report` /
`femm_compare_results` return `doubts`. Keep that when adding a tool that loads a solution.
Pole counts are `poles` (= 2p, preferred) with `pole_pairs` as alias, exactly one
(`estimate.resolve_pole_pairs`).
On a 1/N sector, rows and summary stay as drawn and `Run.finish` adds `full_machine`
(`preflight.full_machine`, measured rule: flux-type quantities x N, air-gap element torque x 1).

### Adding a tool

1. If it is a thin FEMM command, prefer exposing it through `femm_call` (generic, validated
   against the catalog) and documenting it in the skill, rather than a new tool.
2. A curated tool goes in the right `tools/*.py` group with `@mcp.tool()` and runs its body through
   `run_tool(ctx, session, fn, need=None|"document"|"solution")` (offline tools that need no
   session: `envelope(fn)`); never call `ctx.session(name)` outside the envelope.
3. Pure logic (metrics, invariants, estimates) goes in its own module with tests in `tests/`.
4. Document verified behaviour in `docs/femm5-facts.md` (with the build number) and mention the
   tool in `.claude/skills/femm/references/tool-map.md`. Only write down behaviour observed on a real
   FEMM 5; mark anything else unverified.
5. `tests/test_tool_names.py` fails if README or any skill names a tool that is not registered;
   `tests/test_versions.py` fails if the README tool counts, the CHANGELOG head or the three
   version strings (pyproject, `__init__`, plugin.json) disagree, and `tests/test_packaging.py` if the
   two `version` fields of `server.json` do (five version strings in all, `docs/releasing.md`). The wheel ships `.claude/skills`
   and `docs/femm5-facts.md` (pyproject force-include) for `femm_guide` / `femm_facts`.

## Repo hygiene

This repo is public: never commit personal paths (take paths as arguments; use `C:\femm-qt`
only as the documented default), never commit anything copied from the FEMM installation
except small example `.fem` files we authored ourselves, keep `.ans` solutions out of git.
Data files under `data/` were produced from the installed FEMM 5 and are MIT like the libraries
they summarise: the material JSON by the parser in `materials.parse_dat` (rules in
`data/materials/README.md`), the command catalog as described in `data/commands_summary.md` ("How
this was verified"). The generating scripts are not in this repo: edit these files by hand and keep
the tests green. The FEMM 4.2 -> 5 rename map is `name_index.json` `fem42_legacy_map`.
