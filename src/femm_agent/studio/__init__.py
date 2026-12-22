"""FEMM Studio: an optional local web GUI for people (the agents use the MCP server).

``python -m femm_agent --studio [--port N] [--no-browser] [--backend femm5|mock] [--work-dir DIR]`` or
``femm-studio`` starts a standard-library HTTP server on 127.0.0.1, prints the address (with the
per-launch token) and opens it in the browser. The page walks a workflow ribbon (Model, Geometry,
Setup, Calculation, Field, Output Data, Graphs, Report): pick a template, edit its parameters
(validated as you type), see the geometry, run the solve, health check and the offered calculations
with live progress, then probe the field, read the Output Data sheets and the graphs with their
health verdicts. The solver sits behind a backend (``backends/``): ``femm5`` (default) drives FEMM 5,
``mock`` is synthetic (no solver, made-up physics) for demos and offline tests. See docs/studio.md.
"""
from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8765
MAX_PORT = 65535
DEFAULT_BACKEND = "femm5"


def _parser() -> argparse.ArgumentParser:
    from .backends import REGISTRY

    ap = argparse.ArgumentParser(prog="femm-studio", description="FEMM Studio: local web GUI for the FEMM Agent Suite "
                                 "(binds 127.0.0.1 only).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT,
                    help=f"port on 127.0.0.1 (default {DEFAULT_PORT}; the next free one is used if it is taken; 0 = any)")
    ap.add_argument("--no-browser", action="store_true", help="print the address but do not open a browser")
    ap.add_argument("--backend", choices=list(REGISTRY), default=DEFAULT_BACKEND,
                    help=f"solver backend (default {DEFAULT_BACKEND}: FEMM 5; 'mock' is synthetic: no solver, "
                         "made-up physics, for demos and tests)")
    ap.add_argument("--work-dir", default=None,
                    help="folder for job outputs (default $FEMM_AGENT_WORK/studio or ~/femm-agent-work/studio)")
    ap.add_argument("--verbose", action="store_true", help="log every HTTP request")
    ap.add_argument("--mcp", action="store_true",
                    help="run the MCP stdio server instead (the same as femm-mcp, with its --profile full|compact; for `uvx femm-studio --mcp`)")
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if "--mcp" in argv:
        # MCP stdio server only: no web server, no browser, nothing on stdout before the handshake.
        # it takes exactly the femm-mcp options (--profile full|compact) and refuses the Studio ones
        rest = [a for a in argv if a != "--mcp"]
        ok = (rest == [] or (len(rest) == 2 and rest[0] == "--profile" and not rest[1].startswith("-"))
              or (len(rest) == 1 and rest[0].startswith("--profile=")))
        if not ok:
            _parser().error("--mcp runs the MCP server and takes only the femm-mcp options (--profile full|compact)")
        from ..server import main as server_main

        server_main(rest)
        return 0

    args = _parser().parse_args(argv)
    if not 0 <= args.port <= MAX_PORT:
        _parser().error(f"--port {args.port} is outside 0 .. {MAX_PORT}")

    from .app import Studio
    from .backends import make_backend
    from .server import make_server

    work = Path(args.work_dir) if args.work_dir else Path(
        os.environ.get("FEMM_AGENT_WORK", Path.home() / "femm-agent-work")) / "studio"
    studio = Studio(work, backend=make_backend(args.backend))
    server = None
    ports = [args.port] if args.port == 0 else list(range(args.port, min(args.port + 20, MAX_PORT + 1))) + [0]
    for p in ports:
        try:
            server = make_server(studio, p, quiet=not args.verbose)
            break
        except OSError:
            continue
    if server is None:
        print("femm-studio: no free port on 127.0.0.1", file=sys.stderr)
        studio.shutdown()
        return 1
    print(f"FEMM Studio {_version()} ({studio.backend.label}) at {server.url}")
    print(f"  outputs: {studio.work_dir}")
    if not studio.backend_available():
        print(f"  {studio.backend.label} is not available: the page loads and validates, preview/run show the "
              "diagnosis (python -m femm_agent --doctor).")
    print("  Ctrl+C to stop.", flush=True)
    launcher = None
    if not args.no_browser:
        try:
            launcher = open_browser(server.url)
        except Exception:
            pass
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        studio.shutdown()
        if launcher is not None:
            launcher.remove()
    return 0


class Launcher:
    """A private HTML file that sends the browser to the tokenised address, so the token never appears
    on a command line (``webbrowser.open(url)`` runs ``xdg-open <url>`` / ``open <url>``, whose
    arguments other local users can read on Linux and macOS). The file is created by
    ``tempfile.mkstemp`` (mode 0600 on POSIX: readable by the user only; on Windows it inherits the
    user's temp-folder permissions) and removed ``keep_s`` seconds later, or at shutdown."""

    def __init__(self, url: str, keep_s: float = 60.0):
        import tempfile
        import threading

        fd, name = tempfile.mkstemp(prefix="femm-studio-", suffix=".html")
        self.path = Path(name)
        page = ('<!doctype html><meta charset="utf-8"><title>FEMM Studio</title>'
                f'<meta http-equiv="refresh" content="0;url={_html_attr(url)}">'
                f'<script>location.replace({_js_str(url)})</script>'
                '<p>Opening FEMM Studio&hellip;</p>')
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(page)
        self._timer = threading.Timer(keep_s, self.remove)
        self._timer.daemon = True
        self._timer.start()

    @property
    def uri(self) -> str:
        return self.path.resolve().as_uri()

    def remove(self) -> None:
        self._timer.cancel()
        try:
            self.path.unlink()
        except OSError:
            pass


def _html_attr(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _js_str(s: str) -> str:
    import json

    return json.dumps(s).replace("<", "\\u003c").replace(">", "\\u003e")


def open_browser(url: str, keep_s: float = 60.0, opener=None) -> Launcher:
    """Open ``url`` (which carries the token) through a private launcher file; returns the launcher."""
    launcher = Launcher(url, keep_s)
    (opener or webbrowser.open)(launcher.uri)
    return launcher


def _version() -> str:
    from .. import __version__

    return __version__


def cli() -> None:
    sys.exit(main())
