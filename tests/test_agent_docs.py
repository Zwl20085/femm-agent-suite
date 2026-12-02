"""The agent docs (skills, AGENTS.md, CLAUDE.md, README, docs/) agree with the code in both directions.

Generated tables are checked by scripts/sync_agent_docs.py --check; the rest here is what a
generator cannot own: hand-written tool rows, links and anchors, skill references, counts in prose,
template and rename coverage, and frontmatter.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import re
from pathlib import Path
from typing import Annotated, Optional
from urllib.parse import unquote

import pytest
from pydantic import Field

from femm_agent import estimate, estimate_meta, guide, templates
from femm_agent.server import build_server
from femm_agent.sessions import SessionManager

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude" / "skills"
IS_SDIST = (ROOT / "PKG-INFO").is_file() and not (ROOT / ".git").exists()
SDIST_EXCLUDED_MEDIA = (".gif", ".mp4")
TOOL = re.compile(r"`(femm_[a-z0-9_]+)`")
# public functions of estimate.py that are helpers, not closed-form references
NOT_ESTIMATES = {"resolve_pole_pairs", "pole_pairs_of", "harmonics", "park", "inverse_park"}


def _sync():
    spec = importlib.util.spec_from_file_location("sync_agent_docs", ROOT / "scripts" / "sync_agent_docs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def reg(tmp_path_factory):
    _mcp, ctx = build_server(SessionManager(install=None, default_work_dir=tmp_path_factory.mktemp("w")))
    assert not ctx.extras["skipped_groups"]
    return ctx.extras


def _git_tracked() -> set[Path] | None:
    """Files git tracks in this checkout, or None outside a git checkout (an unpacked sdist). Untracked
    notes in a working tree (local review documents) must not change what the suite collects: the
    test count is then the same in every checkout of one commit."""
    if not (ROOT / ".git").exists():
        return None
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return {(ROOT / p).resolve() for p in out.decode("utf-8").split("\0") if p}


def _md_files() -> list[Path]:
    files = [ROOT / n for n in ("README.md", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "CHANGELOG.md")]
    for d in ("docs", "examples", "data"):
        files += sorted((ROOT / d).rglob("*.md"))
    files += sorted(SKILLS.rglob("*.md"))
    tracked = _git_tracked()
    return [f for f in files if f.is_file() and (tracked is None or f.resolve() in tracked)]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# ============================================================================= generated blocks

def test_generated_blocks_are_in_sync():
    problems = _sync().run(write=False)
    assert not problems, "\n".join(problems) + "\nrun: python scripts/sync_agent_docs.py --write"


def test_sync_check_fails_on_a_missing_tool_row(tmp_path, monkeypatch):
    """The gate is real: delete one row of the router table and --check reports it."""
    sync = _sync()
    src = ROOT / ".claude" / "skills" / "femm" / "SKILL.md"
    text = _read(src)
    broken = re.sub(r"(?m)^\| Scripting \|.*\n", "", text, count=1)
    assert broken != text
    fake_root = tmp_path / "root"
    for rel in sync.TARGETS:
        dst = fake_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(_read(ROOT / rel), encoding="utf-8")
    idx = fake_root / "data" / "materials" / "name_index.json"
    idx.parent.mkdir(parents=True)
    idx.write_text(_read(ROOT / "data" / "materials" / "name_index.json"), encoding="utf-8")
    (fake_root / ".claude/skills/femm/SKILL.md").write_text(broken, encoding="utf-8")
    monkeypatch.setattr(sync, "ROOT", fake_root)
    problems = sync.run(write=False)
    assert any("femm/SKILL.md" in p and "router-tools" in p for p in problems), problems


# ============================================================================= tools, both directions

def test_router_table_lists_exactly_the_registered_tools(reg):
    text = _read(SKILLS / "femm" / "SKILL.md")
    block = re.search(r"<!-- BEGIN GENERATED: router-tools.*?<!-- END GENERATED: router-tools -->", text, re.S)
    assert block
    assert set(TOOL.findall(block.group(0))) == set(reg["tools"])


def test_tool_map_has_one_row_per_registered_tool_in_its_group_section(reg):
    labels = _sync().GROUP_LABELS
    text = _read(SKILLS / "femm" / "references" / "tool-map.md")
    sections = {m.group(1).split(" - ")[0].strip(): m.group(2)
                for m in re.finditer(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |\Z)", text)}
    all_rows = []
    for g, names in reg["groups"].items():
        label = labels[g]
        assert label in sections, f"tool-map.md has no section '## {label}' for group {g}"
        rows = re.findall(r"(?m)^\| `(femm_[a-z0-9_]+)` \|", sections[label])
        assert sorted(rows) == sorted(names), (g, sorted(set(rows) ^ set(names)))
        all_rows += rows
    assert len(all_rows) == len(set(all_rows)) == len(reg["tools"])


def test_every_tool_name_in_any_markdown_is_registered(reg):
    not_tools = {"femm_agent", "femm_headless", "femm_headlessw", "femm_gui", "femm_dir", "femm_agent_work",
                 "femm_agent_no_gui", "femm_lua", "femm_qt", "femm_mcp", "femm_agent_home",
                 "femm_install"}     # the live tests' fixture
    token = re.compile(r"(?<![A-Za-z0-9_.\-/\\])femm_[a-z][a-z0-9_]*")
    missing: dict[str, list[str]] = {}
    for f in _md_files():
        if f.name == "CHANGELOG.md":
            continue                     # history names tools of older versions
        for tok in set(token.findall(_read(f))):
            tok = tok.rstrip("_")
            if tok not in reg["tools"] and tok not in not_tools:
                missing.setdefault(tok, []).append(str(f.relative_to(ROOT)))
    assert not missing, f"documented but not registered: {missing}"


# ============================================================================= links, anchors, references

def _slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, drop punctuation except - and _, spaces -> hyphens."""
    h = re.sub(r"<[^>]+>", "", heading).strip().lower()
    h = re.sub(r"[^\w\- ]", "", h)
    return h.replace(" ", "-")


def _anchors(p: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", _read(p), flags=re.S)
    seen: dict[str, int] = {}
    out = set()
    for m in re.finditer(r"(?m)^#{1,6} (.+?)\s*#*$", text):
        s = _slug(m.group(1))
        n = seen.get(s, 0)
        out.add(s if n == 0 else f"{s}-{n}")
        seen[s] = n + 1
    out |= set(re.findall(r'<a (?:name|id)="([^"]+)"', text))
    return out


LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|<(?:img|a)\s[^>]*?(?:src|href)=\"([^\"]+)\"")


@pytest.mark.parametrize("doc", _md_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_and_anchors_resolve(doc):
    text = re.sub(r"```.*?```", "", _read(doc), flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)                           # inline code is not a link
    bad = []
    for m in LINK.finditer(text):
        target = m.group(1) or m.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target):
            continue
        path, _, anchor = target.partition("#")
        dest = (doc.parent / unquote(path)) if path else doc
        if not dest.exists():
            if IS_SDIST and path.lower().endswith(SDIST_EXCLUDED_MEDIA):
                continue
            bad.append(target)
            continue
        if anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
            bad.append(target)
    assert not bad, f"{doc.relative_to(ROOT)}: unresolved links {bad}"


def _skill_dirs() -> list[Path]:
    return sorted(d for d in SKILLS.iterdir() if (d / "SKILL.md").is_file())


@pytest.mark.parametrize("skill", _skill_dirs(), ids=lambda d: d.name)
def test_skill_references_resolve_and_none_is_orphaned(skill):
    refs = {p.name for p in (skill / "references").glob("*")} if (skill / "references").is_dir() else set()
    docs = [skill / "SKILL.md", *((skill / "references").glob("*.md") if refs else [])]
    named: set[str] = set()
    # `references/x.md` is this skill's file; `femm-other` references/x.md or femm-other/references/x.md
    # names another skill's file, which must exist there
    mention = re.compile(r"(?:`?(femm[\w-]*)`?(?:/| ))?(?<![\w-])references/([\w.-]+\.md)")
    for p in docs:
        for other, ref in mention.findall(_read(p)):
            if other and other != skill.name:
                assert (SKILLS / other / "references" / ref).is_file(), (p.name, other, ref)
            else:
                named.add(ref)
    assert named <= refs, f"{skill.name}: names missing reference files {sorted(named - refs)}"
    assert refs <= named, f"{skill.name}: reference files no document of the skill points to {sorted(refs - named)}"


def test_skill_names_mentioned_anywhere_exist():
    names = {d.name for d in _skill_dirs()}
    for f in _md_files():
        for tok in set(re.findall(r"`(femm-[a-z-]+)`", _read(f))):
            assert tok in names or tok in {"femm-mcp", "femm-studio", "femm-lua", "femm-qt", "femm-agent-suite",
                                    "femm-studio-jobs", "femm-theme"}, \
                (str(f.relative_to(ROOT)), tok)


# ============================================================================= counts and registries

def test_estimates_registry_parity():
    public = {n for n, f in vars(estimate).items()
              if inspect.isfunction(f) and not n.startswith("_") and f.__module__ == estimate.__name__}
    assert public - NOT_ESTIMATES == set(estimate.ESTIMATES), (
        "a public formula in estimate.py must be in estimate.ESTIMATES and estimate_meta.META "
        f"(or listed in NOT_ESTIMATES): {sorted((public - NOT_ESTIMATES) ^ set(estimate.ESTIMATES))}")
    assert set(estimate_meta.META) == set(estimate.ESTIMATES) | set(estimate_meta.ALIASES)
    for name, (unit, assumptions, tol) in estimate_meta.META.items():
        assert unit and assumptions and (tol is None or tol > 0), name


def test_estimate_counts_in_prose_match():
    n = len(estimate.ESTIMATES)
    pat = re.compile(r"\b(\d+) (closed-form|analytic estimates|estimates\b|formulas with)")
    files = [ROOT / "README.md", *SKILLS.rglob("*.md"), ROOT / "AGENTS.md"]
    claims = [(f.name, int(m.group(1))) for f in files if f.is_file() for m in pat.finditer(_read(f))]
    assert claims and all(c == n for _f, c in claims), (n, claims)


def test_skill_count_badge_and_prose():
    n = len(guide.list_skills())
    text = _read(ROOT / "README.md")
    assert f"Claude%20skills-{n}-" in text
    words = {11: "eleven", 12: "twelve", 10: "ten"}
    for m in re.finditer(r"(?i)\b(\d+|ten|eleven|twelve) (?:Claude )?skills\b", text):
        v = m.group(1).lower()
        assert (int(v) if v.isdigit() else {w: k for k, w in words.items()}[v]) == n, m.group(0)


def test_every_template_is_in_the_machine_design_skill_and_examples_readme():
    skill = _read(SKILLS / "femm-machine-design" / "SKILL.md")
    examples = _read(ROOT / "examples" / "README.md")
    for name in templates.TEMPLATES:
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])")
        assert pat.search(skill), f"template {name} not in femm-machine-design/SKILL.md"
        assert pat.search(examples), f"template {name} not in examples/README.md"


def test_rename_targets_exist_in_the_material_data():
    idx = json.loads(_read(ROOT / "data" / "materials" / "name_index.json"))
    names = {m["name"] for m in json.loads(_read(ROOT / "data" / "materials" / "magnetics.json"))["materials"]}
    legacy = idx["fem42_legacy_map"]
    assert legacy and set(legacy.values()) <= names, sorted(set(legacy.values()) - names)
    for k, v in idx["fem42_favourites"].items():
        assert set(v["fem5_candidates"]) <= names, k
    assert set(idx.get("fem42_legacy_notes", {})) <= set(legacy) | set(idx["fem42_favourites"])
    from femm_agent import materials
    lm = materials.MaterialLibrary(use_user_library=False).legacy_map
    assert {k: v for k, v in legacy.items()} == {k: lm[k] for k in legacy}


def test_hand_written_hint_table_quotes_the_code():
    """The FEMM-error hint table in errors.md is hand written (hint_for is code): every hint must be verbatim."""
    src = _read(ROOT / "src" / "femm_agent" / "tools" / "_common.py")
    src_flat = re.sub(r'"\s*\n\s*"', "", src)                      # join implicit string concatenations
    text = _read(SKILLS / "femm-troubleshooting" / "references" / "errors.md")
    sect = text.split("## FEMM errors translated by the server", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"(?m)^\| [^|]+ \| (.+) \|$", sect)[1:]
    assert len(rows) >= 15
    for hint in rows:
        hint = hint.split("else: ", 1)[-1]
        if hint.startswith("Hint") or hint.startswith("---"):
            continue
        assert hint in src_flat, f"errors.md hint not in tools/_common.py: {hint!r}"


def test_rules_table_matches_femm_check_rule(reg):
    names = {k.split(" ")[0] for k in reg["tools"]["femm_check_rule"]("list")["result"]}
    text = _read(SKILLS / "femm-health-check" / "references" / "rules.md")
    table = text.split("| Rule (`femm_check_rule` name)", 1)[1].split("\n\n", 1)[0]
    documented = set(re.findall(r"(?m)^\| `([a-z_]+)`", table))
    assert documented == names, sorted(documented ^ names)


# ============================================================================= frontmatter

# phrases users type that must keep triggering each skill (case-insensitive substrings of the description)
TRIGGERS = {
    "femm": ["FEMM", "pyFEMM", ".fem", ".ans", "cogging", "back-EMF", "inductance", "force", "capacitance",
             "2D FEA", "magnetostatic", "looks wrong"],
    "femm-electrostatics-thermal-currentflow": ["electrostatic", "heat flow", "current flow", "capacitance",
                                                "electric field", "temperature", "thermal resistance", "resistance",
                                                "busbar", ".fee", ".feh", ".fec"],
    "femm-experiments": ["force vs position", "torque vs angle", "cogging", "back-EMF", "Ld/Lq", "inductance",
                         "efficiency map", "torque-slip", "AC sweep", "parametric", "magnet operating point",
                         "actuator", "motor"],
    "femm-geometry": ["draw", "DXF", "slots", "rotate", "symmetry", "mesh", "no material assigned"],
    "femm-health-check": ["health", "estimate", "PASS", "is this right", "can I trust"],
    "femm-machine-design": ["slots and poles", "winding factor", "magnet", "Carter", "back-EMF", "dq torque",
                            "IPM", "induction motor", "transformer", "solenoid", "motor", "template"],
    "femm-magnetics": ["magnetostatic", "AC", "axisymmetric", "air-gap element", "flux linkage", "inductance",
                       "force", "torque", "solenoid", "transformer", "motor"],
    "femm-materials": ["material", "M-19", "B-H", "magnet", "Couldn't load", "lamination", "wire", "4.2"],
    "femm-postprocess": ["point values", "block", "flux linkage", "force", "torque", "losses", "plot", "report",
                         "compared"],
    "femm-scripting": ["femm_call", "MicroPython", "Lua", "pyFEMM", "script", "migration"],
    "femm-troubleshooting": ["error", "femm_doctor", "FEMM_DIR", "ok false", "solve fails", "no material assigned",
                             "headless"],
}


@pytest.mark.parametrize("skill", _skill_dirs(), ids=lambda d: d.name)
def test_skill_frontmatter(skill):
    fm = guide._front_matter(_read(skill / "SKILL.md"))
    assert fm.get("name") == skill.name
    d = fm.get("description", "")
    assert 100 <= len(d) <= 450, (skill.name, len(d))            # loaded every turn: keep it short
    missing = [t for t in TRIGGERS[skill.name] if t.lower() not in d.lower()]
    assert not missing, f"{skill.name}: description lost trigger phrases {missing}"


def test_every_skill_has_a_trigger_list():
    assert set(TRIGGERS) == {d.name for d in _skill_dirs()}


# ============================================================================= the MCP surface

def _field_description(annotation) -> str | None:
    """The Field(description=...) inside ``Annotated[T, Field(...)]``, else None."""
    for m in getattr(annotation, "__metadata__", ()):
        if getattr(m, "description", None):
            return m.description
    return None


def undocumented_parameters(tools: dict) -> list[str]:
    """``tool.param`` for every parameter (but ``session``) with neither a Field description nor its name in
    the docstring. Annotations are read as the MCP schema reads them, ``inspect.signature(fn,
    eval_str=True)``: NOT ``typing.get_type_hints``, which on Python 3.10 wraps a parameter whose default is
    None in Optional[...] and so hides the Annotated metadata (CI, ubuntu 3.10, PR #10)."""
    bad = []
    for name, fn in tools.items():
        doc = inspect.getdoc(fn) or ""
        for p, par in inspect.signature(fn, eval_str=True).parameters.items():
            if p == "session":
                continue
            if _field_description(par.annotation) is None and \
                    not re.search(rf"(?<![A-Za-z0-9_]){re.escape(p)}(?![A-Za-z0-9_])", doc):
                bad.append(f"{name}.{p}")
    return bad


def test_every_tool_parameter_is_documented(reg):
    bad = undocumented_parameters(reg["tools"])
    assert not bad, f"parameters documented neither in the docstring nor in Field(description=...): {bad}"


def test_parameter_doc_check_sees_optional_fields_and_still_catches_gaps():
    """Guard for the check above, on every Python version: an Optional parameter with a None default and a
    Field description counts as documented (it did not on 3.10 with get_type_hints), one without any is
    reported."""
    # (Annotated, Optional and Field are imported at module level: eval_str resolves them in the module)
    def femm_x(center: Annotated[Optional[list], Field(description="centre")] = None,
               args: Annotated[dict, Field(description="arguments")] = None,
               steps: Annotated[int, Field(description="steps")] = 3,
               bare: Optional[int] = None, named: int = 1, session: str = "main") -> dict:
        """Does x; `named` is explained here."""
        return {}

    assert undocumented_parameters({"femm_x": femm_x}) == ["femm_x.bare"]


def test_femm_facts_without_query_is_an_index(reg):
    facts = reg["tools"]["femm_facts"]
    idx = facts()
    assert idx["ok"] and idx["result"]["mode"] == "index" and "text" not in idx["result"]
    secs = idx["result"]["sections"]
    assert len(secs) > 10 and all({"heading", "slug", "lines"} == set(s) for s in secs)
    assert len(json.dumps(idx)) < 6000
    full = facts(full=True)["result"]
    assert full["mode"] == "full" and len(full["text"]) == idx["result"]["chars"]
    q = facts("Sector models")["result"]
    assert q["matched"] >= 1 and "sections" in q


def _run(coro):
    import asyncio
    return asyncio.run(coro)


def test_resources_and_prompts_are_served(tmp_path):
    mcp, ctx = build_server(SessionManager(install=None, default_work_dir=tmp_path))
    assert set(ctx.extras["prompts"]) == {"build_and_verify_device", "audit_fem_model", "port_femm42_script"}
    uris = {str(r.uri) for r in _run(mcp.list_resources())}
    assert {"femm://skills", "femm://facts/index", "femm://templates"} <= uris

    def text(uri):
        out = _run(mcp.read_resource(uri))
        first = list(out)[0]
        return getattr(first, "content", None) or getattr(first, "text", "")

    assert json.loads(text("femm://skills"))[0]["name"] == "femm"
    assert text("femm://skills/femm-health-check").startswith("---")
    assert "Health rules" in text("femm://skills/femm-health-check/rules.md")
    assert any(s["slug"].startswith("sector-models") for s in json.loads(text("femm://facts/index")))
    assert text("femm://facts/sector-models").startswith("## Sector models")
    assert {t["name"] for t in json.loads(text("femm://templates"))} == set(templates.TEMPLATES)
    assert json.loads(text("femm://templates/ipm"))["name"] == "ipm"
    p = _run(mcp.get_prompt("audit_fem_model", {"path": "m.fem"}))
    assert "femm_file_summary" in p.messages[0].content.text


def test_compact_profile_is_a_subset_with_femm_call(tmp_path):
    from femm_agent import server
    _m, full = build_server(SessionManager(install=None, default_work_dir=tmp_path))
    _m, comp = build_server(SessionManager(install=None, default_work_dir=tmp_path), profile="compact")
    assert set(comp.extras["tools"]) == server.COMPACT_TOOLS <= set(full.extras["tools"])
    assert {"femm_call", "femm_api_search", "femm_guide", "femm_health_check", "femm_star_repo"} <= server.COMPACT_TOOLS
    assert comp.extras["prompts"] and comp.extras["resources"]
    assert server.parse_profile(["--profile", "compact"]) == "compact" == server.parse_profile(["--profile=compact"])
    assert server.parse_profile([]) == "full"
    with pytest.raises(ValueError):
        build_server(SessionManager(install=None, default_work_dir=tmp_path), profile="tiny")


def _tools_list_bytes(mcp) -> int:
    tools = _run(mcp.list_tools())
    return sum(len(json.dumps(t.model_dump(mode="json", by_alias=True, exclude_none=True),
                              separators=(",", ":")).encode()) for t in tools)


def test_tools_list_size_ceiling(tmp_path):
    """Ratchet: tools/list is sent on every turn. Lower the ceilings when the schemas shrink."""
    mcp, _ = build_server(SessionManager(install=None, default_work_dir=tmp_path))
    comp, _ = build_server(SessionManager(install=None, default_work_dir=tmp_path), profile="compact")
    assert _tools_list_bytes(mcp) <= 97_200
    assert _tools_list_bytes(comp) <= 63_000      # 62,340 measured with the 54 compact tools (review 3)
