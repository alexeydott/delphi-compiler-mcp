"""Public tools map validated inputs to the authenticated debugger boundary."""

import subprocess
import sys
from unittest.mock import AsyncMock

import pytest

from delphi_mcp_server.server import DelphiMCPServer


@pytest.mark.asyncio
async def test_valid_debugger_tools_preserve_arguments_and_event_cursor(tmp_path):
    source = tmp_path / "Probe.pas"
    source.touch()
    project = tmp_path / "Probe.dproj"
    project.touch()
    server = DelphiMCPServer()
    bridge = server.debugger
    bridge.call = AsyncMock(return_value={"accepted": True})
    bridge.connect = AsyncMock(return_value={"pid": 123, "state": "no_process"})

    async def call(name, **args):
        return (await server.mcp.call_tool(name, args))[1]

    assert (await call("debug_connect", ide_pid=123))["pid"] == 123
    bridge.connect.assert_awaited_once_with(123)
    bridge.ide_pid = 123
    cases = [
        (
            "debug_open_unit",
            {"file": str(source), "line": 7},
            "openUnit",
            {"file": str(source), "line": 7},
        ),
        (
            "debug_prepare_project",
            {"project": str(project)},
            "prepareProject",
            {"project": str(project), "platform": "Win32", "config": "Debug"},
        ),
        (
            "debug_launch",
            {"project": str(project), "args": ["--label", "some value"]},
            "launch",
            {
                "project": str(project),
                "platform": "Win32",
                "config": "Debug",
                "arguments": '--label "some value"',
            },
        ),
        (
            "debug_attach",
            {"process_id": 123, "detach_on_reset": False},
            "attach",
            {"process_id": 123, "detach_on_reset": False},
        ),
        (
            "debug_set_breakpoint",
            {"file": str(source), "line": 7, "condition": "Value=1", "pass_count": 2},
            "setBreakpoint",
            {
                "file": str(source),
                "line": 7,
                "condition": "Value=1",
                "pass_count": 2,
                "enabled": True,
            },
        ),
        (
            "debug_remove_breakpoint",
            {"file": str(source), "line": 7},
            "removeBreakpoint",
            {"file": str(source), "line": 7},
        ),
        (
            "debug_set_data_breakpoint",
            {
                "address": "0X1234567800000000",
                "size": 8,
                "condition": "Value=12",
                "pass_count": 2,
            },
            "setDataBreakpoint",
            {
                "address": "0x1234567800000000",
                "size": 8,
                "condition": "Value=12",
                "pass_count": 2,
                "enabled": True,
            },
        ),
        (
            "debug_remove_data_breakpoint",
            {"id": "owned-id"},
            "removeDataBreakpoint",
            {"id": "owned-id"},
        ),
        (
            "debug_stack_trace",
            {"thread_id": 55, "max_frames": 3},
            "stackTrace",
            {"thread_id": 55, "max_frames": 3},
        ),
        (
            "debug_evaluate",
            {"expression": "Object.Field", "thread_id": 55},
            "evaluate",
            {
                "expression": "Object.Field",
                "thread_id": 55,
                "allow_side_effects": False,
            },
        ),
        (
            "debug_evaluation_result",
            {"evaluation_id": 17},
            "evaluationResult",
            {"evaluation_id": 17},
        ),
    ]
    for name, arguments, method, expected in cases:
        assert (await call(name, **arguments))["accepted"]
        bridge.call.assert_awaited_with("debug/" + method, expected)
    for name, method in [
        ("debug_status", "status"),
        ("debug_continue", "continue"),
        ("debug_pause", "pause"),
        ("debug_stop", "stop"),
        ("debug_detach", "detach"),
        ("debug_step_into", "stepInto"),
        ("debug_step_over", "stepOver"),
        ("debug_step_out", "stepOut"),
        ("debug_threads", "threads"),
        ("debug_list_breakpoints", "listBreakpoints"),
        ("debug_list_data_breakpoints", "listDataBreakpoints"),
    ]:
        await call(name)
        bridge.call.assert_awaited_with("debug/" + method)
    bridge.call.return_value = {"events": [], "cursor": 9}
    await call("debug_poll_events", max_items=3)
    bridge.call.assert_awaited_with("debug/pollEvents", {"after": 0, "max_items": 3})
    await call("debug_poll_events", max_items=3)
    bridge.call.assert_awaited_with("debug/pollEvents", {"after": 9, "max_items": 3})
    bridge.call.side_effect = [{"state": "running"}, {"state": "fault"}]
    result = await call("debug_wait_for_stop", timeout=1, poll_interval=0.05)
    assert result == {"matched": True, "state": "fault"}
    bridge.call.side_effect = [{"state": "starting"}, {"state": "attach_failed"}]
    result = await call("debug_wait_for_stop", timeout=1, poll_interval=0.05)
    assert result == {"matched": True, "state": "attach_failed"}
    bridge.call.side_effect = None
    bridge.call.return_value = {"state": "running"}
    result = await call("debug_wait_for_stop", timeout=0.05, poll_interval=0.05)
    assert result == {"matched": False, "state": "running"}


@pytest.mark.asyncio
async def test_lifespan_failure_still_closes_owned_sessions():
    server = DelphiMCPServer()
    for backend in (server.lsp, server.gui, server.debugger):
        backend.close = AsyncMock()
    with pytest.raises(RuntimeError, match="session sentinel"):
        async with server.mcp.settings.lifespan(server.mcp):
            raise RuntimeError("session sentinel")
    for backend in (server.lsp, server.gui, server.debugger):
        backend.close.assert_awaited_once()


def test_actual_cli_module_entry_point_reports_version():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--parallel-mode",
            "-m",
            "delphi_mcp_server.main",
            "--version",
        ],
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0 and b"2.2.0" in result.stdout


@pytest.mark.asyncio
async def test_public_gui_call_preserves_native_arguments():
    server = DelphiMCPServer()
    server.gui.call = AsyncMock(
        return_value={"success": True, "response": {"result": {"text": "Ready"}}}
    )
    _, result = await server.mcp.call_tool(
        "gui_call",
        {"tool": "get_text", "arguments": {"pid": 123, "path": "Main.Label"}},
    )
    assert result["response"]["result"]["text"] == "Ready"
    server.gui.call.assert_awaited_once_with(
        "get_text", {"pid": 123, "path": "Main.Label"}
    )
