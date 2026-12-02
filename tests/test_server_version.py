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
