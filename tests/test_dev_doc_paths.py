"""Every backticked .py / .md path in AGENTS.md and docs/dev/*.md names a file that exists (offline)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "femm_agent"
DOCS = [ROOT / "AGENTS.md", *sorted((ROOT / "docs" / "dev").glob("*.md"))]
# `path/to/file.py` or `file.md`, optionally followed by ::test or (args): only the path part is checked
PATH = re.compile(r"`([A-Za-z0-9_./\\-]+\.(?:py|md))(?:::[^`]*)?`")
# where a relative path may start: the repo root, the package, the Studio package, the tool groups
BASES = [ROOT, PKG, PKG / "studio", PKG / "tools", ROOT / ".claude" / "skills"]
# names that are not repo files, each with the reason it is allowed
NOT_REPO_FILES = {
    "femm_agent/docs/femm5-facts.md": "where the wheel puts docs/femm5-facts.md (pyproject force-include)",
    "references/x.md": "placeholder for any skill reference file",
    "reproduce.py": "written into each Studio job folder at run time",
}
# not .claude as a whole: .claude/worktrees holds whole copies of the repo
SEARCH = [ROOT / d for d in ("src", "tests", "scripts", "docs", "examples", "data", ".claude/skills")]


def _resolves(ref: str) -> bool:
    ref = ref.replace("\\", "/")
    while ref.startswith("./"):
        ref = ref[2:]
    if ref in NOT_REPO_FILES:
        return True
    if "/" in ref:
        return any((b / ref).is_file() for b in BASES)
    if (ROOT / ref).is_file():
        return True
    return any(next(d.rglob(ref), None) is not None for d in SEARCH)


def _refs(doc: Path):
    text = doc.read_text(encoding="utf-8")
    return sorted({m.group(1) for m in PATH.finditer(text) if "*" not in m.group(1) and "<" not in m.group(1)})


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_backticked_paths_resolve(doc):
    refs = _refs(doc)
    assert refs, f"{doc.name}: no paths found (pattern broken?)"
    missing = [r for r in refs if not _resolves(r)]
    assert not missing, f"{doc.relative_to(ROOT)} names files that do not exist: {missing}"


def test_the_check_catches_a_missing_file(tmp_path):
    assert not _resolves("src/femm_agent/no_such_module.py")
    assert not _resolves("no_such_playbook.md")
    assert _resolves("tools/_common.py") and _resolves("docs/studio.md") and _resolves("app.py")
