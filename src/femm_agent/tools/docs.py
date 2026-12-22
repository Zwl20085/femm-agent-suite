"""Documentation tools: command catalog, the installed FEMM manual, examples and verified facts."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from .. import catalog, guide
from ..catalog import data_dir
from ..config import PHYSICS
from ._common import ToolContext, ToolInputError, envelope, number

_HEADING = re.compile(r"^\s*(\d+(?:\.\d+){1,3})\.?\s+([A-Z][^.+=]{2,90}?)\s*$")


MAX_FACTS_CHARS = 24_000       # of one femm_facts(query=) reply


def manual_text(ctx: ToolContext, refresh: bool = False) -> tuple[str, str]:
    """Extract the installed manual.pdf to text once (pdftotext if on PATH, else pypdf); cached in
    <work root>/_cache/manual.txt. Returns (text, how)."""
    inst = ctx.sessions.install
    cache = ctx.sessions.default_work_dir / "_cache" / "manual.txt"
    if cache.is_file() and not refresh:
        return cache.read_text(encoding="utf-8", errors="replace"), f"cache {cache.as_posix()}"
    pdf = inst.manual_pdf if inst else None
    if pdf is None:
        raise ToolInputError("the FEMM manual (manual.pdf) was not found in the install",
                             "Use femm_api_search / femm_api_get (the catalog is built from the manual).")
    cache.parent.mkdir(parents=True, exist_ok=True)
    exe = shutil.which("pdftotext")
    if exe:
        r = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(pdf), str(cache)], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        if r.returncode == 0 and cache.is_file():
            return cache.read_text(encoding="utf-8", errors="replace"), "pdftotext"
    try:
        from pypdf import PdfReader  # optional
    except Exception:
        raise ToolInputError("cannot extract the manual: neither pdftotext nor pypdf is available",
                             "pip install pypdf (or install poppler's pdftotext), or use femm_api_search.")
    text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(pdf)).pages)
    cache.write_text(text, encoding="utf-8")
    return text, "pypdf"


def sections(text: str) -> list[dict[str, Any]]:
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        if ". . ." in ln or "...." in ln:
            continue          # table of contents
        m = _HEADING.match(ln)
        if m and len(ln.strip()) < 100:
            out.append({"number": m.group(1), "title": m.group(2).strip(), "line": i})
    return out


def find_section(text: str, query: str, max_chars: int = 6000) -> dict[str, Any]:
    lines = text.splitlines()
    secs = sections(text)
    q = query.strip().lower()

    def body(k: int) -> str:
        start = secs[k]["line"]
        level = secs[k]["number"].count(".")
        end = len(lines)
        for j in range(k + 1, len(secs)):
            if secs[j]["number"].count(".") <= level:
                end = secs[j]["line"]
                break
        return "\n".join(lines[start:end])

    hit = None
    for k, sct in enumerate(secs):
        if q == sct["number"] or q == f"{sct['number']} {sct['title']}".lower():
            hit = k
            break
    if hit is None:
        for k, sct in enumerate(secs):
            if q in sct["title"].lower():
                hit = k
                break
    if hit is not None:
        txt = body(hit)
        return {"match": "heading", "section": f"{secs[hit]['number']} {secs[hit]['title']}",
                "text": txt[:max_chars], "truncated": len(txt) > max_chars, "chars": len(txt)}
    # keyword search: rank sections by number of hits, return snippets
    idx = [i for i, ln in enumerate(lines) if q in ln.lower()]
    if not idx:
        raise ToolInputError(f"{query!r} not found in the manual",
                             "Try a shorter keyword, a section number like '3.7.1', or femm_api_search.")

    def owner(i: int) -> str:
        best = None
        for sct in secs:
            if sct["line"] <= i:
                best = sct
            else:
                break
        return f"{best['number']} {best['title']}" if best else "(front matter)"

    snippets, used, budget = [], set(), max_chars
    for i in idx:
        if any(abs(i - u) < 12 for u in used):
            continue
        used.add(i)
        snip = "\n".join(lines[max(0, i - 4): i + 12])
        if budget - len(snip) < 0:
            break
        budget -= len(snip)
        snippets.append({"section": owner(i), "line": i + 1, "text": snip})
    return {"match": "keyword", "hits": len(idx), "snippets": snippets}


def register(mcp, ctx: ToolContext) -> None:
    @mcp.tool()
    def femm_api_search(query: Annotated[str, Field(description="Words or a command name to look for.")], physics: str | None = None, phase: str | None = None, limit: Annotated[int, Field(description="Maximum number of matches.")] = 15) -> dict:
        """Search the catalog of every FEMM 5 scripting command (name, signature, description).
        physics: magnetics|electrostatics|heatflow|currentflow (common commands always included);
        phase: pre (mi_/ei_/hi_/ci_) or post (mo_/eo_/ho_/co_). Examples: 'block integral',
        'air gap', 'boundary', 'bitmap', 'mi_addmaterial'. Then femm_api_get(name) for full args."""
        def run():
            if physics is not None and physics not in PHYSICS:
                raise ToolInputError(f"unknown physics {physics!r}", f"Use one of {', '.join(PHYSICS)}, or leave it unset.")
            if phase not in (None, "pre", "post"):
                raise ToolInputError(f"unknown phase {phase!r}", "Use phase='pre' or phase='post', or leave it unset.")
            number(limit, "limit", ge=1)
            hits = catalog.search(query, physics=physics, phase=phase, limit=limit)
            out: dict[str, Any] = {"matches": hits, "catalog_size": len(catalog.CATALOG)}
            if catalog.CATALOG.warning:
                out["warning"] = catalog.CATALOG.warning
            return out
        return envelope(run)

    @mcp.tool()
    def femm_api_get(name: str) -> dict:
        """Full catalog entry of one command: args (name, type, optional, description), return
        value, integer code tables (enums), read_only flag, notes (e.g. pyFEMM-only helpers the
        engine does not define), and where it is documented in the manual."""
        def run():
            c = catalog.get(name)
            if c is None:
                near = [r["name"] for r in catalog.search(name, limit=6)]
                raise ToolInputError(f"{name!r} is not in the catalog", f"Closest: {near}. Use femm_api_search.")
            return dict(c, signature=catalog.Catalog.signature(c))
        return envelope(run)

    @mcp.tool()
    def femm_manual_section(query: str, max_chars: Annotated[int, Field(description="Maximum characters returned.")] = 6000, refresh: Annotated[bool, Field(description="Re-extract the manual text instead of using the cache.")] = False) -> dict:
        """Read the installed FEMM 5 manual (manual.pdf, extracted to text once and cached).
        query: a section number ('3.7.1'), a heading ('Data Extraction Commands', 'Boundary
        Conditions', 'Air Gap'), or a keyword ('mo_gapintegral', 'Kelvin'): headings return the
        section text, keywords return snippets with their section names."""
        def run():
            if not query.strip():
                raise ToolInputError("query is empty", "Pass a section number ('3.7.1'), a heading or a keyword.")
            number(max_chars, "max_chars", ge=200)
            text, how = manual_text(ctx, refresh)
            r = find_section(text, query, max_chars)
            r["source"] = how
            return r
        return envelope(run)

    @mcp.tool()
    def femm_examples_list(query: str = "", extension: str | None = None) -> dict:
        """Example models and scripts shipped with FEMM 5 (examples/ and pyfemm/examples/): name,
        path, size, and for models the header (problem type, units, frequency, depth). Filter by
        substring `query` and/or `extension` ('.fem', '.py', '.lua', ...). Open one with femm_open."""
        def run():
            files: list[dict[str, Any]] = []
            idx = data_dir() / "examples_index.json"
            if idx.is_file():
                files = json.loads(idx.read_text(encoding="utf-8")).get("files", [])
            known = {Path(f.get("path", "")).name.lower() for f in files}
            inst = ctx.sessions.install
            roots = []
            if inst is not None:
                if inst.examples_dir:
                    roots.append(inst.examples_dir)
                if inst.pyfemm_dir and (inst.pyfemm_dir / "examples").is_dir():
                    roots.append(inst.pyfemm_dir / "examples")
            for r in roots:
                for p in sorted(r.iterdir()):
                    if p.is_file() and p.name.lower() not in known:
                        files.append({"name": p.name, "path": p.as_posix(), "size_bytes": p.stat().st_size,
                                      "extension": p.suffix.lower(), "tree": r.name})
            # point indexed entries at the actual install if it moved
            for f in files:
                if inst is not None and f.get("path") and not Path(f["path"]).is_file():
                    for r in roots:
                        cand = r / f["name"]
                        if cand.is_file():
                            f["path"] = cand.as_posix()
            q = query.lower()
            sel = [f for f in files if (not q or q in f["name"].lower() or q in json.dumps(f).lower())
                   and (not extension or f.get("extension", "").lower() == extension.lower())]
            return {"count": len(sel), "files": sel}
        return envelope(run)

    @mcp.tool()
    def femm_facts(query: Annotated[str | None, Field(description=(
                       "Word or phrase; returns only the ## / ### sections that mention it (case-insensitive).")
                   )] = None,
                   full: Annotated[bool, Field(description=(
                       "With no query: True returns the whole file (about 70 kB); False (default) a section "
                       "index."))] = False) -> dict:
        """Verified FEMM 5 behaviour collected by this project (docs/femm5-facts.md): command
        quirks, units, what works headless, renamed materials, measured accuracy. With no `query` it
        returns a section index {sections: [{heading, slug, lines}], hint}; then call
        femm_facts(query=<word or heading>) for the matching sections (or read femm://facts/<slug>).
        Read this before trusting FEMM 4.2 habits."""
        def run():
            p = guide.facts_path()
            if p is None:
                raise ToolInputError("femm5-facts.md not found (neither packaged nor in a repo checkout)",
                                     "Reinstall: pip install --force-reinstall femm-studio, or use femm_manual_section / femm_api_get.")
            text = p.read_text(encoding="utf-8")
            if not query:
                if full:
                    return {"file": p.name, "mode": "full", "text": text}
                return {"file": p.name, "mode": "index", "chars": len(text),
                        "sections": [{"heading": s["heading"], "slug": s["slug"], "lines": s["lines"]}
                                     for s in guide.facts_sections(text)],
                        "hint": "femm_facts(query='<word or heading>') returns the matching sections; "
                                "femm_facts(full=True) the whole file."}
            parts = re.split(r"(?m)^(?=#{2,3} )", text)
            hits = [part for part in parts if query.lower() in part.lower()]
            # sections whose heading names the query first, then file order, up to MAX_FACTS_CHARS
            hits.sort(key=lambda part: query.lower() not in part.splitlines()[0].lower())
            shown: list[str] = []
            used = 0
            for part in hits:
                if shown and used + len(part) > MAX_FACTS_CHARS:
                    break
                shown.append(part)
                used += len(part)
            out: dict[str, Any] = {"file": p.name, "sections": shown, "matched": len(hits)}
            if len(shown) < len(hits):
                out["not_shown"] = [part.splitlines()[0].lstrip("# ") for part in hits[len(shown):]]
                out["hint"] = "Query one of the not_shown headings, or a more specific word."
            elif not hits:
                out["hint"] = "Nothing matches: femm_facts() lists the sections; try femm_manual_section or femm_api_search."
            return out
        return envelope(run)

    @mcp.tool()
    def femm_guide(topic: str | None = None, reference: str | None = None) -> dict:
        """The femm operating manual (the femm-* skills): safety rules, the build-solve-check loop,
        verified FEMM 5 behaviour and the tool map. Pure, no FEMM needed.

        Call this first if your client did not load the femm skills (i.e. you are not in Claude
        Code) and follow the rules it returns before driving FEMM.
        No args: index of all skills {name, description}, the full text of the 'femm' router skill
        and its reference files. topic='<skill>' (e.g. 'femm-magnetics', 'femm-health-check'): that
        skill's SKILL.md and its reference file names. topic + reference='<file>' (e.g.
        topic='femm-health-check', reference='rules.md'; '.md' optional): one reference file;
        reference alone searches every skill for that file name."""
        def run() -> Any:
            names = guide.skill_names()
            if topic is None and reference is None:
                return {"skills": guide.list_skills(), "topic": guide.ROUTER, "text": guide.read_skill(guide.ROUTER),
                        "references": guide.list_references(guide.ROUTER),
                        "next": "femm_guide(topic=<skill>) for the skill that fits the task"}
            t = topic
            if t is None:
                hits = [n for n in names if _has_ref(n, reference)]
                if len(hits) != 1:
                    where = f"found in {hits}" if hits else "not found in any skill"
                    raise ToolInputError(f"reference {reference!r} {where}",
                                         "Pass topic=<skill> too; femm_guide(topic=<skill>) lists its references.")
                t = hits[0]
            if t not in names:
                raise ToolInputError(f"unknown topic {t!r}", "Valid topics: " + ", ".join(names))
            refs = guide.list_references(t)
            if reference is not None:
                try:
                    text = guide.read_skill(t, reference)
                except (KeyError, ValueError):
                    raise ToolInputError(f"skill {t!r} has no reference {reference!r}",
                                         "Valid references: " + (", ".join(refs) or "(none)")) from None
                return {"topic": t, "reference": reference, "text": text}
            return {"topic": t, "text": guide.read_skill(t), "references": refs}
        return envelope(run)


    register_resources(mcp, ctx)


# ============================================================================ resources and prompts
# Read-only views of the knowledge base for clients that browse MCP resources (no tool call needed),
# and three workflow prompts. Only `name`, `description` and `mime_type` are passed to the decorators:
# that keyword set exists on mcp 2.x MCPServer and on mcp 1.x FastMCP alike.

PROMPT_BUILD = """You are driving FEMM 5 through the femm MCP tools to build and verify: {device}

Rules: read the femm skills first (in a client without them: femm_guide(), then femm_guide(topic=...)).
ok:false is a stop sign: read error.hint and act on it before anything else. Lengths are in the problem
units, angles in degrees, currents peak at AC. Work on copies of user files.
Steps:
1. femm_status (femm_doctor if anything looks wrong).
2. If a template fits (femm_template_list, femm_template_describe), femm_template_build(name, params);
   otherwise femm_new_document, femm_problem_define, draw, femm_material_search -> femm_material_load,
   femm_add_block_label for every region, boundaries, circuits.
3. Hand estimate first: femm_estimate(...) for the headline quantity (keep its tolerance).
4. femm_solve; the reply says checked:false and gives `next`: run femm_health_check (magnetics) or
   femm_check_rule (other physics) before quoting any number.
5. Read results (femm_point_values, femm_block_integral, femm_circuit_results, femm_experiment_*), then
   femm_estimate(name, args, fem_value=<FEM number>) for a PASS / CHECK / FAIL verdict.
6. femm_report. Report every FAIL and CHECK with its numbers and every doubt; never drop one.
"""

PROMPT_AUDIT = """Audit the FEMM model or solution file {path} without changing it.

1. femm_file_summary(path={path!r}) offline: problem type, units, depth, materials (nonlinear,
   magnets), boundaries, circuits and net turns, groups, bounding box. Check units and depth first
   (a factor 10 or 1000 is a units error; femm-troubleshooting has the ratio table).
2. femm_open the file, then femm_save(path=<a copy>.fem) and work only on the copy.
3. femm_solve on the copy, then femm_health_check (magnetics) or femm_check_rule (other physics);
   quote every FAIL / CHECK with its numbers.
4. Compare one headline quantity with femm_estimate(..., fem_value=...).
5. Summarise: what the model is, what it computes, which checks pass, which fail and why, and the
   doubts (from femm_report if you write one). Do not invent numbers that were not measured.
"""

PROMPT_PORT = """Port the FEMM 4.2 script {script_path} to FEMM 5 driven through the femm MCP tools.

1. Read the script. Lua 4: femm_run_lua(path) runs it unchanged once; to keep it, port it to
   MicroPython (femm_guide(topic='femm-scripting', reference='migration')). pyFEMM: it runs inside
   FEMM except for pyFEMM-only helpers (mo_getb, mo_geth, mi_setcurrent, ...); femm_api_get(name)
   marks them pyfemm_only. Replace point-value helpers with mo_getpointvalues (14 values).
2. Material names changed in FEMM 5 (M-19 Steel -> M-19 14 mil, Pure Iron -> ARMCO Pure Iron,
   NdFeB 32 MGOe has no entry): run every mi_getmaterial name through femm_material_search and use
   the name it returns; ask before substituting a magnet grade.
3. Command names have exactly one underscore after the prefix; check each with femm_api_search /
   femm_api_get. The model must be saved before mi_analyze.
4. Run the port step by step with femm_call / femm_run_script, then femm_solve and
   femm_health_check, and compare the numbers with the original script's output if the user has it.
5. Deliver the ported script (femm_export_pyfemm_script writes a standalone pyFEMM version of what
   was run) and list every change you made and why.
"""


def _skill_index() -> list[dict[str, Any]]:
    return [dict(s, references=guide.list_references(s["name"])) for s in guide.list_skills()]


def _read_facts() -> str:
    p = guide.facts_path()
    if p is None:
        raise ValueError("femm5-facts.md not found; reinstall: pip install --force-reinstall femm-studio")
    return p.read_text(encoding="utf-8")


def register_resources(mcp: Any, ctx: ToolContext) -> None:
    """femm://skills..., femm://facts/..., femm://templates... and the workflow prompts."""
    from .. import templates

    names: list[str] = []
    ctx.extras["resources"] = names
    ctx.extras["prompts"] = []

    def resource(uri: str, description: str, mime: str):
        names.append(uri)
        return mcp.resource(uri, name=uri.replace("femm://", "femm-").replace("/", "-").replace("{", "").replace("}", ""),
                            description=description, mime_type=mime)

    @resource("femm://skills", "Index of the femm skills: name, description, reference files.", "application/json")
    def skills_index() -> str:
        return json.dumps(_skill_index(), indent=1)

    @resource("femm://skills/{topic}", "One skill's SKILL.md (topic = skill name, e.g. femm-magnetics).",
              "text/markdown")
    def skill_text(topic: str) -> str:
        return guide.read_skill(topic)

    @resource("femm://skills/{topic}/{reference}",
              "One reference file of a skill (e.g. femm-health-check/rules.md; '.md' optional).", "text/markdown")
    def skill_reference(topic: str, reference: str) -> str:
        return guide.read_skill(topic, reference)

    @resource("femm://facts/index", "Section index of docs/femm5-facts.md (heading, slug, lines).",
              "application/json")
    def facts_index() -> str:
        return json.dumps([{k: s[k] for k in ("heading", "slug", "lines")}
                           for s in guide.facts_sections(_read_facts())], indent=1)

    @resource("femm://facts/{section}",
              "Sections of docs/femm5-facts.md by slug from femm://facts/index (or a part of one, e.g. "
              "'sector-models').", "text/markdown")
    def facts_section(section: str) -> str:
        hits = guide.facts_find(_read_facts(), section)
        if not hits:
            raise ValueError(f"no facts section matches {section!r}; read femm://facts/index for the slugs")
        return "\n".join(str(h["text"]) for h in hits)

    @resource("femm://templates", "The parametric model templates: name, family, title, summary.",
              "application/json")
    def templates_index() -> str:
        return json.dumps(templates.list_templates(), indent=1)

    @resource("femm://templates/{name}", "One template's parameter schema (as femm_template_describe).",
              "application/json")
    def template_schema(name: str) -> str:
        return json.dumps(templates.describe(name), indent=1)

    def prompt(fn):
        ctx.extras["prompts"].append(fn.__name__)
        return mcp.prompt(name=fn.__name__, description=(fn.__doc__ or "").strip())(fn)

    def for_profile(text: str) -> str:
        # compact profile: one closing line names the tools of the text that this server does not register
        allow = ctx.extras.get("compact_allow")
        if allow is None:
            return text
        from ._common import compact_note

        noted = compact_note(text, allow, ctx.extras.get("known_tools"))
        if noted == text:
            return text
        return text + "\n\nThis server runs the compact profile." + noted[len(text):]

    @prompt
    def build_and_verify_device(device_description: str) -> str:
        """Build a FEMM model of a device and verify it: template or drawing, hand estimate, solve,
        health check, graded comparison, report with every doubt."""
        return for_profile(PROMPT_BUILD.format(device=device_description))

    @prompt
    def audit_fem_model(path: str) -> str:
        """Audit an existing .fem / .fee / .feh / .fec model or .ans solution: offline summary, solve a
        copy, health check, estimate, findings."""
        return for_profile(PROMPT_AUDIT.format(path=path))

    @prompt
    def port_femm42_script(script_path: str) -> str:
        """Port a FEMM 4.2 Lua or pyFEMM script to FEMM 5: renamed materials, pyFEMM-only helpers,
        command checks, verification."""
        return for_profile(PROMPT_PORT.format(script_path=script_path))


def _has_ref(name: str, reference: str) -> bool:
    try:
        guide.read_skill(name, reference)
        return True
    except (KeyError, ValueError):
        return False
