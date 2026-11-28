"""Protocol refusal, cancellation and discovery recovery without replay."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server.debugger import BridgeError, DebuggerBridge, JsonRpcClient
from delphi_mcp_server.server import DelphiMCPServer


@pytest.mark.asyncio
async def test_remote_bridge_refused_before_network_connection():
    rpc = JsonRpcClient()
    with pytest.raises(BridgeError, match="127.0.0.1"):
        await rpc.connect({"host": "192.0.2.1"})
    with pytest.raises(BridgeError, match="Connect"):
        await rpc.call("mutate")
    assert rpc.writer is None


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [b"invalid\n", b'{"id":999,"result":{}}\n'])
async def test_malformed_response_closes_socket_without_replay(response):
    requests = []
    finished = asyncio.Event()

    async def peer(reader, writer):
        requests.append(await reader.readline())
        writer.write(response)
        await writer.drain()
        await reader.read()
        writer.close()
        await writer.wait_closed()
        finished.set()

    server = await asyncio.start_server(peer, "127.0.0.1", 0)
    rpc = JsonRpcClient()
    try:
        rpc.reader, rpc.writer = await asyncio.open_connection(
            "127.0.0.1", server.sockets[0].getsockname()[1]
        )
        with pytest.raises(BridgeError, match="outcome may be unknown"):
            await rpc.call("mutate")
        assert rpc.writer is None and len(requests) == 1
        await asyncio.wait_for(finished.wait(), 2)
    finally:
        await rpc.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_cancel_inflight_rpc_invalidates_connection_and_tolerates_close_error():
    sent = asyncio.Event()
    reader = AsyncMock()

    async def pending():
        sent.set()
        await asyncio.Event().wait()

    reader.readline.side_effect = pending
    writer = AsyncMock()
    writer.write = lambda _: None
    writer.close = lambda: None
    writer.wait_closed.side_effect = OSError("socket already closed")
    rpc = JsonRpcClient()
    rpc.reader, rpc.writer = reader, writer
    task = asyncio.create_task(rpc.call("mutate"))
    await sent.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert rpc.writer is None and rpc.reader is None
    writer.drain.assert_awaited_once()


@pytest.mark.asyncio
async def test_discovery_skips_corrupt_stale_and_identity_mismatch(
    tmp_path, monkeypatch
):
    bridge = DebuggerBridge(Path.cwd(), tmp_path)
    for name, data in [("bad", "invalid"), ("array", "[]"), ("missing", "{}")]:
        (tmp_path / (name + ".json")).write_text(data)
    endpoint = {
        "protocol": 1,
        "pid": 17,
        "delphi_root": str(Path.cwd()),
        "host": "127.0.0.1",
        "port": 1,
        "token": "not-published",
    }
    (tmp_path / "stale.json").write_text(json.dumps(endpoint))
    with pytest.raises(BridgeError, match="found"):
        await bridge.connect()
    connect = AsyncMock()
    monkeypatch.setattr(JsonRpcClient, "connect", connect)
    monkeypatch.setattr(
        JsonRpcClient,
        "call",
        AsyncMock(return_value={"pid": 17, "delphi_root": str(tmp_path)}),
    )
    with pytest.raises(BridgeError, match="found"):
        await bridge.connect()
    assert bridge.ide_pid is None


@pytest.mark.asyncio
async def test_public_discovery_and_rejected_launches_preserve_connection(tmp_path):
    server = DelphiMCPServer(bridge_dir=tmp_path)
    bridge = server.debugger
    bridge.call = AsyncMock(return_value={"accepted": True})

    async def call(name, **args):
        return (await server.mcp.call_tool(name, args))[1]

    endpoint = {
        "delphi_root": str(server.toolchain.root),
        "protocol": 1,
        "pid": 123,
        "token": "secret",
    }
    (tmp_path / "123.json").write_text(json.dumps(endpoint))
    info = await call("debug_discovery_info")
    assert info["directory"] == str(tmp_path)
    entries = await call("debug_list_ides")
    assert entries["result"] == [{k: v for k, v in endpoint.items() if k != "token"}]
    project = tmp_path / "Valid.dproj"
    project.touch()
    for tool, args in [
        ("debug_prepare_project", {"project": "missing.dproj"}),
        ("debug_launch", {"project": str(project), "platform": "Linux"}),
    ]:
        with pytest.raises(ToolError):
            await call(tool, **args)
    bridge.call.assert_not_awaited()
    changed = await call("debug_set_bridge_directory", directory=str(tmp_path / "new"))
    assert changed["disconnected"] and bridge.discovery_dir == tmp_path / "new"
    assert (await call("debug_disconnect"))["disconnected"]
