"""Autopilot worker failure injection at its MCP-client boundary."""

import asyncio
import base64
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server import gui
from delphi_mcp_server.gui import AutopilotAdapter, decode_result
from delphi_mcp_server.server import DelphiMCPServer


def response(text="{}"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)], isError=False
    )


def test_image_and_non_json_outputs_are_retained(tmp_path):
    payload = b"PNG fixture bytes"
    reply = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="plain output"),
            SimpleNamespace(type="image", data=base64.b64encode(payload)),
            SimpleNamespace(type="resource_link"),
        ],
        isError=False,
    )
    result = decode_result(reply, tmp_path)
    assert result["success"] and result["response"]["text"] == "plain output"
    assert (tmp_path / result["response"]["images"][0]).read_bytes() == payload
    assert decode_result(response("[]"), tmp_path)["response"] == {"content": [[]]}
    assert decode_result(response('{"result":[]}'), tmp_path)["success"]


@pytest.fixture
def session_boundary(monkeypatch):
    session = SimpleNamespace(
        initialize=AsyncMock(),
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])),
        call_tool=AsyncMock(return_value=response()),
    )
    exit_error = []

    @asynccontextmanager
    async def streams(*args):
        yield (None, None)

    @asynccontextmanager
    async def client(*args):
        yield session
        if exit_error:
            raise exit_error[0]

    monkeypatch.setattr(gui, "stdio_client", streams)
    monkeypatch.setattr(gui, "ClientSession", client)
    return session, exit_error


@pytest.mark.asyncio
async def test_worker_request_failure_allows_next_request_and_skips_cancelled_results(
    session_boundary,
):
    session, _ = session_boundary
    adapter = AutopilotAdapter(None)
    ready = asyncio.get_running_loop().create_future()
    session.call_tool.side_effect = [
        RuntimeError("request failure"),
        response(),
        response(),
        RuntimeError("cancelled failure"),
    ]
    pending = [asyncio.get_running_loop().create_future() for _ in range(4)]
    pending[2].cancel()
    pending[3].cancel()
    for future in pending:
        await adapter.queue.put(("click", {"pid": 123}, future))
    await adapter.queue.put(None)
    task = asyncio.create_task(adapter._worker(ready))
    await ready
    with pytest.raises(RuntimeError, match="request failure"):
        await pending[0]
    assert (await pending[1])["success"]
    await task
    assert session.call_tool.await_count == 4 and adapter.queue.empty()


@pytest.mark.asyncio
@pytest.mark.parametrize("startup", [True, False])
async def test_worker_disconnect_rejects_queued_actions_without_replay(
    session_boundary, startup
):
    session, exit_error = session_boundary
    adapter = AutopilotAdapter(None)
    ready = asyncio.get_running_loop().create_future()
    pending = asyncio.get_running_loop().create_future()
    cancelled = asyncio.get_running_loop().create_future()
    cancelled.cancel()
    if startup:
        session.initialize.side_effect = RuntimeError("startup failure")
    else:
        exit_error.append(RuntimeError("shutdown failure"))
        await adapter.queue.put(None)
    await adapter.queue.put(("click", {}, pending))
    await adapter.queue.put(("click", {}, cancelled))
    await adapter.queue.put(None)
    with pytest.raises(RuntimeError, match="failure"):
        await adapter._worker(ready)
    if startup:
        with pytest.raises(RuntimeError, match="startup failure"):
            await ready
    else:
        assert ready.result()
    with pytest.raises(RuntimeError, match="do not replay"):
        await pending
    assert adapter.queue.empty()
    session.call_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_backend_and_failed_worker_are_cleaned_up(tmp_path):
    adapter = AutopilotAdapter(None, tmp_path / "missing.exe")
    await adapter.close()
    assert adapter.task is None and adapter.queue.empty()
    with pytest.raises(FileNotFoundError):
        await adapter.start()
    assert adapter.task is None

    async def fail():
        raise RuntimeError("worker already failed")

    adapter.task = asyncio.create_task(fail())
    await adapter.close()
    assert adapter.task is None


@pytest.mark.asyncio
async def test_gui_argument_guards_and_live_debugger_other_process():
    debugger = SimpleNamespace(
        ide_pid=77,
        rpc=SimpleNamespace(writer=True),
        call=AsyncMock(return_value={"process_id": 999, "state": "running"}),
    )
    adapter = AutopilotAdapter(debugger)
    adapter.start = AsyncMock()
    adapter.tools = {"click": {}}
    with pytest.raises(ValueError, match="Unknown"):
        await adapter.call("invented", {"pid": 123})
    with pytest.raises(ValueError, match="explicit"):
        await adapter.call("click", {})

    async def respond():
        _, arguments, future = await adapter.queue.get()
        assert arguments == {"pid": 123}
        future.set_result({"success": True})

    task = asyncio.create_task(respond())
    assert (await adapter.call("click", {"pid": 123}))["success"]
    await task
    debugger.call.assert_awaited_once_with("debug/status")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pid,steps",
    [
        (0, [{"tool": "click"}]),
        (1, [{}]),
        (1, [{"tool": "click", "arguments": []}]),
        (1, [{"tool": "click", "expect": []}]),
    ],
)
async def test_scenario_invalid_steps_never_start_backend(pid, steps):
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock()
    with pytest.raises(ValueError):
        await adapter.scenario(pid, steps)
    adapter.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_assertion_path_and_mutated_pid_stop_dependent_steps():
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock(return_value={"success": True, "response": {}})
    result = await adapter.scenario(
        123,
        [{"tool": "get_text", "expect": {"result.text": "ready"}}, {"tool": "click"}],
    )
    assert result["executed"] == 1 and result["steps"][0]["assertion"]["actual"] == {
        "missing": "result.text"
    }
    steps = [{"tool": "click"}, {"tool": "click", "arguments": {"pid": 123}}]

    async def first_call(*args):
        steps[1]["arguments"]["pid"] = 999
        return {"success": True, "response": {}}

    adapter.call = AsyncMock(side_effect=first_call)
    with pytest.raises(ValueError, match="selected pid"):
        await adapter.scenario(123, steps)
    adapter.call.assert_awaited_once()


@pytest.mark.asyncio
async def test_successful_scenario_checks_all_assertions_and_finishes_all_steps():
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock(
        return_value={
            "success": True,
            "response": {"result": {"text": "Ready", "enabled": True}},
        }
    )
    result = await adapter.scenario(
        123,
        [
            {
                "tool": "get_text",
                "expect": {"result.text": "Ready", "result.enabled": True},
            },
            {"tool": "click"},
        ],
    )
    assert (
        result["success"]
        and result["passed"] == result["executed"] == result["total"] == 2
    )
    assert adapter.call.await_count == 2


@pytest.mark.asyncio
async def test_public_backend_schema_lookup_and_unknown_tool():
    server = DelphiMCPServer()
    server.gui.start = AsyncMock()
    server.gui.tools = {"click": {"name": "click", "inputSchema": {}}}
    info = (await server.mcp.call_tool("gui_backend_info", {}))[1]
    assert info["tools"] == ["click"] and info["executable"] == str(
        server.gui.executable
    )
    assert (await server.mcp.call_tool("gui_backend_info", {"tool": "click"}))[1][
        "name"
    ] == "click"
    with pytest.raises(ToolError, match="Unknown tool"):
        await server.mcp.call_tool("gui_backend_info", {"tool": "invented"})
