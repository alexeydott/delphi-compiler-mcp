"""Live MCP source resolution and object-field checks in a fresh owned IDE."""

import argparse
import asyncio
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from delphi_mcp_server.toolchain import installed_configuration


async def main(args):
    root = Path(__file__).resolve().parents[1]
    project = root / "tests/fixtures/SourcePathTarget.dproj"
    source = project.parent / "objects/ObjectProbe.pas"
    stop_line = next(
        i
        for i, s in enumerate(source.read_text().splitlines(), 1)
        if "OBJECT_STOP" in s
    )
    profile = installed_configuration()
    results = []
    parameters = StdioServerParameters(
        command=profile.get("python_executable", sys.executable),
        args=[
            "-m",
            "delphi_mcp_server.main",
            *profile["arguments"],
            "--bridge-dir",
            args.bridge_dir,
        ],
    )
    async with stdio_client(parameters) as streams:
        async with ClientSession(
            *streams, read_timeout_seconds=timedelta(seconds=120)
        ) as client:
            await client.initialize()

            async def call(name, **arguments):
                response = await client.call_tool(name, arguments)
                assert not response.isError, response
                value = response.structuredContent
                results.append({"tool": name, "arguments": arguments, "result": value})
                print(name, json.dumps(value), flush=True)
                return value

            await call("debug_connect", ide_pid=args.ide_pid)
            active_breakpoint = False
            try:
                for platform in ("Win32", "Win64"):
                    built = await call(
                        "compile", project=str(project), platform=platform, rebuild=True
                    )
                    assert built["success"], built
                    executable = (
                        project.parent
                        / ".mcp-build"
                        / platform
                        / "Debug/SourcePathTarget.exe"
                    )
                    assert executable.with_suffix(".rsm").stat().st_size > 0
                    prepared = await call(
                        "debug_prepare_project", project=str(project), platform=platform
                    )
                    paths = prepared["debug_source_paths"]
                    assert not paths["unresolved"], paths
                    assert str(source.parent) in paths["directories"], paths
                    await call("debug_set_breakpoint", file=str(source), line=stop_line)
                    active_breakpoint = True
                    target = None
                    if args.attach:
                        target = subprocess.Popen(
                            [str(executable), "--wait"],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                        )
                        await call(
                            "debug_attach", process_id=target.pid, detach_on_reset=False
                        )
                        initial = await call("debug_wait_for_stop", timeout=20)
                        assert initial["state"] == "stopped", initial
                        await call("debug_continue")
                    else:
                        await call(
                            "debug_launch", project=str(project), platform=platform
                        )
                    stopped = await call("debug_wait_for_stop", timeout=20)
                    assert (
                        stopped["state"] == "stopped"
                        and stopped["thread"]["line"] == stop_line
                    ), stopped
                    for expression in ("FValue", "LocalValue"):
                        value = await call("debug_evaluate", expression=expression)
                        assert value["success"] and value["value"] == "41", value
                    await call(
                        "debug_remove_breakpoint", file=str(source), line=stop_line
                    )
                    active_breakpoint = False
                    await call("debug_continue")
                    ended = await call("debug_wait_for_stop", timeout=20)
                    assert ended["state"] in ("no_process", "terminated"), ended
                    if target:
                        output, _ = target.communicate(timeout=10)
                        assert target.returncode == 0 and output.strip() == b"83", (
                            output
                        )
            finally:
                status = await call("debug_status")
                if status["state"] not in ("no_process", "terminated"):
                    await call("debug_stop")
                if active_breakpoint:
                    await call("debug_remove_breakpoint", file=str(source), line=stop_line)
                await call("debug_disconnect")
    mode = "attach" if args.attach else "launch"
    (root / f"tests/artifacts/source-path-{mode}-results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ide-pid", required=True, type=int)
    parser.add_argument("--bridge-dir", required=True)
    parser.add_argument("--attach", action="store_true")
    asyncio.run(main(parser.parse_args()))
