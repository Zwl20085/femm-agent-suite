"""PyPI / MCP registry plumbing: `femm-studio --mcp` runs only the MCP server, server.json matches the package,
the Studio's static sub-folders and test data ship in the wheel and the sdist."""
import json
import re
from pathlib import Path

import pytest

import femm_agent
import femm_agent.server
import femm_agent.studio as studio_pkg
import femm_agent.studio.server as studio_server
from femm_agent.studio import offers

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_flag_runs_only_the_mcp_server(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(femm_agent.server, "main", lambda argv=None: calls.append("server.main"))

    def no_http(*a, **k):
        raise AssertionError("--mcp must not start the Studio HTTP server")

    monkeypatch.setattr(studio_server, "make_server", no_http)
    monkeypatch.setattr(studio_pkg, "open_browser", lambda *a, **k: calls.append("browser"))
    assert studio_pkg.main(["--mcp"]) == 0
    assert calls == ["server.main"]
    out = capsys.readouterr()
    assert out.out == ""                 # stdout belongs to the MCP protocol


def test_mcp_flag_from_the_console_script_argv(monkeypatch):
    calls = []
    monkeypatch.setattr(femm_agent.server, "main", lambda argv=None: calls.append(1))
    monkeypatch.setattr("sys.argv", ["femm-studio", "--mcp"])
    with pytest.raises(SystemExit) as e:
        studio_pkg.cli()
    assert e.value.code == 0 and calls == [1]


def test_mcp_flag_refuses_studio_options(monkeypatch, capsys):
    monkeypatch.setattr(femm_agent.server, "main", lambda argv=None: pytest.fail("server must not start"))
    with pytest.raises(SystemExit) as e:
        studio_pkg.main(["--mcp", "--port", "0"])
    assert e.value.code == 2
    assert "--mcp" in capsys.readouterr().err


@pytest.mark.parametrize("extra", [["--profile", "compact"], ["--profile=compact"], ["--profile", "full"]])
def test_mcp_flag_takes_the_femm_mcp_options(monkeypatch, extra):
    got = []
    monkeypatch.setattr(femm_agent.server, "main", lambda argv=None: got.append(argv))
    assert studio_pkg.main(["--mcp", *extra]) == 0
    assert studio_pkg.main([*extra, "--mcp"]) == 0
    assert got == [extra, extra]


@pytest.mark.parametrize("bad", [["--no-browser"], ["--work-dir", "x"], ["--verbose"], ["--port=0"], ["--bogus"],
                                 ["--profile"]])
def test_mcp_flag_still_refuses_everything_else(monkeypatch, capsys, bad):
    monkeypatch.setattr(femm_agent.server, "main", lambda argv=None: pytest.fail("server must not start"))
    with pytest.raises(SystemExit) as e:
        studio_pkg.main(["--mcp", *bad])
    assert e.value.code == 2 and "--mcp" in capsys.readouterr().err


def test_server_json_matches_the_package():
    sj = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    readme_first = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0]
    marker = re.fullmatch(r"<!-- mcp-name: (\S+) -->", readme_first).group(1)
    assert sj["name"] == marker and sj["name"].startswith("io.github.Zwl20085/")
    assert sj["version"] == femm_agent.__version__
    assert len(sj["description"]) <= 100
    (pkg,) = sj["packages"]
    dist = re.search(r'(?m)^name\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8")).group(1)
    assert pkg["registryType"] == "pypi" and pkg["identifier"] == dist == "femm-studio"
    assert pkg["version"] == femm_agent.__version__
    assert pkg["runtimeHint"] == "uvx" and pkg["transport"] == {"type": "stdio"}
    assert pkg["packageArguments"] == [{"type": "positional", "value": "--mcp"}]


def test_reproduce_snippet_names_the_distribution():
    first = offers.snippet("round_wire", {}, [], {}, "0.3.0", "job").splitlines()[0]
    assert "femm-studio 0.3.0" in first and "femm-agent-suite" not in first


# ----------------------------------------------------------------------------- FEMM Studio files in the wheel and sdist

def test_every_static_folder_is_served_and_shipped():
    """The page's ES modules live in sub-folders of static/: each one must be in server.STATIC_SUBDIRS (or the
    browser gets 404), and the wheel ships the whole package tree, sub-folders included."""
    static = studio_server.STATIC_DIR
    folders = {p.relative_to(static).as_posix() for p in static.rglob("*") if p.is_dir() and p.name != "__pycache__"}
    assert folders and folders == set(studio_server.STATIC_SUBDIRS), folders ^ set(studio_server.STATIC_SUBDIRS)
    served = studio_server._static_files()
    for p in static.rglob("*"):
        if p.is_file() and p.suffix in studio_server.STATIC_TYPES:
            assert p.relative_to(static).as_posix() in served, p
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^packages = \["src/femm_agent"\]$', text)          # the wheel: the whole package tree


def test_the_sdist_carries_what_the_offline_studio_tests_need():
    """CI runs the offline tests, the JS ones included, from an unpacked sdist: it needs the tests (goldens,
    fixtures, tools) and the root package.json that marks the .js files as ES modules for node."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    sdist = text.split("[tool.hatch.build.targets.sdist]", 1)[1].split("\n[", 1)[0]
    include = re.findall(r'"([^"]+)"', re.search(r"only-include = \[(.*?)\]", sdist, re.S).group(1))
    exclude = re.findall(r'"([^"]+)"', re.search(r"exclude = \[(.*?)\]", sdist, re.S).group(1))
    assert {"src", "tests", "package.json"} <= set(include)
    assert json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["type"] == "module"
    assert not any(e.endswith((".hpb", ".js", ".json")) or e.startswith("tests") for e in exclude), exclude
    manifest = json.loads((ROOT / "tests" / "goldens" / "manifest.json").read_text(encoding="utf-8"))
    for name in manifest["files"]:
        assert (ROOT / "tests" / "goldens" / name).is_file(), name
    assert (ROOT / "tests" / "fixtures" / "femm5_calc_summaries.json").is_file()
