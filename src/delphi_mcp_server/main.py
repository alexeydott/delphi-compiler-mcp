"""Main entry point for the Delphi MCP Server."""

import argparse
import sys
from pathlib import Path

from . import __version__
from .server import DelphiMCPServer


def main() -> None:
    """Main entry point for the CLI."""
    parser = argparse.ArgumentParser(
        description="Delphi builds and ToolsAPI debugger MCP server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                    # Start server with stdio transport
  %(prog)s --port 8080        # Start server with HTTP transport on port 8080
  %(prog)s --version          # Show version information
        """,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="Transport protocol to use (default: stdio)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for HTTP transport (default: 8080)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host for HTTP transport (default: localhost)",
    )
    parser.add_argument(
        "--delphi-path",
        type=Path,
        help="Path to Delphi installation (overrides DELPHI_PATH env var)",
    )
    parser.add_argument(
        "--bridge-dir",
        type=Path,
        help="Discovery directory (overrides DELPHI_MCP_BRIDGE_DIR and shared registry setting)",
    )
    parser.add_argument(
        "--eurekalog-path", type=Path, help="EurekaLog root (overrides EUREKALOG_PATH)"
    )
    parser.add_argument(
        "--dpt-exe",
        type=Path,
        help="WDDelphiTools DPT executable (overrides DELPHI_DPT_EXE)",
    )
    parser.add_argument(
        "--rsm-exe",
        type=Path,
        help="RsmDesk reader CLI inspector (overrides DELPHI_RSM_INSPECTOR_EXE)",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        help="Path to log file (default: current directory/last_build.log)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )

    parser.add_argument(
        "--autopilot-exe",
        type=Path,
        help="Existing Autopilot MCP executable (overrides AUTOPILOT_MCP_EXE)",
    )
    parser.add_argument(
        "--lsp-exe",
        type=Path,
        help="Native DelphiLSP executable (overrides DELPHI_LSP_EXE)",
    )
    parser.add_argument(
        "--lookup-home",
        type=Path,
        help="delphi-lookup installation (overrides DELPHI_LOOKUP_HOME)",
    )
    parser.add_argument(
        "--lookup-database",
        type=Path,
        help="Read-only shared lookup library DB (overrides DELPHI_LOOKUP_DATABASE)",
    )
    args = parser.parse_args()

    try:
        server = DelphiMCPServer(
            delphi_path=args.delphi_path,
            log_file=args.log_file,
            debug=args.debug,
            bridge_dir=args.bridge_dir,
            eurekalog_path=args.eurekalog_path,
            autopilot_exe=args.autopilot_exe,
            lsp_exe=args.lsp_exe,
            lookup_home=args.lookup_home,
            lookup_database=args.lookup_database,
            dpt_exe=args.dpt_exe,
            rsm_exe=args.rsm_exe,
        )

        if args.transport == "stdio":
            server.run_stdio()
        else:
            server.run_http(host=args.host, port=args.port)

    except KeyboardInterrupt:
        print("\nServer stopped by user", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        print(f"Error starting server: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
