"""The `femm` MCP server: builds the server, the tool context, and registers every tool group."""
from __future__ import annotations

import importlib
import logging
import sys
import traceback
from typing import Any, Callable

try:  # mcp >= 2: FastMCP was renamed MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]

from .catalog import data_dir
from .sessions import SessionManager
from .tools._common import ToolContext

CORE_GROUPS = ["session", "document", "geometry", "properties", "materials", "mesh_solve", "postproc",
               "scripting", "docs"]
ENGINEERING_GROUPS = ["experiments", "health", "report"]

INSTRUCTIONS = (
    "Drive FEMM 5 (2D finite elements: magnetics, electrostatics, heat flow, current flow). "
    "If your client did not load the femm skills, call femm_guide first. "
    "Loop: 1 femm_status; 2 femm_new_document / femm_open; 3 geometry (femm_problem_define, femm_draw_*); "
    "4 femm_material_load, femm_add_block_label, femm_add_boundary, femm_add_circuit; 5 femm_solve; "
    "6 femm_health_check; 7 femm_point_values / femm_block_integral / femm_circuit_results / femm_experiment_* "
    "-> femm_report. Rules: ok:false is a stop sign - read error.hint and act on it before anything else; "
    "no number is reported before femm_health_check (or an experiment's health_summary) has run on it, and "
    "every FAIL / CHECK and every femm_report doubt is passed on. Lengths are in the problem units, angles "
    "in degrees. femm_call reaches any FEMM command; femm_api_search finds them; femm_doctor diagnoses the "
    "install."
)

log = logging.getLogger("femm_agent")


class _Registrar:
    """Wraps the MCP server so each `@mcp.tool()` is also recorded (name -> function, group)."""

    def __init__(self, server: Any, registry: dict[str, Callable[..., Any]], group: str, groups: dict[str, list[str]]):
        self._server = server
        self._registry = registry
        self._group = group
        self._groups = groups

    def tool(self, *args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        deco = self._server.tool(*args, **kwargs)

        def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            name = kwargs.get("name") or (args[0] if args and isinstance(args[0], str) else fn.__name__)
            self._registry[name] = fn
            self._groups.setdefault(self._group, []).append(name)
            return deco(fn)
        return wrap

    def __getattr__(self, item: str) -> Any:
        return getattr(self._server, item)


def _make_server() -> Any:
    """The MCP server with serverInfo.version = femm_agent.__version__ in the initialize handshake.
    mcp >= 2 (MCPServer) takes ``version=``; mcp 1.x FastMCP has no such parameter (not tested here: the
    dev environment has mcp 2), so there the version is set on its low-level server (``_mcp_server``,
    whose ``version`` the handshake reports) when that attribute exists, else left empty."""
    from . import __version__

    try:
        return _Server("femm", instructions=INSTRUCTIONS, version=__version__)
    except TypeError:          # mcp 1.x FastMCP: no version parameter
        server = _Server("femm", instructions=INSTRUCTIONS)
        low = getattr(server, "_mcp_server", None)
        if low is not None and hasattr(low, "version"):
            low.version = __version__
        return server


def build_server(sessions: SessionManager | None = None, include_engineering: bool = True) -> tuple[Any, ToolContext]:
    """Create the server and context and register every available tool group.
    Engineering groups are optional: a missing or broken module is logged and skipped."""
    mcp = _make_server()
    ctx =ToolContext(sessions=sessions or SessionManager(), repo_data=data_dir())
    registry: dict[str, Callable[..., Any]] = {}
    groups: dict[str, list[str]] = {}
    skipped: dict[str, str] = {}
    ctx.extras["tools"] = registry
    ctx.extras["groups"] = groups
    ctx.extras["skipped_groups"] = skipped
    for g in CORE_GROUPS + (ENGINEERING_GROUPS if include_engineering else []):
        try:
            mod = importlib.import_module(f".tools.{g}", __package__)
        except ModuleNotFoundError as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"not installed: {e}"
            continue
        except Exception as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"import failed: {type(e).__name__}: {e}"
            log.warning("tool group %s failed to import:\n%s", g, traceback.format_exc())
            continue
        reg = getattr(mod, "register", None)
        if reg is None:
            skipped[g] = "no register(mcp, ctx)"
            continue
        try:
            reg(_Registrar(mcp, registry, g, groups), ctx)
        except Exception as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"register failed: {type(e).__name__}: {e}"
            log.warning("tool group %s failed to register:\n%s", g, traceback.format_exc())
    return mcp, ctx


def main() -> None:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    mcp, ctx = build_server()
    try:
        mcp.run()
    finally:
        ctx.sessions.close_all()


if __name__ == "__main__":
    main()
