"""Real stdio MCP + IDE debugger acceptance test; uses only the fixture EXEs."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from delphi_mcp_server.debugger import BridgeError, DebuggerBridge, JsonRpcClient
from delphi_mcp_server.toolchain import Toolchain


async def main(ide_pid, bridge_dir=None, platforms=("Win32", "Win64")):
    root = Path(__file__).resolve().parents[1]
    source = root / "tests/fixtures/DebugTarget.dpr"
    lines = source.read_text().splitlines()

    def line(marker):
        return next(i for i, s in enumerate(lines, 1) if marker in s)

    results = []
    server_args = [
        "-m",
        "delphi_mcp_server.main",
        "--delphi-path",
        str(Toolchain().root),
    ]
    if bridge_dir:
        server_args += ["--bridge-dir", bridge_dir]
    if os.environ.get("DELPHI_MCP_TEST_COVERAGE"):
        server_args = ["-m", "coverage", "run", "--parallel-mode", *server_args]
    async with stdio_client(
        StdioServerParameters(
            command=sys.executable,
            args=server_args,
        )
    ) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            tools = await client.list_tools()
            print("MCP tools:", len(tools.tools), flush=True)

            async def call(name, **args):
                response = await client.call_tool(name, args)
                if response.isError:
                    raise AssertionError(f"{name}: {response.content}")
                value = response.structuredContent
                if value is None:
                    value = json.loads(response.content[0].text)
                print(name, json.dumps(value, ensure_ascii=True), flush=True)
                results.append({"tool": name, "arguments": args, "result": value})
                return value

            await call("debug_connect", ide_pid=ide_pid)
            discovery = DebuggerBridge(
                Toolchain().root, Path(bridge_dir) if bridge_dir else None
            )
            endpoint = next(e for e in discovery.endpoints() if e["pid"] == ide_pid)

            async def native_error(method, params, expected):
                rpc = JsonRpcClient()
                try:
                    await rpc.connect(endpoint)
                    try:
                        await rpc.call(method, params)
                    except BridgeError as error:
                        assert expected in str(error), (method, str(error))
                        results.append(
                            {
                                "native_error": method,
                                "expected": expected,
                                "observed": str(error),
                            }
                        )
                    else:
                        raise AssertionError(
                            "Native plugin accepted invalid request: " + method
                        )
                finally:
                    await rpc.close()

            for method in ("continue", "pause", "threads", "stepOver"):
                await native_error("debug/" + method, {}, "No active debuggee")
            await native_error("debug/attach", {"process_id": 0}, "Invalid process ID")
            await native_error(
                "debug/attach",
                {"process_id": os.getpid()},
                "Prepare the matching project",
            )
            await native_error(
                "debug/launch",
                {"project": str(source.parent / "Missing.dproj")},
                "Project not found",
            )
            await native_error("debug/unknown", {}, "Unknown method")
            await native_error("debug/pollEvents", {"max_items": 0}, "max_items")
            assert (await call("debug_status"))["state"] == "no_process"
            for platform in platforms:
                await call(
                    "debug_prepare_project",
                    project=str(source.with_suffix(".dproj")),
                    platform=platform,
                )
                await call(
                    "debug_set_breakpoint", file=str(source), line=line("BREAK_CALL")
                )
                await call(
                    "debug_launch",
                    project=str(source.with_suffix(".dproj")),
                    platform=platform,
                )
                stop = await call("debug_wait_for_stop", timeout=15)
                assert stop["state"] == "stopped", stop
                assert stop["thread"]["line"] == line("BREAK_CALL"), stop
                before = await call("debug_list_breakpoints")
                await native_error("debug/pause", {}, "must be running")
                await native_error(
                    "debug/launch",
                    {"project": str(source.with_suffix(".dproj"))},
                    "already active",
                )
                await native_error(
                    "debug/stackTrace", {"thread_id": 4294967295}, "Thread not found"
                )
                await native_error("debug/stackTrace", {"max_frames": 0}, "max_frames")
                await native_error(
                    "debug/evaluate", {"expression": ""}, "Invalid expression"
                )
                await native_error(
                    "debug/evaluationResult",
                    {"evaluation_id": -1},
                    "expired or unknown",
                )
                await native_error(
                    "debug/removeBreakpoint",
                    {"file": str(source), "line": 1000000},
                    "Breakpoint not found",
                )
                assert await call("debug_list_breakpoints") == before
                assert (await call("debug_status"))["state"] == "stopped"
                value = await call("debug_evaluate", expression="Value")
                while value["status"] == "pending":
                    await asyncio.sleep(0.1)
                    value = await call(
                        "debug_evaluation_result", evaluation_id=value["evaluation_id"]
                    )
                assert value["success"] and value["value"] == "40", value
                await call("debug_threads")
                stack = await call("debug_stack_trace")
                assert stack["frames"], stack
                await call("debug_step_into")
                await call("debug_wait_for_stop")
                await call("debug_step_over")
                await call("debug_wait_for_stop")
                await call("debug_step_out")
                await call("debug_wait_for_stop")
                await call(
                    "debug_set_breakpoint", file=str(source), line=line("BREAK_AFTER")
                )
                await call("debug_continue")
                stop = await call("debug_wait_for_stop")
                assert stop["thread"]["line"] == line("BREAK_AFTER"), stop
                value = await call("debug_evaluate", expression="Value")
                while value["status"] == "pending":
                    await asyncio.sleep(0.1)
                    value = await call(
                        "debug_evaluation_result", evaluation_id=value["evaluation_id"]
                    )
                assert value["success"] and value["value"] == "42", value
                await call("debug_list_breakpoints")
                await call(
                    "debug_remove_breakpoint", file=str(source), line=line("BREAK_CALL")
                )
                await call(
                    "debug_remove_breakpoint",
                    file=str(source),
                    line=line("BREAK_AFTER"),
                )
                await call("debug_continue")
                stop = await call("debug_wait_for_stop")
                assert stop["state"] in ("no_process", "terminated"), stop
                await call("debug_poll_events", max_items=500)
            await call("debug_disconnect")
            await call("debug_connect", ide_pid=ide_pid)
            for platform in platforms:
                await call(
                    "debug_prepare_project",
                    project=str(source.with_suffix(".dproj")),
                    platform=platform,
                )
                await call(
                    "debug_set_breakpoint",
                    file=str(source),
                    line=line("BREAK_AFTER"),
                    condition="Value = 42",
                )
                await call(
                    "debug_launch",
                    project=str(source.with_suffix(".dproj")),
                    platform=platform,
                    args=["--wait"],
                )
                stop = await call("debug_wait_for_stop")
                assert stop["state"] == "stopped" and stop["thread"]["line"] == line(
                    "BREAK_AFTER"
                ), stop
                bad = await call(
                    "debug_evaluate", expression="MissingVariableForMcpTest"
                )
                assert bad["status"] == "complete" and not bad["success"], bad
                deferred = await call(
                    "debug_evaluate",
                    expression="AddValues(10, 20)",
                    allow_side_effects=True,
                )
                for _ in range(100):
                    if deferred["status"] != "pending":
                        break
                    await asyncio.sleep(0.05)
                    deferred = await call(
                        "debug_evaluation_result",
                        evaluation_id=deferred["evaluation_id"],
                    )
                assert (
                    deferred["status"] == "complete"
                    and deferred["success"]
                    and deferred["value"] == "30"
                ), deferred
                await call(
                    "debug_remove_breakpoint",
                    file=str(source),
                    line=line("BREAK_AFTER"),
                )
                await call("debug_continue")
                running = await call("debug_wait_for_stop", timeout=0.3)
                assert not running["matched"] and running["state"] == "running", running
                pause = await call("debug_pause")
                assert pause["accepted"], pause
                paused = await call("debug_wait_for_stop")
                assert paused["state"] == "stopped" and not paused["pause_pending"], (
                    paused
                )
                await call("debug_continue")
                await asyncio.sleep(0.1)
                await call("debug_pause")
                paused = await call("debug_wait_for_stop")
                assert paused["state"] == "stopped" and not paused["pause_pending"], (
                    paused
                )
                await call("debug_stop")
                stopped = await call("debug_wait_for_stop")
                assert stopped["state"] == "no_process", stopped
                exe = source.parent / ".mcp-build" / platform / "Debug/DebugTarget.exe"
                target = subprocess.Popen(
                    [str(exe), "--wait"], creationflags=subprocess.CREATE_NO_WINDOW
                )
                try:
                    await asyncio.sleep(0.2)
                    await call("debug_attach", process_id=target.pid)
                    attached = await call("debug_wait_for_stop")
                    assert (
                        attached["state"] == "stopped"
                        and attached["process_id"] == target.pid
                    ), attached
                    await call("debug_stop")
                    await call("debug_wait_for_stop")
                    assert target.poll() is None, (
                        "detach_on_reset killed attached process"
                    )
                    await call("debug_attach", process_id=target.pid)
                    await call("debug_wait_for_stop")
                    await call("debug_detach")
                    await call("debug_wait_for_stop")
                    assert target.poll() is None, "explicit detach killed process"
                finally:
                    if target.poll() is None:
                        target.terminate()
                    target.wait(timeout=10)
                await call("debug_poll_events", max_items=500)
            if "Win64" in platforms:
                for mode in ("--busy", "--hang"):
                    await call(
                        "debug_launch",
                        project=str(source.with_suffix(".dproj")),
                        platform="Win64",
                        args=[mode],
                    )
                    for _ in range(100):
                        running = await call("debug_status")
                        if running["state"] == "running":
                            break
                        await asyncio.sleep(0.1)
                    assert running["state"] == "running", running
                    baseline = running["address_breakpoint_count"]
                    threads = await call("debug_threads")
                    assert all(
                        t["file"] == "" and t["line"] == 0
                        for t in threads["threads"]
                        if t["state"] != "tsStopped"
                    ), threads
                    for _ in range(3):
                        await call("debug_pause")
                        paused = await call("debug_wait_for_stop")
                        assert (
                            paused["state"] == "stopped" and not paused["pause_pending"]
                        ), paused
                        assert paused["address_breakpoint_count"] == baseline, paused
                        await call("debug_continue")
                        await asyncio.sleep(0.1)
                    await call("debug_stop")
                    await call("debug_wait_for_stop")
                await call(
                    "debug_launch",
                    project=str(source.with_suffix(".dproj")),
                    platform="Win64",
                    args=["--hang"],
                )
                # Launch is asynchronous. Do not test a missing pause helper
                # until the new debuggee actually exists and is running.
                for _ in range(100):
                    running = await call("debug_status")
                    if running["state"] == "running":
                        break
                    await asyncio.sleep(0.1)
                assert running["state"] == "running", running
                helper = Path(running["win64_pause_helper"])
                assert helper.resolve().is_relative_to(
                    root / "tests/artifacts/ide-package"
                )
                temporarily_missing = helper.with_suffix(".exe.missing-test")
                helper.rename(temporarily_missing)
                try:
                    denied = await client.call_tool("debug_pause", {})
                    assert denied.isError and "helper is missing" in str(
                        denied.content
                    ), denied
                    unchanged = await call("debug_status")
                    assert (
                        unchanged["state"] == "running"
                        and not unchanged["pause_pending"]
                    ), unchanged
                    assert (
                        unchanged["address_breakpoint_count"]
                        == running["address_breakpoint_count"]
                    )
                finally:
                    temporarily_missing.rename(helper)
                await call("debug_pause")
                paused = await call("debug_wait_for_stop")
                assert paused["state"] == "stopped" and not paused["pause_pending"], (
                    paused
                )
                await call("debug_stop")
                await call("debug_wait_for_stop")
            await call("debug_disconnect")
    output = root / "tests/artifacts/live-debug.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ide-pid", required=True, type=int)
    parser.add_argument("--bridge-dir")
    parser.add_argument("--platform", choices=["Win32", "Win64"], action="append")
    args = parser.parse_args()
    asyncio.run(
        main(args.ide_pid, args.bridge_dir, args.platform or ("Win32", "Win64"))
    )
