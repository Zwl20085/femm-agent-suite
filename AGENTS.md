# AGENTS.md

Instructions for any coding agent (Claude Code, Codex, Cursor, Copilot, ...) that changes this
repository. `CLAUDE.md` imports this file. The skills in `.claude/skills/` are the operating manual
for *using* the tools; this file is for *changing* the code. Verified FEMM 5 behaviour lives in
`docs/femm5-facts.md`.

## What this is

FEMM Agent Suite: an MCP server plus a family of Claude skills that let an agent drive **FEMM 5**
(Finite Element Method Magnetics, femm-qt, by David Meeker; MIT app + GPL solvers; Windows / macOS /
Linux) across all four physics (magnetics, electrostatics, heat flow, current flow), and judge
whether a result is physically sane; plus FEMM Studio, a local web GUI. Target: FEMM 5.0 build
06Oct2026 or newer.

| Thing | Name |
|---|---|
| GitHub repository | `femm-agent-suite` |
| PyPI distribution | `femm-studio` |
| Python import package | `femm_agent` (`src/femm_agent/`) |
| MCP server name | `femm` |
| Console scripts | `femm-mcp` (MCP stdio server), `femm-studio` (web GUI; `femm-studio --mcp` = `femm-mcp`) |

## Commands

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev]"   # dev install (Python >= 3.10)
.venv\Scripts\python -m pytest                                 # offline tests (no FEMM needed)
.venv\Scripts\python -m pytest -m live                         # live tests (need FEMM 5 installed)
.venv\Scripts\python -m femm_agent                             # run the MCP server (stdio)
.venv\Scripts\python -m femm_agent --profile compact           # MCP server with the core tool subset (also femm-mcp --profile compact)
.venv\Scripts\python -m femm_agent --doctor [--json]           # environment diagnosis (also --version)
.venv\Scripts\python -m femm_agent --studio [--port N] [--no-browser]   # FEMM Studio web GUI (also femm-studio)
.venv\Scripts\femm-studio --backend mock --no-browser          # FEMM Studio on the synthetic backend (no FEMM)
node --test tests/js/*.test.js                                 # the page's JS tests (also run by pytest). Node >= 21, or a shell that expands *; Node 18 / 20 on Windows: node --test tests/js
.venv\Scripts\python -m pytest -m timing -s                    # Studio transport benchmarks (excluded by default)
.venv\Scripts\python tests\tools\regenerate_goldens.py [--check]   # rewrite / check the Studio's golden bundles
.venv\Scripts\python scripts\sync_agent_docs.py [--check]      # regenerate / check the generated skill tables
.venv\Scripts\python scripts\gen_template_docs.py              # regenerate docs/templates/*.md
python -m build; python -m twine check --strict dist/*         # sdist + wheel (in a throwaway venv)
```

On macOS / Linux use `.venv/bin/python`. On Windows call the venv's python explicitly: a bare
`python` may be the Microsoft Store alias.

Releases go to PyPI as `femm-studio` from `.github/workflows/release.yml` (Trusted Publishing on a
GitHub release); the steps are in `docs/releasing.md`. The PyPI page is README.md with its relative
links made absolute at build time (hatch-fancy-pypi-readme substitutions in pyproject.toml).

Live tests need `FEMM_DIR` (or a default install) and stay marked `@pytest.mark.live` so CI is
FEMM-free; `tests/live/test_live_v020.py` re-measures the facts settled in 0.2.0. CI also runs the
offline tests from an unpacked sdist. The default run excludes the markers `live` and `timing`; `unit` and
`integration` only label tests. `tests/js/*.test.js` run under `node --test` (Node >= 18, no npm packages; the root
`package.json` only marks the `.js` files as ES modules), and `tests/test_studio_js.py` runs them from pytest
(skipped without node). The Studio's golden bundles in `tests/goldens/` are written only by
`tests/tools/regenerate_goldens.py` (`docs/dev/studio-architecture.md`, Rules).

FEMM 5 is found via `FEMM_DIR` (bin folder) or the default install locations
(`C:\femm-qt\bin`, `/Applications/femm_gui.app/Contents/MacOS`, `~/.local/opt/femm-qt/bin`).

## Module map

```
MCP client --stdio--> server.py (mcp>=2 MCPServer, falls back to mcp 1.x FastMCP; Python >= 3.10)
                        |-- sessions.py   named FEMM instances (port, pid, physics, open doc, cwd);
                        |     |           call_lock(name): per-session RLock run_tool holds for a whole call
                        |     |           (waits busy_wait s, FEMM_AGENT_SESSION_WAIT, then answers "busy")
                        |     `-- ipc.py  FemmLink: TCP newline protocol, launch/connect, timeouts, journal
                        |                 (journal_dropped); FemmLink.lock serialises each exchange; raw_text /
                        |                 call_text (unparsed reply), parse_real_array (bulk fast path);
                        |                 launch(port=0|None): OS-picked port, serialised per process, 3 tries
                        |                 on a fresh port; engines in a Windows kill-on-close job object + atexit
                        |-- catalog.py    loads data/commands.json (every FEMM command, args, docs)
                        |-- materials.py  loads data/materials/*.json + the installed .dat libraries
                        |-- tools/*.py    tool groups, each `register(mcp, ctx)`:
                        |      session, document, geometry, properties, materials, mesh_solve,
                        |      postproc, scripting, docs, experiments, health, report;
                        |      tools/_common.py: ToolContext, envelope, run_tool (session call lock),
                        |      ToolInputError, MESSAGE_HINTS, hint_for
                        |-- experiments.py  standard tests (cogging, torque-angle, back-EMF, force-vs-position)
                        |     |-- experiments_sweeps.py  inductance / L(I), AC sweep, parametric
                        |     |-- experiments_induction.py  torque vs slip (rotor-frame cage model; imports
                        |     |                          experiments_core and templates_induction only)
                        |     |-- experiments_dqmap.py   dq_map, efficiency_map (PM machines); uses dqmap.py
                        |     |                          (FEMM-driving flux map, iron-loss waveforms, map file +
                        |     |                          identity) and performance.py (pure: spline, MTPA / FW /
                        |     |                          MTPV, envelope, losses). Efficiency is always an estimate
                        |     |-- experiments_core.py    Ops (solve without mo_close per step, real_array /
                        |     |                          complex_array / bulk fast path), Run, ExperimentInputError,
                        |     |                          value/current helpers, progress(callback): contextvar hook,
                        |     |                          one event per step; final_solve(False): skip the closing
                        |     |                          re-solve; imported by both modules above, imports neither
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
                        |-- mesh_estimate.py  pre-solve element-count estimate: replays a builder into a
                        |                   geometry recorder, faces via studio/geometry.py, area / perimeter /
                        |                   thin-gap terms fitted to FEMM counts; templates.mesh_check, and
                        |                   templates.build adds meta["mesh_estimate"] (warning above 200k)
                        |-- health.py      pure physics invariants / sanity rules (unit tested)
                        |-- diagnostics.py live health check on the loaded solution (RULE_NAMES, not_applicable)
                        |-- femfile.py     parse .fem/.fee/.feh/.fec text files to JSON summaries; cached
                        |                   read-only solution arrays, read_solution_nodes (node table only)
                        |-- plotting.py / reporting.py  post-processing (pure, optional matplotlib); plotting:
                        |                   theme="light"|"dark" (PALETTES), dark_companions() writes name.dark.png
                        |-- animation.py   rotor-rotation frames (one static solve per angle, model restored) +
                        |                   GIF render with fixed |B| scale and flux-line levels, theme= from
                        |                   plotting.PALETTES; animation.dark.gif inside dark_companions()
                        |-- compare.py     pure numeric core of an A/B comparison (rows matched on the input columns,
                        |                   phasors); used by reporting.py and studio/backends/base.py
                        |-- units.py / estimate.py / estimate_meta.py  analytic layer (pure; meta = unit,
                        |                   assumptions, expected FEM tolerance, PASS/CHECK/FAIL verdict)
                        |-- config.py      FEMM install detection (FEMM_DIR, default locations), PHYSICS
                        |-- star.py        one-time GitHub star offer state (first_run_note)
                        |-- __main__.py    python -m femm_agent: MCP server, --doctor, --version, --studio
                        `-- guide.py / doctor.py  skills for skill-less clients (femm_guide), environment
                                            diagnosis (femm_doctor, --doctor); both import no mcp

browser --http 127.0.0.1--> studio/ (FEMM Studio, stdlib + numpy, imports no mcp; docs/studio.md,
                        |                 docs/dev/studio-architecture.md, docs/dev/studio-protocol.md)
                        |-- __init__.py  CLI (femm-studio, --backend femm5|mock, --mcp), port selection, launcher
                        |-- server.py    ThreadingHTTPServer: Host / Origin / Sec-Fetch / token checks, JSON API,
                        |                 SSE, field / table bundles (.hpb) streamed with ETag, compare, files
                        |                 confined to the job folder, static/ + the fixed STATIC_SUBDIRS
                        |-- app.py       Studio: validate, cached preview, job queue (one job at a time, cancel
                        |                 kills the session), the job pipeline for any Backend, table bundles,
                        |                 Output Data file, dark image twins, compare_jobs (job vs job)
                        |-- protocol/    PURE (stdlib + numpy): schema.py (SCHEMA_VERSION, ModelView, OutputData,
                        |                 ProgressEvent, JobResult), bundle.py (.hpb codec), fields.py
                        |-- backends/    registry (femm5, mock), base.py (Backend, JobSession, errors),
                        |     |           output_rules.py, region_stats.py, air_gap.py, png.py; import no HTTP code
                        |     |-- femm5/ adapter over femm_agent (lazy imports): one preview engine, one engine
                        |     |           per job, final_solve(False); field.py (.ans -> field bundle), output.py +
                        |     |           calc_map.py (Output Data rules), solve_facts.py
                        |     `-- mock.py + mock_model.py + mock_output.py  synthetic backend (no solver, real
                        |                 mesh, analytic field, labelled SYNTHETIC; fail_at) for tests and demos
                        |-- offers.py    experiments offered from builder metadata keys (rotate_groups, slip_test,
                        |                 motion, inductance_test, air_gap_rotor_side; never template names),
                        |                 option checks, call spec shared by the run and the snippet, headlines
                        |-- geometry.py  .fem -> planar faces filled by material class, labels, boundaries
                        `-- static/      index.html, theme.js, one CSS per area, ES modules in js/ (store, shell/
                                          ribbon + dock + mascot, panels/, views/, viewport/ WebGL2 field + SVG,
                                          output/ Output Data + CSV, graphs/ charts); no build step
```

Data: `data/commands.json` (+ `commands_summary.md`), `data/materials/*.json` and `name_index.json`
(material names, families, the FEMM 4.2 rename map `fem42_legacy_map`). Docs: `.claude/skills/`
(11 skills), `docs/femm5-facts.md`, `docs/templates/` (generated), `docs/dev/` (playbooks below).

## How the server is assembled

`server.build_server()` creates the server and a `ToolContext` (`tools/_common.py`), then imports
each group in `CORE_GROUPS` (failure is fatal) and `ENGINEERING_GROUPS` (missing or broken modules
are skipped and listed in `ctx.extras["skipped_groups"]`, shown by `femm_status`). Groups receive a
thin wrapper of the server whose `@mcp.tool()` also records the plain function in
`ctx.extras["tools"]` (name -> callable) and `ctx.extras["groups"]`; tests call tools through that
registry. Every FEMM line a session sends is in `FemmLink.journal` (refused ones prefixed `#! `);
`femm_journal` and `femm_export_pyfemm_script` turn it into replayable scripts.

Besides the tools the `docs` group registers MCP resources (`femm://skills`, `femm://skills/{topic}`,
`femm://skills/{topic}/{reference}`, `femm://facts/index`, `femm://facts/{section}`, `femm://templates`,
`femm://templates/{name}`) and three prompts (`build_and_verify_device`, `audit_fem_model`,
`port_femm42_script`), using only decorator arguments that mcp 1.x FastMCP and 2.x MCPServer share.
`build_server(profile="compact")` (`femm-mcp --profile compact`) registers only
`server.COMPACT_TOOLS`; the default `full` profile has every tool, and README counts and tests refer to it.

## Invariants (do not break these)

1. **Envelope, every tool, no exceptions:**
   `{"ok": true, "result": ..., "session": "main", "seconds": 0.01}` or
   `{"ok": false, "error": {"message": "...", "hint": "next action for the agent"}, "session": "main"}`.
   Hints are part of the UX: write them as the next action the agent should take. Over MCP the same envelope answers
   unknown tools, misspelt argument names and schema errors (`server.py` `call_tool`; checked on mcp 1.10.0, 1.13.1, 1.14.0, 1.18.0, 1.30.0 and 2.3.0),
   and a reply is strict JSON (NaN / inf become null, listed in `non_finite`).
2. **Session access only inside the envelope:** tool bodies use
   `run_tool(ctx, session, fn, need=None|"document"|"solution")`, which opens the session lazily
   *inside* the envelope (so "FEMM not installed" is an `ok: false` reply), checks document /
   solution state and holds the session's call lock for the whole call (calls on one session run one
   after the other; lock order session -> link, never the reverse); offline tools use `envelope(fn)`.
   Bad input raises `ToolInputError(message, hint)`.
3. **Input errors from pure modules** are `ValueError` subclasses with `tool_input = True` and a
   `hint` (`ExperimentInputError`, `PreflightError`, `EstimateInputError`, `TemplateInputError`, ...);
   the envelope reports them without a traceback. A `ToolInputError` without a hint, unrecognised
   FEMM errors and plain `ValueError`s are looked up in `tools/_common.MESSAGE_HINTS`. Pure modules
   never import `mcp`.
4. **Unchecked numbers stay visible:** `Session.checked` is reset whenever `solved` is assigned and
   set only by `femm_health_check`; solves return `checked: false` + `next`; `femm_report` /
   `femm_compare_results` return `doubts`. Keep that when adding a tool that loads a solution.
5. **Pole counts** are `poles` (= 2p, preferred) with `pole_pairs` as alias, exactly one
   (`estimate.resolve_pole_pairs`).
6. **Sectors:** on a 1/N sector, rows and summary stay as drawn and `Run.finish` adds `full_machine`
   (`preflight.full_machine`, measured rule: flux-type quantities x N, air-gap element torque x 1).
7. **Bulk arrays never enter an MCP reply:** write `.npz` / `.csv` to the work dir and return path,
   shape and summary stats.
8. **Strings sent to FEMM go through `ipc.encode_str`**, which turns `\` into `/` and refuses `"` and
   control characters; never add escaping of your own (`docs/dev/adding-tools-and-checks.md`).
9. **Only behaviour observed on a real FEMM 5 goes into `docs/femm5-facts.md`**, with the build
   number; mark anything else unverified. Offline tests never launch FEMM; live ones are
   `@pytest.mark.live`.
10. **Generated docs are generated:** do not hand-edit between `<!-- BEGIN GENERATED -->` markers or
    in `docs/templates/`; change the source and run the generator. Hand-written physics judgement in
    the skills stays hand-written.

## Where to read before you change something

| If you are changing ... | Read first |
|---|---|
| a parametric template, a builder, its metadata, a winding | `docs/dev/adding-a-template.md` |
| an MCP tool, a hint, a health rule, an analytic estimate; FEMM protocol facts the code relies on | `docs/dev/adding-tools-and-checks.md` |
| FEMM Studio (HTTP server, security checks, job queue, offers, backends, static UI) | `docs/dev/studio-architecture.md`, `docs/studio.md` |
| the Studio's data protocol (bundles, schema, routes) or a solver backend | `docs/dev/studio-protocol.md`, `docs/dev/studio-adding-a-backend.md` |
| a skill, `docs/femm5-facts.md`, the generated tables, README counts | `docs/dev/docs-and-skills.md` |
| the version, the wheel / sdist, PyPI, the MCP registry | `docs/releasing.md` |
| FEMM 5 behaviour (units, argument orders, what works headless) | `docs/femm5-facts.md`, `data/commands_summary.md` |

## Repo hygiene

This repo is public: never commit personal paths (take paths as arguments; use `C:\femm-qt`
only as the documented default), never commit anything copied from the FEMM installation
except small example `.fem` files we authored ourselves, keep `.ans` solutions out of git.
Data files under `data/` were produced from the installed FEMM 5 and are MIT like the libraries
they summarise: the material JSON by the parser in `materials.parse_dat` (rules in
`data/materials/README.md`), the command catalog as described in `data/commands_summary.md` ("How
this was verified"). The generating scripts are not in this repo: edit these files by hand and keep
the tests green. The FEMM 4.2 -> 5 rename map is `name_index.json` `fem42_legacy_map`.
