"""Regenerate the tables in the agent docs that are projections of code or data.

    python scripts/sync_agent_docs.py            # same as --write
    python scripts/sync_agent_docs.py --write    # rewrite every generated block in place
    python scripts/sync_agent_docs.py --check    # exit 1 and list the stale blocks (CI, tests/test_agent_docs.py)

A generated block sits between

    <!-- BEGIN GENERATED: <id> (scripts/sync_agent_docs.py; edit the source, not this table) -->
    <!-- END GENERATED: <id> -->

and is rebuilt from its single source:

- ``router-tools``        the registered tools by group (server.build_server)     -> femm/SKILL.md
- ``tool-map-counts``     the same, counts per group                              -> femm/references/tool-map.md
- ``fem42-renames``       data/materials/name_index.json (fem42_legacy_map, fem42_favourites,
                          fem42_legacy_notes)                                     -> femm-materials legacy-names.md,
                                                                                     femm/references/femm5-vs-42.md
- ``message-hints``       tools/_common.MESSAGE_HINTS                             -> femm-troubleshooting errors.md
- ``input-error-classes`` every exception class with ``tool_input = True``        -> femm-troubleshooting errors.md
- ``check-rule-names``    femm_check_rule("list")                                 -> femm-health-check rules.md
- ``health-check-rules``  diagnostics.RULE_NAMES                                  -> femm-health-check rules.md
- ``estimates``           estimate_meta (unit, tolerance, arguments)              -> femm-health-check rules.md

Everything outside the markers (the physics judgement, the "when / why" of each tool) stays hand
written. Pure Python, no FEMM, no network.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

SKILLS = ROOT / ".claude" / "skills"
BLOCK = re.compile(r"(<!-- BEGIN GENERATED: (?P<id>[\w-]+)[^>]*-->\n)(?P<body>.*?)(<!-- END GENERATED: (?P=id) -->)",
                   re.S)
MARK = "(scripts/sync_agent_docs.py; edit the source, not this table)"

# group -> label used in the router table and the tool map (registration order is kept)
GROUP_LABELS = {
    "session": "Session", "document": "Document", "geometry": "Geometry", "properties": "Properties",
    "materials": "Materials", "mesh_solve": "Mesh and solve", "postproc": "Post-processing",
    "scripting": "Scripting", "docs": "Knowledge", "experiments": "Experiments and templates",
    "health": "Analytic layer", "report": "Judgement and reports",
}

# file (relative to ROOT) -> block ids it must contain
TARGETS: dict[str, tuple[str, ...]] = {
    ".claude/skills/femm/SKILL.md": ("router-tools",),
    ".claude/skills/femm/references/tool-map.md": ("tool-map-counts",),
    ".claude/skills/femm/references/femm5-vs-42.md": ("fem42-renames",),
    ".claude/skills/femm-materials/references/legacy-names.md": ("fem42-renames",),
    ".claude/skills/femm-troubleshooting/references/errors.md": ("message-hints", "input-error-classes"),
    ".claude/skills/femm-health-check/references/rules.md": ("check-rule-names", "health-check-rules", "estimates"),
}


# ----------------------------------------------------------------------------- sources

_REGISTRY: dict | None = None


def registry() -> dict:
    """{"tools": name -> fn, "groups": group -> [names]} of the FULL profile, without FEMM."""
    global _REGISTRY
    if _REGISTRY is None:
        from femm_agent.server import build_server
        from femm_agent.sessions import SessionManager

        _mcp, ctx = build_server(SessionManager(install=None, default_work_dir=Path(tempfile.mkdtemp())))
        if ctx.extras["skipped_groups"]:
            raise SystemExit(f"tool groups failed to load: {ctx.extras['skipped_groups']}")
        _REGISTRY = {"tools": ctx.extras["tools"], "groups": ctx.extras["groups"]}
    return _REGISTRY


def name_index() -> dict:
    return json.loads((ROOT / "data" / "materials" / "name_index.json").read_text(encoding="utf-8"))


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


# ----------------------------------------------------------------------------- generators

def gen_router_tools() -> str:
    groups = registry()["groups"]
    lines = ["| Phase | Tools |", "|---|---|"]
    for g, names in groups.items():
        lines.append(f"| {GROUP_LABELS.get(g, g)} | " + " ".join(f"`{n}`" for n in names) + " |")
    n = sum(len(v) for v in groups.values())
    lines.append("")
    lines.append(f"{n} tools in {len(groups)} groups (the full profile).")
    return "\n".join(lines) + "\n"


def gen_tool_map_counts() -> str:
    groups = registry()["groups"]
    lines = ["| Section below | Server group | Tools |", "|---|---|---:|"]
    for g, names in groups.items():
        lines.append(f"| {GROUP_LABELS.get(g, g)} | `{g}` | {len(names)} |")
    lines.append(f"| **all** | | **{sum(len(v) for v in groups.values())}** |")
    return "\n".join(lines) + "\n"


def fem42_rows() -> list[tuple[list[str], str, str]]:
    """[(FEMM 4.2 names, FEMM 5 cell, note)] from name_index.json, in the map's order."""
    idx = name_index()
    legacy: dict[str, str] = idx.get("fem42_legacy_map") or {}
    fav: dict[str, dict] = idx.get("fem42_favourites") or {}
    notes: dict[str, str] = idx.get("fem42_legacy_notes") or {}
    by_target: dict[str, list[str]] = {}
    for old, new in legacy.items():
        by_target.setdefault(new, []).append(old)
    rows: list[tuple[list[str], str, str]] = []
    for new, olds in by_target.items():
        same = olds == [new]
        note = "; ".join(dict.fromkeys(notes[o] for o in olds if o in notes))
        rows.append((olds, "unchanged" if same else f"`{new}`", note))
    for old, f in fav.items():
        if old in legacy:
            continue
        cands = f.get("fem5_candidates") or []
        if f.get("fem42_name_status", "").startswith("exact match"):
            cell = "unchanged"
        else:
            cell = "no entry; nearest " + " (or ".join(f"`{c}`" for c in cands) + (")" if len(cands) > 1 else "")
        rows.append(([old], cell, notes.get(old) or f.get("note", "")))
    return rows


def gen_fem42_renames() -> str:
    lines = ["| FEMM 4.2 name | FEMM 5 name | Note |", "|---|---|---|"]
    for olds, cell, note in fem42_rows():
        lines.append("| " + ", ".join(f"`{o}`" for o in olds) + f" | {cell} | {_cell(note)} |")
    lines.append("")
    lines.append("Source: `data/materials/name_index.json` (`fem42_legacy_map`, `fem42_favourites`, "
                 "`fem42_legacy_notes`); `femm_agent.materials.legacy_map()` reads the same file.")
    return "\n".join(lines) + "\n"


def gen_message_hints() -> str:
    from femm_agent.tools._common import DEFAULT_INPUT_HINT, MESSAGE_HINTS

    lines = ["| Message contains (lower case) | Hint (next action) |", "|---|---|"]
    for frag, hint in MESSAGE_HINTS:
        lines.append(f"| `{_cell(frag)}` | {_cell(hint)} |")
    lines.append("")
    lines.append(f"No match: \"{DEFAULT_INPUT_HINT}\" (input errors) or the FEMM fallback in the table above.")
    return "\n".join(lines) + "\n"


def input_error_classes() -> list[tuple[str, str, str]]:
    """[(class, module, first docstring line)] for ToolInputError and every `tool_input = True` class."""
    out = []
    for p in sorted((SRC / "femm_agent").rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        mod = ".".join(p.relative_to(SRC).with_suffix("").parts)
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            flagged = any(isinstance(s, ast.Assign) and any(getattr(t, "id", None) == "tool_input" for t in s.targets)
                          and getattr(s.value, "value", None) is True for s in node.body)
            if flagged or node.name == "ToolInputError":
                doc = " ".join((ast.get_docstring(node) or "").split()).replace("``", "`")
                first = re.split(r"(?<=[.;])\s", doc, maxsplit=1)[0]
                out.append((node.name, mod, first))
    return out


def gen_input_error_classes() -> str:
    lines = ["| Exception | Module | Raised for |", "|---|---|---|"]
    for name, mod, doc in input_error_classes():
        lines.append(f"| `{name}` | `{mod}` | {_cell(doc)} |")
    lines.append("")
    lines.append("All of them come back as `ok: false` with `error.message` and `error.hint` and no traceback; "
                 "only an unexpected exception adds `TypeName: message` and a short `trace`.")
    return "\n".join(lines) + "\n"


def check_rule_names() -> list[tuple[str, list[str]]]:
    res = registry()["tools"]["femm_check_rule"]("list")
    if not res.get("ok"):
        raise SystemExit(f"femm_check_rule('list') failed: {res}")
    return [(k, v["args"]) for k, v in res["result"].items()]


def gen_check_rule_names() -> str:
    lines = ["| `femm_check_rule` name | Arguments |", "|---|---|"]
    for k, args in check_rule_names():
        lines.append(f"| `{k}` | {', '.join(args)} |")
    return "\n".join(lines) + "\n"


def gen_health_check_rules() -> str:
    from femm_agent import diagnostics

    return ("Rule names `femm_health_check` reports (and accepts in `not_applicable`): "
            + ", ".join(f"`{n}`" for n in diagnostics.RULE_NAMES) + ".\n")


def gen_estimates() -> str:
    from femm_agent import estimate, estimate_meta

    lines = [f"{len(estimate.ESTIMATES)} closed-form estimates (`femm_estimate`; SI units; aliases: "
             + ", ".join(f"`{a}` = `{t}`" for a, t in estimate_meta.ALIASES.items()) + ").", "",
             "| Estimate | Unit | Expected FEM agreement | Arguments |", "|---|---|---:|---|"]
    for name in estimate.ESTIMATES:
        d = estimate_meta.describe(name)
        tol = d["expected_fea_tolerance_pct"]
        default = estimate_meta.META.get(name, ("", "", None))[2] is None
        lines.append(f"| `{name}` | {_cell(d['unit'])} | {tol:g} %{' (default)' if default else ''} | "
                     f"{', '.join(d['args'])} |")
    lines.append("")
    lines.append("`femm_estimate(name)` returns the formula and its assumptions; `fem_value=` grades a FEM number.")
    return "\n".join(lines) + "\n"


GENERATORS: dict[str, Callable[[], str]] = {
    "router-tools": gen_router_tools,
    "tool-map-counts": gen_tool_map_counts,
    "fem42-renames": gen_fem42_renames,
    "message-hints": gen_message_hints,
    "input-error-classes": gen_input_error_classes,
    "check-rule-names": gen_check_rule_names,
    "health-check-rules": gen_health_check_rules,
    "estimates": gen_estimates,
}


# ----------------------------------------------------------------------------- driver

def render(text: str, cache: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        bid = m.group("id")
        if bid not in GENERATORS:
            raise SystemExit(f"unknown generated block {bid!r}")
        if bid not in cache:
            cache[bid] = GENERATORS[bid]()
        return f"<!-- BEGIN GENERATED: {bid} {MARK} -->\n" + cache[bid] + m.group(4)
    return BLOCK.sub(sub, text)


def run(write: bool) -> list[str]:
    """Problems found (missing blocks, stale content); with write=True stale blocks are rewritten."""
    problems: list[str] = []
    cache: dict[str, str] = {}
    for rel, ids in TARGETS.items():
        p = ROOT / rel
        text = p.read_text(encoding="utf-8")
        found = [m.group("id") for m in BLOCK.finditer(text)]
        for bid in ids:
            if bid not in found:
                problems.append(f"{rel}: missing block <!-- BEGIN GENERATED: {bid} --> ... <!-- END GENERATED: {bid} -->")
        new = render(text, cache)
        if new != text:
            if write:
                p.write_text(new, encoding="utf-8", newline="\n")
                print(f"rewrote {rel}")
            else:
                stale = [m.group("id") for m, n in zip(BLOCK.finditer(text), BLOCK.finditer(new))
                         if m.group(0) != n.group(0)]
                problems.append(f"{rel}: stale block(s) {stale}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true", help="rewrite stale blocks (default)")
    g.add_argument("--check", action="store_true", help="report stale or missing blocks and exit 1")
    args = ap.parse_args(argv)
    problems = run(write=not args.check)
    if problems:
        for pr in problems:
            print(pr)
        if args.check:
            print("run: python scripts/sync_agent_docs.py --write")
        return 1 if args.check or any("missing block" in pr for pr in problems) else 0
    print("agent docs in sync" if args.check else "agent docs written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
