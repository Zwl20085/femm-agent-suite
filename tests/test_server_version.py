"""The MCP initialize handshake reports serverInfo.version = femm_agent.__version__."""
from femm_agent import __version__, server
from femm_agent.sessions import SessionManager


def _lowlevel(mcp):
    return getattr(mcp, "_lowlevel_server", None) or getattr(mcp, "_mcp_server")


def test_handshake_version_is_the_package_version(tmp_path):
    mcp, _ctx = server.build_server(SessionManager(install=None, default_work_dir=tmp_path))
    opts = _lowlevel(mcp).create_initialization_options()     # what the initialize reply is built from
    assert opts.server_version == __version__ and opts.server_name == "femm"


def test_fastmcp_1x_fallback_sets_the_lowlevel_version(monkeypatch):
    """mcp 1.x FastMCP has no version parameter: the low-level server's version is set instead."""

    class Low:
        version = None

    class FastMCP1:
        def __init__(self, name, instructions=None):
            self._mcp_server = Low()

    monkeypatch.setattr(server, "_Server", FastMCP1)
    s = server._make_server()
    assert s._mcp_server.version == __version__


def test_a_refusal_reaches_an_mcp_1x_client_as_the_same_envelope(monkeypatch):
    """The 1.x low-level server before 1.19 cannot take a CallToolResult from the handler; it turns an
    exception into ``isError`` with the exception's text (checked over stdio on 1.10.0, 1.13.1, 1.14.0,
    1.18.0 and 1.30.0)."""
    import json
    import sys
    import types

    import pytest

    class ToolError(Exception):
        pass

    for name in ("mcp.server.fastmcp", "mcp.server.fastmcp.exceptions"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules["mcp.server.fastmcp.exceptions"].ToolError = ToolError
    monkeypatch.setattr(server, "MCP_1X", True)
    env = {"ok": False, "error": {"message": "m", "hint": "h"}}
    with pytest.raises(ToolError) as e:
        server._error_result(env)
    assert json.loads(str(e.value)) == env


def test_the_registered_wrapper_carries_evaluated_annotations():
    """mcp 1.10 - 1.20 read a tool's annotations without evaluating them in the tool's own module."""
    import inspect

    from femm_agent.tools import _common

    def fn(a: _common.Any, b: "int | None" = None) -> dict:
        return {}
    sig = inspect.signature(server._protocol_safe(fn))
    assert list(sig.parameters) == ["a", "b"]
    assert not any(isinstance(p.annotation, str) for p in sig.parameters.values())
