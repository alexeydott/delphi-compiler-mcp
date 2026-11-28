import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from delphi_mcp_server.gui import AutopilotAdapter, decode_result


@pytest.mark.parametrize(
    "body,error,expected",
    [
        ('{"ok":true,"result":{"text":"42"}}', False, True),
        ('{"ok":false,"error":{"code":-32004,"data":{"started":true}}}', False, False),
        ('{"ok":true,"result":{"stoppedReason":"disabled"}}', False, False),
        ('{"ok":true,"result":{"matched":false}}', False, False),
        ('{"ok":true}', True, False),
    ],
)
def test_nested_gui_failure_is_not_transport_success(tmp_path, body, error, expected):
    response = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=body)], isError=error
    )
    assert decode_result(response, tmp_path)["success"] is expected


@pytest.mark.asyncio
async def test_scenario_stops_before_dependent_action_after_mismatch():
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock(
        return_value={"success": True, "response": {"result": {"text": "wrong"}}}
    )
    result = await adapter.scenario(
        123,
        [
            {"tool": "get_text", "expect": {"result.text": "expected"}},
            {"tool": "click"},
        ],
    )
    assert not result["success"] and result["passed"] == 0 and result["executed"] == 1
    assert result["steps"][0]["assertion"]["actual"] == "wrong"
    adapter.call.assert_awaited_once()


@pytest.mark.asyncio
async def test_scenario_reports_partial_evidence_on_backend_disconnect():
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock(
        side_effect=[{"success": True, "response": {}}, RuntimeError("connection lost")]
    )
    result = await adapter.scenario(
        123, [{"tool": "click"}, {"tool": "get_text"}, {"tool": "click"}]
    )
    assert result["passed"] == 1 and result["executed"] == 2 and not result["success"]
    assert adapter.call.await_count == 2


@pytest.mark.asyncio
async def test_cross_pid_scenario_rejected_before_any_action():
    adapter = AutopilotAdapter(None)
    adapter.call = AsyncMock()
    with pytest.raises(ValueError):
        await adapter.scenario(
            123, [{"tool": "click"}, {"tool": "click", "arguments": {"pid": 999}}]
        )
    adapter.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_debugger_stop_prevents_gui_request(monkeypatch):
    debugger = SimpleNamespace(
        rpc=SimpleNamespace(writer=True),
        call=AsyncMock(return_value={"process_id": 123, "state": "stopped"}),
    )
    adapter = AutopilotAdapter(debugger)
    adapter.start = AsyncMock()
    adapter.tools = {"click": {}}
    with pytest.raises(RuntimeError, match="Continue"):
        await adapter.call("click", {"pid": 123})
    assert adapter.queue.empty()


@pytest.mark.asyncio
async def test_real_autopilot_backend_handshake_and_schema():
    adapter = AutopilotAdapter(SimpleNamespace(rpc=SimpleNamespace(writer=None)))
    try:
        await asyncio.gather(adapter.start(), adapter.start())
        assert "click" in adapter.tools and "attach" in adapter.tools
        schema = adapter.tools["wait_for"]["inputSchema"]
        assert "expectedtext" in schema["properties"]
        result = await adapter.call("attach", {})
        assert result["success"] and "targets" in result["response"]
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_ide_ui_does_not_query_debugger_during_its_own_shutdown():
    debugger = SimpleNamespace(
        ide_pid=123,
        rpc=SimpleNamespace(writer=True),
        call=AsyncMock(side_effect=AssertionError("IDE is shutting down")),
    )
    adapter = AutopilotAdapter(debugger)
    adapter.start = AsyncMock()
    adapter.tools = {"list_tree": {}}

    # A synthetic worker answers the request; the guard must not ask the dying
    # debugger for status when the GUI target is that IDE itself.
    async def worker():
        _, _, future = await adapter.queue.get()
        future.set_result({"success": True, "response": {}})

    task = asyncio.create_task(worker())
    result = await adapter.call("list_tree", {"pid": 123})
    await task
    assert result["success"]
    debugger.call.assert_not_awaited()
