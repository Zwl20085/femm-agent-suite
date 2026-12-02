# CLAUDE.md

@AGENTS.md

The import above loads `AGENTS.md`, the developer guide shared with every coding agent: identity and
names, commands, module map, invariants, and the playbooks in `docs/dev/`. Follow it. Notes that
only concern Claude Code:

- `.claude/skills/` holds the eleven `femm*` skills: the operating manual for *driving* FEMM through
  the `femm_*` MCP tools, not a guide to this code. Claude Code loads them in this repo; they also
  ship in the wheel (`femm_guide`, `femm://skills/...`). When you add or rename a tool, template,
  hint, rule or estimate, run `.venv\Scripts\python scripts\sync_agent_docs.py` so their generated
  tables follow (`docs/dev/docs-and-skills.md`).
- `.claude-plugin/` is the Claude Code plugin manifest and `.mcp.json` its `femm` server definition
  (`uvx --from ${CLAUDE_PLUGIN_ROOT} femm-mcp`); `plugin.json` (its `version` is one of the five version strings, `docs/releasing.md`).
  `scripts/install.ps1` / `install.sh` install the package, the MCP server and the skills into
  `~/.claude/skills`.
- Subagent worktrees live in `.claude/worktrees/` (git-ignored, not packaged); leave them clean.
