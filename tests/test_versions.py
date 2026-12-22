"""Release plumbing: one version everywhere, the CHANGELOG heads with it, README counts match the registry."""
import json
import re
from pathlib import Path

import pytest

from femm_agent import __version__
from femm_agent.server import build_server
from femm_agent.sessions import SessionManager

ROOT = Path(__file__).resolve().parents[1]


def test_versions_agree():
    py = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8")).group(1)
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    assert py == plugin == __version__


def test_distribution_name_and_entry_points():
    """PyPI distribution `femm-studio`; import package, console scripts and MCP server name unchanged."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^name\s*=\s*"femm-studio"$', text)
    assert 'femm-mcp = "femm_agent.server:main"' in text
    assert 'femm-studio = "femm_agent.studio:cli"' in text
    code = "\n".join(line.split("#")[0] for line in re.sub(r"https://[^\s\"']+", "", text).splitlines())
    assert "femm-agent-suite" not in code, "old distribution name left in pyproject (outside URLs and comments)"
    assert "mcpServers" in (ROOT / ".mcp.json").read_text(encoding="utf-8")
    assert '"femm"' in (ROOT / ".mcp.json").read_text(encoding="utf-8")


def test_pypi_long_description_has_no_relative_links():
    """The hatch-fancy-pypi-readme substitutions make every README link and image absolute for PyPI."""
    tomllib = pytest.importorskip("tomllib")  # Python >= 3.11
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    hook = cfg["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]
    assert [f["path"] for f in hook["fragments"]] == ["README.md"]
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("<!-- mcp-name: io.github.Zwl20085/")
    for sub in hook["substitutions"]:
        text = re.sub(sub["pattern"], sub["replacement"], text)
    targets = re.findall(r'<(?:img|a)\s[^>]*?(?:src|href)="([^"]+)"', text)
    targets += re.findall(r"\]\(([^)\s]+)\)", text)
    assert targets
    relative = [t for t in targets if not t.startswith(("https://", "http://", "mailto:"))]
    assert not relative, relative
    images = re.findall(r'<img\s[^>]*?src="([^"]+)"', text)
    assert all(not i.startswith("https://github.com/Zwl20085/femm-agent-suite/blob/") for i in images), images


def test_changelog_top_heading_is_this_version():
    heads = re.findall(r"(?m)^## (.+)$", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    heads = heads[1:] if heads[:1] == ["Unreleased"] else heads      # changes on main after the last release
    assert heads and re.fullmatch(re.escape(__version__) + r" \(\d{4}-\d{2}-\d{2}\)", heads[0]), heads[:2]


def test_readme_tool_counts_match_registry(tmp_path):
    _mcp, ctx = build_server(SessionManager(install=None, default_work_dir=tmp_path))
    n = len(ctx.extras["tools"])
    groups = ctx.extras["groups"]
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"MCP%20tools-{n}-" in text
    claims = [int(x) for x in re.findall(r"(\d+) tools\b", text)]
    assert claims and all(c == n for c in claims), (claims, n)
    assert f"{len(groups)} tool groups" in text or f"in {len(groups)} groups" in text
    rows = dict(re.findall(r"(?m)^\| ([a-z -]+) \| (\d+) \| `femm_", text))
    readme_names = {"mesh and solve": "mesh_solve", "post-processing": "postproc"}
    for label, cnt in rows.items():
        g = readme_names.get(label, label)
        assert len(groups[g]) == int(cnt), (label, cnt, len(groups[g]))
    assert sum(int(c) for c in rows.values()) == n
