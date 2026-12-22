"""FEMM Studio layering (docs/dev/studio-architecture.md), checked on the source: protocol/ imports
nothing else from the package and no solver; backends import no HTTP code; nothing in studio/ imports
mcp (``--mcp`` loads the MCP server lazily); only the femm5 backend and the Studio's FEMM-side pure
modules (offers.py, geometry.py) reach the rest of femm_agent, except ``femm_agent.compare`` (standard
library only), which ``backends/base.py`` shares with ``reporting``."""
import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "femm_agent" / "studio"
pytestmark = pytest.mark.unit

# files of studio/ that may import femm_agent modules outside the Studio, and which ones
FEMM_SIDE = {"offers.py", "geometry.py"}
VERSION_ONLY = {"__init__.py", "app.py"}            # ``femm_agent.__version__`` (and --mcp's lazy server import)


def imports(path: Path) -> list[str]:
    """Dotted name of every module an import in ``path`` reaches, including lazy ones; relative imports
    are resolved, and ``from pkg import a, b`` gives ``pkg``, ``pkg.a`` and ``pkg.b`` (``a`` may be a
    submodule or a name inside ``pkg``; ``from . import x`` gives only ``pkg.x``)."""
    here = list(path.relative_to(SRC.parents[1]).with_suffix("").parts)
    pkg = here[:-1]                    # the package a relative import starts from (also for __init__.py)
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[: len(pkg) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            if node.module is not None:
                out.append(mod)
            out += [f"{mod}.{a.name}" for a in node.names]   # a submodule, or a name inside ``mod``
    return out


def modules(sub: str = "") -> list[Path]:
    return sorted((SRC / sub).rglob("*.py")) if sub else sorted(SRC.rglob("*.py"))


def test_the_tree_is_found():
    assert len(modules("protocol")) >= 4 and len(modules("backends")) >= 10


def test_protocol_is_pure():
    allowed_std = {"__future__", "dataclasses", "json", "math", "os", "pathlib", "re", "struct", "typing"}
    for p in modules("protocol"):
        for full in imports(p):
            if full.startswith("femm_agent"):
                assert full.startswith("femm_agent.studio.protocol"), (p.name, full)
            else:
                assert full.split(".")[0] in allowed_std | {"numpy"}, (p.name, full)


def test_backends_import_no_http_code():
    http = ("femm_agent.studio.server", "femm_agent.studio.app", "http")
    for p in modules("backends"):
        for full in imports(p):
            assert not full.startswith(http), (p, full)
            assert full != "femm_agent.studio", (p, full)               # the package init is the CLI
            assert full.split(".")[0] not in ("socketserver", "urllib", "webbrowser"), (p, full)


def test_nothing_in_the_studio_imports_mcp():
    for p in modules():
        for full in imports(p):
            assert full.split(".")[0] != "mcp", (p, full)
            if full == "femm_agent.server":
                assert p.name == "__init__.py" and p.parent == SRC, p       # --mcp only, imported lazily


def test_only_the_femm5_backend_and_the_femm_side_modules_reach_femm_agent():
    for p in modules():
        rel = p.relative_to(SRC)
        for full in imports(p):
            if not full.startswith("femm_agent") or full.startswith("femm_agent.studio"):
                continue
            if rel.as_posix() == "backends/base.py" and full.startswith("femm_agent.compare"):
                continue
            if "femm5" in rel.parts or (len(rel.parts) == 1 and rel.name in FEMM_SIDE):
                continue
            assert len(rel.parts) == 1 and rel.name in VERSION_ONLY and full in ("femm_agent", "femm_agent.__version__", "femm_agent.server", "femm_agent.server.main"), \
                (str(rel), full)


def test_the_shared_comparison_core_is_pure():
    """``backends/base.py`` may import it because it brings nothing of FEMM along."""
    got = imports(SRC.parent / "compare.py")
    assert got and {full.split(".")[0] for full in got} <= {"__future__", "math", "typing"}


def test_the_checks_see_a_violation():
    """The import walker finds lazy imports and resolves relative ones (else the tests above pass vacuously)."""
    got = set(imports(SRC / "backends" / "femm5" / "backend.py"))
    assert {"femm_agent", "femm_agent.templates", "femm_agent.studio.protocol.schema", "femm_agent.studio.backends.base",
            "femm_agent.studio.offers", "femm_agent.studio.geometry"} <= got
    assert "femm_agent.server" in imports(SRC / "__init__.py")
    assert "femm_agent.femfile" in imports(SRC / "geometry.py")
