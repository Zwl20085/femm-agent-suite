# Contributing

Thanks for helping make FEMM 5 agent-friendly.

## Ground rules

- **Verified facts only.** Anything written about FEMM behaviour (in docstrings, skills or
  `docs/femm5-facts.md`) must have been observed on a real FEMM 5 build. Mark the rest as
  *unverified*.
- **Offline tests must stay offline.** CI has no FEMM. Tests that need the engine carry
  `@pytest.mark.live` and are skipped by default.
- **No personal paths, no copied FEMM files.** The only hard-coded default is `C:\femm-qt`.
  Example models are ones we authored; solutions (`*.ans`) are never committed.
- **Every tool answers with the envelope** (`ok`, `result` or `error.message` + `error.hint`).
  Write hints as the next action the agent should take.

## Workflow

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest            # offline
.venv\Scripts\python -m pytest -m live    # with FEMM 5 installed
```

On macOS / Linux use `.venv/bin/python`.

Users install the released package with `pip install femm-studio` (the PyPI distribution name; the
import package is `femm_agent`). Releasing is described in [`docs/releasing.md`](docs/releasing.md).
A venv made before 0.3.0 has the package under its old distribution name: run
`pip uninstall femm-agent-suite` before `pip install -e ".[dev]"`.

1. Open an issue describing the tool or fix.
2. Implement with tests (`tests/`), update `docs/femm5-facts.md` and the relevant skill under
   `.claude/skills/`.
3. `tests/test_tool_names.py` and `tests/test_agent_docs.py` must pass: every `femm_*` name mentioned in
   the docs or skills has to be a registered tool, and links must resolve.
   Tables between `<!-- BEGIN GENERATED -->` markers and the pages in `docs/templates/` are generated:
   run `scripts/sync_agent_docs.py` or `scripts/gen_template_docs.py` instead of editing them
   ([`docs/dev/docs-and-skills.md`](docs/dev/docs-and-skills.md)).
4. Open a pull request. Keep the change focused.

CI installs the newest mcp (2.x). The 1.x fallback at the protocol boundary (`server.py`) has been run against
a real mcp 1.x by hand only (1.10.0 to 1.30.0, with pydantic 2.12.5). If you change it, repeat that in a
throwaway venv. mcp 1.21.0 and earlier do not import with the newest pydantic (upstream), so pin pydantic there.

## Open follow-ups

- A CI job on mcp 1.x, with pydantic pinned.
- `compare.py`: compare efficiency maps by interpolation, since the torque grids of two machines share no point.
- `force_vs_position`: add the check the other magnetostatic experiments have (`Run.expect_magnetostatic`).
- `health.torque_ripple`: decide what it means for the verdict; today it can be the only check behind a PASS.
- A unique default save name, so that a second unnamed model does not replace the first.

What these mean for users is in the README under [Limits](README.md#limits).

## Adding a FEMM command

Most FEMM commands are reachable through `femm_call` and documented in
`data/commands.json`. Add a dedicated tool only when the agent needs orchestration,
validation or safer defaults around the raw command.
