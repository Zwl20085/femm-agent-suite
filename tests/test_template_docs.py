"""docs/templates/ matches the template registry, and README / docs links and images resolve."""
import importlib.util
import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from femm_agent import templates

ROOT = Path(__file__).resolve().parents[1]
# An unpacked sdist (PKG-INFO at the root) leaves out the GIFs and MP4s by design (pyproject.toml
# `exclude`); only there may a link to such a file be missing.
IS_SDIST = (ROOT / "PKG-INFO").is_file() and not (ROOT / ".git").exists()
SDIST_EXCLUDED_MEDIA = (".gif", ".mp4")


def _gen():
    spec = importlib.util.spec_from_file_location("gen_template_docs", ROOT / "scripts" / "gen_template_docs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_template_has_a_page_and_an_index_entry():
    gen = _gen()
    index = (ROOT / "docs" / "templates" / "README.md").read_text(encoding="utf-8")
    for name in templates.TEMPLATES:
        assert (ROOT / "docs" / "templates" / f"{name}.md").is_file(), name
        assert f"]({name}.md)" in index, name
        assert name in gen.PAGES, f"scripts/gen_template_docs.py has no page content for {name!r}"


@pytest.mark.parametrize("path_text", sorted(_gen().expected_files().items(), key=lambda kv: kv[0].name),
                         ids=lambda kv: kv[0].name)
def test_committed_pages_match_the_registry(path_text):
    """Drift test: regenerating the pages (parameter tables from templates.describe) gives the committed text."""
    path, text = path_text
    assert path.is_file(), f"{path.name} missing: run python scripts/gen_template_docs.py"
    assert path.read_text(encoding="utf-8") == text, f"{path.name} is stale: run python scripts/gen_template_docs.py"


def test_parameter_tables_list_every_parameter_with_unit_and_default():
    gen = _gen()
    for name in templates.TEMPLATES:
        d = templates.describe(name)
        table = gen.parameter_tables(d)
        for q in d["parameters"]:
            row = next(ln for ln in table.splitlines() if ln.startswith(f"| `{q['name']}` |"))
            assert f"| {q['unit']} |" in row and q["description"].replace("|", "\\|") in row, (name, q["name"])


def test_gallery_size_budget():
    """Budgets of the committed gallery: GIF <= 1.2 MB, PNG <= 250 kB, all of it <= 9 MB."""
    gal = ROOT / "docs" / "images" / "gallery"
    files = [f for f in gal.iterdir() if f.suffix in (".png", ".gif")]
    assert files
    over = [(f.name, f.stat().st_size) for f in files
            if f.stat().st_size > (1_200_000 if f.suffix == ".gif" else 250_000)]
    assert not over, over
    assert sum(f.stat().st_size for f in files) <= 9_000_000


LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|<(?:img|a)\s[^>]*?(?:src|href)=\"([^\"]+)\"")


def _docs():
    files = [ROOT / "README.md", ROOT / "examples" / "README.md"]
    files += sorted((ROOT / "docs" / "templates").glob("*.md"))
    return files


@pytest.mark.parametrize("doc", _docs(), ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_and_images_resolve(doc):
    text = doc.read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)          # code blocks are not links
    missing = []
    for m in LINK.finditer(text):
        target = m.group(1) or m.group(2)
        if re.match(r"^[a-z]+:", target) or target.startswith("#"):
            continue
        rel = unquote(target.split("#")[0])
        if rel and not (doc.parent / rel).exists():
            if IS_SDIST and rel.lower().endswith(SDIST_EXCLUDED_MEDIA):
                continue
            missing.append(target)
    assert not missing, f"{doc.relative_to(ROOT)}: broken relative links {missing}"
