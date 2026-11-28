"""Verify the installed stdio command and optionally an explicitly selected test IDE."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from delphi_mcp_server import __version__
from delphi_mcp_server.toolchain import Toolchain


async def main(args):
    args.delphi_path = str(
        Toolchain(Path(args.delphi_path) if args.delphi_path else None).root
    )
    command = StdioServerParameters(
        command=sys.executable,
        args=["-m", "delphi_mcp_server.main", "--delphi-path", args.delphi_path],
    )
    async with stdio_client(command) as streams, ClientSession(*streams) as client:
        initialized = await client.initialize()
        assert initialized.serverInfo.version == __version__, initialized
        tools = await client.list_tools()

        async def call(name, **arguments):
            response = await client.call_tool(name, arguments)
            assert not response.isError, response
            return response.structuredContent

        info = await call("toolchain_info")
        default = await call("debug_discovery_info")
        if args.ide_pid:
            if args.bridge_dir:
                await call("debug_set_bridge_directory", directory=args.bridge_dir)
            await call("debug_list_ides")
            status = await call("debug_connect", ide_pid=args.ide_pid)
            assert status["state"] == "no_process", status
            await call("debug_disconnect")
            await call("debug_set_bridge_directory", directory=default["directory"])
        report = {
            "server": initialized.serverInfo.model_dump(),
            "tools": len(tools.tools),
            "delphi_root": info["delphi_root"],
            "discovery": default["directory"],
            "live_ide_pid": args.ide_pid,
        }
        output = Path("tests/artifacts/installation-validation.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delphi-path", default=None)
    parser.add_argument("--bridge-dir")
    parser.add_argument("--ide-pid", type=int)
    asyncio.run(main(parser.parse_args()))
