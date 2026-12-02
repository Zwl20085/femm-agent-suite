# Adding tools, hints, health rules and estimates

Read `AGENTS.md` first (invariants). This playbook is the detail behind them.

## Adding a tool

1. If it is a thin FEMM command, prefer exposing it through `femm_call` (generic, validated
   against the catalog) and documenting it in the skill, rather than a new tool.
2. A curated tool goes in the right `tools/*.py` group with `@mcp.tool()` and runs its body through
   `run_tool(ctx, session, fn, need=None|"document"|"solution")` (offline tools that need no
   session: `envelope(fn)`); never call `ctx.session(name)` outside the envelope.
3. Pure logic (metrics, invariants, estimates) goes in its own module with tests in `tests/`.
4. Document verified behaviour in `docs/femm5-facts.md` (with the build number) and give the tool a
   row in `.claude/skills/femm/references/tool-map.md` in its group's section. Only write down
   behaviour observed on a real FEMM 5; mark anything else unverified.
5. Run `python scripts/sync_agent_docs.py` (the router skill's tool table and the tool-map counts are
   generated from the registry) and update the README counts.
6. Tests that guard the surface: `tests/test_tool_names.py` and `tests/test_agent_docs.py` fail if
   any Markdown names a tool that is not registered, or a registered tool has no tool-map row;
   `tests/test_versions.py` fails if the README tool counts, the CHANGELOG head or the three
   version strings (pyproject, `__init__`, plugin.json) disagree, and `tests/test_packaging.py` if
   the two `version` fields of `server.json` do (five version strings in all, `docs/releasing.md`).
   The wheel ships `.claude/skills` and `docs/femm5-facts.md` (pyproject force-include) for
   `femm_guide` / `femm_facts`.

### Docstrings and parameters

Docstrings are written for an LLM caller and are sent with every `tools/list`, so they cost tokens
on every turn of every client. Keep the docstring a short contract: what it does, units, the state
it needs (document / solution), what to call before and after, what it returns, and any
`checked` / `next` / `doubts` behaviour. Document each parameter with
`Annotated[T, Field(description="...")]` (pydantic ships with `mcp`); `tests/test_agent_docs.py`
fails if a parameter other than `session` is documented neither there nor by name in the docstring.
A parameter whose name, type and the docstring already make it clear may instead be named in a compact
`Args` sentence of the docstring. `server._LeanToolList.list_tools` dedents the descriptions, drops
pydantic's generated schema `title`s in the advertised list (the `anyOf` form of optional
parameters is kept for client compatibility) (validation keeps the full schema); `tests/test_agent_docs.py` caps the `tools/list`
size of both profiles, so lower the ceiling when you shrink it. Long physics explanations belong in the skills (`femm-experiments`, `femm-postprocess`, ...), which
the tool docstring may point to. Never rename a parameter, change its order or default, or change a
tool's behaviour as a side effect of a documentation change.

### Concurrency: the session lock and the link lock

MCP clients may issue tool calls in parallel, and the Studio runs its preview and job engines in
other threads. Two locks keep that safe; a new tool gets both for free if it goes through `run_tool`.

- **Session call lock** (`SessionManager.call_lock(name)`, a `threading.RLock` per session name):
  `run_tool` holds it for the whole tool call, so two tool calls on one session run one after the
  other (one cannot move geometry while another solves), and calls on different sessions run
  concurrently (a long solve on one session never blocks another). It is re-entrant, so a tool that
  calls another tool on the same session in the same thread does not deadlock. A call waits at most
  `SessionManager.busy_wait` seconds (`FEMM_AGENT_SESSION_WAIT`, default 5) and then answers
  `ok: false` "session 'x' is busy with <tool> for N s" with `SESSION_BUSY_HINT`, so queued calls never
  pin worker threads behind a long solve. `femm_status`, `femm_session_list`, `femm_session_close` and
  `femm_doctor` do not go through `run_tool` and never wait; closing interrupts a call in flight
  (`FemmLink.close` from another thread stops a blocked call within `wait_lock` seconds).
  `tests/test_session_call_lock.py`.
- **Link lock** (`FemmLink.lock`, re-entrant): every request/reply exchange (`raw_text` -> `raw` ->
  `call`, plus the journal update) holds it, so bytes of two exchanges never interleave on the
  socket and nobody reads another call's reply. The order is always session lock -> link lock, never
  the reverse; code that holds a link lock must not call `run_tool`. The Studio does not use
  sessions (one engine per job, one preview engine under `preview_lock`), so it only meets the link
  lock. `tests/test_ipc_concurrency.py`.
- Opening a session is serialised per name inside `SessionManager.open` (the table lock is held only
  for dict operations), so parallel first calls on a new session launch one engine.
- **Launch lock** (`ipc._LAUNCH_LOCK`): port choice, engine start and the first exchange run one at a
  time per process, on an OS-picked port, with up to 3 tries on a fresh port; a failed start kills
  only the process it started. `tests/test_ipc_launch.py`, live in `test_live_core_reliability.py`.

### Compact profile

`femm-mcp --profile compact` registers `server.COMPACT_TOOLS`. Every hint, `next` field and prompt
that names a tool outside it gets "(not in the compact profile: ...: reach the FEMM command with
femm_call ..., or restart the server with --profile full)" from `_common.compact_guidance` (tools are
wrapped by the registrar with `functools.wraps`, so the advertised schema is unchanged). When a new
hint names a tool a recovery path needs (a session tool, a property setter), add it to
`COMPACT_TOOLS` instead; `tests/test_compact_profile.py` checks every name and
`tests/test_agent_docs.py` caps both profiles' `tools/list` size.

### Bulk arrays: the real-array fast path

Bulk getters (`mo_getallnodes/elements/b/a` and their eo/ho/co forms) can return megabytes. Read
them through `experiments_core.Ops.real_array(name)` / `complex_array(name)` / `bulk()`, not
`link.call(name)`: they take the unparsed reply (`FemmLink.call_text`) and, when every token is real,
convert it with `ipc.parse_real_array` (Python `float()` per token, no regex, no complex objects;
bit-identical to the slow path: `tests/test_perf_paths.py`, live on real replies in `tests/live/test_live_core_reliability.py`). A reply with any complex token (an AC
solution) returns None there and falls back to `parse_reply`. `femm_mesh_arrays`, `femm_field_stats`,
the animation and the iron-loss sweeps use it (50k elements: 361 ms -> 56 ms for the element table).
Test doubles without `call_text` take the per-value path automatically.

### Sweeps: no `mo_close` between steps

`Ops.solve()` (= `mi_analyze` + `mi_loadsolution`) does not close the post-processor between sweep
steps. `mi_loadsolution` replaces the loaded solution in place (measured: identical replies to the
digit with and without `mo_close` in between, magnetostatic and time-harmonic, frequency changes
included), while every `mo_close` + reload cycle leaked about 9 MB in the engine (an experiment
battery ended at 16.5 MB instead of 334 MB; `docs/femm5-facts.md`, "Core reliability"). Do not add a
`mo_close` per step in a new experiment. The post-processor is closed only when a solve fails
(`close_post`), so nothing can read the previous step's field as the current one. A caller that
discards the engine right after (the Studio, batch scripts) wraps experiments in
`experiments_core.final_solve(False)` to skip the closing re-solve of the restored model
(`left_solved: false` in the result); MCP sessions keep the default re-solve.

### Error hints

`hint_for` (`tools/_common.py`) maps FEMM and link errors to the next action; `MESSAGE_HINTS` maps
message fragments (lower case, first match wins) for a `ToolInputError` without a hint, unrecognised
FEMM errors and plain `ValueError`s. A new input-error class in a pure module subclasses
`ValueError`, sets `tool_input = True` and takes `(message, hint)`. The tables in
`femm-troubleshooting/references/errors.md` are generated from `MESSAGE_HINTS` and the
`tool_input` classes; the `hint_for` table there is hand written and `tests/test_agent_docs.py`
checks that every hint it quotes is verbatim in `_common.py`.

## Adding a health rule

1. Write the rule as a pure function in `health.py` returning the dict built by `health._check`
   (`name, ok, value, expected, tolerance, message`; `ok: None` is informational, never FAIL). Unit
   test it with numbers from a benchmark.
2. If it is exposed on its own, add it to the rule dict in `tools/health.py` `femm_check_rule`.
3. If the live health check runs it, wire it into `diagnostics.run` and add its reported name to
   `diagnostics.RULE_NAMES` (that list is what `not_applicable` accepts).
4. Add its row (formula, default tolerance, usual cause of a FAIL) to
   `.claude/skills/femm-health-check/references/rules.md`; `tests/test_agent_docs.py` checks that
   table against `femm_check_rule("list")`. Run `python scripts/sync_agent_docs.py` for the generated
   inventories.

## Adding an analytic estimate

1. Write the formula in `estimate.py` (SI units, the formula in the docstring: `femm_estimate`
   returns it) and add it to `estimate.ESTIMATES`.
2. Register it in `estimate_meta.META` with its unit, its assumptions and the expected FEM agreement
   in % (`None` = the 10 % default, and say "no benchmark" in the assumptions). The tolerance is the
   idealisation error measured on a benchmark, not solver precision.
3. `tests/test_agent_docs.py` fails if a public function of `estimate.py` is in neither
   `ESTIMATES` nor its helper list, if `META` and `ESTIMATES` differ, or if a count of estimates in
   README or a skill is stale. Run `python scripts/sync_agent_docs.py` for the estimate inventory.

## FEMM 5 facts the design rests on (verified live on build 06Oct2026)

- **Transport.** FEMM 5's bindings all speak one protocol: TCP to `127.0.0.1:48015` (default),
  one request line = one MicroPython expression evaluated inside FEMM, one reply line =
  `error:<msg>` or tab-separated values. The engine evaluates the line as MicroPython source and
  does no unescaping of its own; `FemmLink.raw` (like pyFEMM) doubles every backslash, so a typed
  backslash arrives literally and no escape sequence can be expressed. `ipc.encode_str` therefore
  turns `\` into `/` and refuses strings containing `"` or control characters (docs/femm5-facts.md,
  "Request line escaping"). `femm_agent.ipc.FemmLink` implements it directly (no pyFEMM import
  needed). `femm_headlessw.exe --port N` (Windows, no console) / `femm_headless --port N` is spawned
  per session; several instances run on different ports. The engine exits when it receives `quit()`.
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
  the index and the rename map; the materials tool must do fuzzy lookup and propose the nearest names.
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
