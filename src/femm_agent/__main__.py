"""`python -m femm_agent [--doctor [--json] | --version | --studio [studio options]]`; no flag runs the
MCP server (stdio). --studio starts FEMM Studio, the local web page (femm_agent.studio; options
--port N, --no-browser, --work-dir DIR, --verbose).

--doctor and --version work even when the server module cannot be imported (missing or broken
`mcp`), because doctor.py imports nothing beyond the standard library and the suite's pure modules.
"""
import sys


def main() -> None:
    argv = sys.argv[1:]
    if "--version" in argv:
        from . import __version__
        print(f"femm-agent-suite {__version__}")
        sys.exit(0)
    if "--doctor" in argv:
        from . import doctor
        sys.exit(doctor.cli(as_json="--json" in argv))
    if "--studio" in argv:
        from .studio import main as studio_main
        sys.exit(studio_main([a for a in argv if a != "--studio"]))
    from .server import main as server_main
    server_main()


if __name__ == "__main__":
    main()
