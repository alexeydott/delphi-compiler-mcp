"""Real ToolsAPI memory-write/condition/pointer tests in an explicitly owned IDE."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer


async def main(args):
    repo = Path(__file__).resolve().parents[1]
    source = repo / "tests/fixtures/DebugTarget.dpr"
    project = source.with_suffix(".dproj")
    marker = next(
        i
        for i, line in enumerate(source.read_text().splitlines(), 1)
        if "WATCH_INITIAL" in line
    )
    server = DelphiMCPServer(bridge_dir=Path(args.bridge_dir))
    rows = []

    async def call(name, **parameters):
        result = (await server.mcp.call_tool(name, parameters))[1]
        print(name, json.dumps(result), flush=True)
        return result

    async def value(expression):
        result = await call("debug_evaluate", expression=expression)
        while result.get("status") == "pending":
            await asyncio.sleep(0.05)
            result = await call(
                "debug_evaluation_result", evaluation_id=result["evaluation_id"]
            )
        assert result["success"], result
        return result

    async def stopped():
        result = await call("debug_wait_for_stop", timeout=15)
        assert result["matched"] and result["state"] == "stopped", result
        return result

    async def refused(method, parameters, message):
        try:
            await server.debugger.call(method, parameters)
        except Exception as error:
            assert message in str(error), (method, str(error))
            rows.append({"refusal": method, "expected": message})
        else:
            raise AssertionError("Native request unexpectedly accepted: " + method)

    try:
        await call("debug_connect", ide_pid=args.ide_pid)
        opened = await call("debug_open_unit", file=str(source), line=marker)
        assert opened["backend"] == "ToolsAPI" and opened["line"] == marker
        await refused(
            "debug/setDataBreakpoint", {"address": "0x1000"}, "No active debuggee"
        )
        for platform in ("Win32", "Win64"):
            build = await call(
                "compile", project=str(project), platform=platform, config="Debug"
            )
            assert build["success"], build
            await call("debug_prepare_project", project=str(project), platform=platform)
            await call("debug_set_breakpoint", file=str(source), line=marker)
            await call(
                "debug_launch",
                project=str(project),
                platform=platform,
                args=["--watch"],
            )
            await stopped()
            baseline = (await call("debug_status"))["address_breakpoint_count"]
            await refused(
                "debug/openUnit",
                {"file": str(repo / "tests/fixtures/lsp/Main.dpr"), "line": 1},
                "Refusing to replace",
            )
            await refused(
                "debug/openUnit", {"file": str(project), "line": 1}, "Only Pascal"
            )
            await refused(
                "debug/openUnit", {"file": str(source), "line": 0}, "positive line"
            )
            datum = await value("WatchValue")
            address = "0x" + datum["address"]
            assert datum["size"] == 4 and datum["value"] == "0"
            heap = await value("WatchHeap^")
            heap_address = int(heap["address"], 16)
            if platform == "Win64":
                assert heap_address == 0x200000000, heap
            slots = []
            for offset in range(4):
                slot = await call(
                    "debug_set_data_breakpoint",
                    address=hex(heap_address + offset * 4),
                    enabled=offset != 0,
                    pass_count=2,
                )
                assert slot["enabled"] == (offset != 0)
                if slot["enabled"]:
                    assert slot["valid"]
                slots.append(slot)
            await refused(
                "debug/setDataBreakpoint",
                {"address": hex(heap_address + 16)},
                "slots are exhausted",
            )
            for slot in slots:
                await call("debug_remove_data_breakpoint", id=slot["id"])
            for parameters, message in [
                ({"address": "bad"}, "0x-prefixed"),
                ({"address": "0x0"}, "Invalid memory address"),
                ({"address": "0xnothex"}, "Invalid memory address"),
                ({"address": "0x1001", "size": 4}, "naturally aligned"),
                ({"address": address, "size": 3}, "naturally aligned"),
                ({"address": "0x1", "size": 1}, "not readable"),
                ({"address": address, "access": "read"}, "Only write"),
                ({"address": address, "pass_count": -1}, "nonnegative"),
                ({"address": address, "condition": "x" * 8193}, "too long"),
            ]:
                await refused("debug/setDataBreakpoint", parameters, message)
            await refused(
                "debug/removeDataBreakpoint", {"id": "not-owned"}, "not found"
            )
            if platform == "Win32":
                await refused(
                    "debug/setDataBreakpoint",
                    {"address": hex(int(address, 16) & ~7), "size": 8},
                    "Win32",
                )
                await refused(
                    "debug/setDataBreakpoint",
                    {"address": "0x100000000", "size": 4},
                    "Win32",
                )
            bp = await call("debug_set_data_breakpoint", address=address, size=4)
            assert bp["valid"] and bp["enabled"], bp
            await refused(
                "debug/setDataBreakpoint",
                {"address": address},
                "existing data breakpoint",
            )
            assert (await call("debug_list_data_breakpoints"))["breakpoints"] == [bp]
            await call("debug_continue")
            await stopped()
            assert (await value("WatchValue"))["value"] == "10"
            await call("debug_continue")
            await stopped()
            assert (await value("WatchValue"))["value"] == "11"
            await call("debug_continue")
            await stopped()
            next_value = (await value("WatchValue"))["value"]
            assert next_value in ("11", "12"), next_value
            same_write_stops = next_value == "11"
            await call("debug_remove_data_breakpoint", id=bp["id"])
            await call("debug_stop")
            await call("debug_wait_for_stop")
            assert (await call("debug_list_data_breakpoints"))["breakpoints"] == []
            # Fresh process: false writes must be skipped and only value=12 stops.
            await call(
                "debug_launch",
                project=str(project),
                platform=platform,
                args=["--watch"],
            )
            await stopped()
            address = "0x" + (await value("WatchValue"))["address"]
            conditional = await call(
                "debug_set_data_breakpoint", address=address, condition="WatchValue=12"
            )
            assert conditional["valid"]
            await call("debug_continue")
            await stopped()
            assert (await value("WatchValue"))["value"] == "12"
            await call("debug_remove_data_breakpoint", id=conditional["id"])
            pointer = await value("WatchPointer")
            pointer_bp = await call(
                "debug_set_data_breakpoint",
                address="0x" + pointer["address"],
                size=pointer["size"],
            )
            assert pointer_bp["valid"] and pointer["size"] == (
                4 if platform == "Win32" else 8
            )
            await call("debug_continue")
            await stopped()
            assert (await value("NativeUInt(WatchPointer)"))["value"] == "0"
            await call("debug_remove_data_breakpoint", id=pointer_bp["id"])
            if platform == "Win64":
                wide = await value("WatchWide")
                wide_bp = await call(
                    "debug_set_data_breakpoint", address="0x" + wide["address"], size=8
                )
                assert wide_bp["valid"]
                await call("debug_continue")
                await stopped()
                assert (await value("WatchWide"))["value"] == "1234605616436508552"
                await call("debug_remove_data_breakpoint", id=wide_bp["id"])
                heap = await value("WatchHeap^")
                heap_bp = await call(
                    "debug_set_data_breakpoint", address="0x" + heap["address"]
                )
                assert heap_bp["valid"] and int(heap["address"], 16) == 0x200000000
                await call("debug_continue")
                await stopped()
                assert (await value("WatchHeap^"))["value"] == "77"
                # Lifecycle cleanup removes a still-owned point.
            await call("debug_stop")
            await call("debug_wait_for_stop")
            assert (await call("debug_list_data_breakpoints"))["breakpoints"] == []
            assert (await call("debug_status"))["address_breakpoint_count"] == baseline
            # Natural exit, without reset/stop, must expire an owned watchpoint.
            await call(
                "debug_launch",
                project=str(project),
                platform=platform,
                args=["--watch"],
            )
            await stopped()
            address = "0x" + (await value("WatchValue"))["address"]
            await call(
                "debug_set_data_breakpoint", address=address, condition="WatchValue=999"
            )
            await call("debug_continue")
            terminal = await call("debug_wait_for_stop", timeout=15)
            assert terminal["state"] == "no_process", terminal
            assert (await call("debug_list_data_breakpoints"))["breakpoints"] == []
            assert (await call("debug_status"))["address_breakpoint_count"] == baseline
            await call("debug_remove_breakpoint", file=str(source), line=marker)
            rows.append(
                {
                    "platform": platform,
                    "success": True,
                    "same_value_write_stops": same_write_stops,
                    "build_log": build["log"],
                }
            )
    finally:
        if server.debugger.ide_pid == args.ide_pid:
            status = await call("debug_status")
            if status["state"] not in ("no_process", "terminated"):
                await call("debug_stop")
                await call("debug_wait_for_stop")
            if any(
                bp["line"] == marker and Path(bp["file"]) == source
                for bp in (await call("debug_list_breakpoints"))["breakpoints"]
            ):
                await call("debug_remove_breakpoint", file=str(source), line=marker)
        await server.debugger.close()
    report = repo / "tests/artifacts/data-breakpoints.json"
    report.write_text(
        json.dumps(
            {
                "success": True,
                "ide_pid": args.ide_pid,
                "delphi_root": str(server.toolchain.root),
                "config": "Debug",
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "plugin_source_sha256": hashlib.sha256(
                    (repo / "rad_plugin/Mcp.Debugger.pas").read_bytes()
                ).hexdigest(),
                "scenarios": rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ide-pid", type=int, required=True)
    parser.add_argument("--bridge-dir", required=True)
    asyncio.run(main(parser.parse_args()))
