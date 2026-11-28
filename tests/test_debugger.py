import asyncio
import json
from pathlib import Path

import pytest

from delphi_mcp_server.debugger import BridgeError, DebuggerBridge, JsonRpcClient


@pytest.fixture
async def fake_bridge():
    calls = []
    writers = []

    async def handle(reader, writer):
        writers.append(writer)
        authed = False
        try:
            while line := await reader.readline():
                msg = json.loads(line)
                method = msg["method"]
                calls.append(method)
                reply = {"jsonrpc": "2.0", "id": msg["id"]}
                if method == "auth/handshake":
                    authed = msg["params"]["token"] == "test-token"
                    if authed:
                        reply["result"] = {"authenticated": True}
                    else:
                        reply["error"] = {"code": 401, "message": "Unauthorized"}
                elif method == "hang":
                    continue
                elif method == "disconnect":
                    break
                elif authed:
                    reply["result"] = {
                        "state": "stopped",
                        "pid": 123,
                        "delphi_root": str(Path.cwd()),
                    }
                writer.write((json.dumps(reply) + "\n").encode())
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    yield (
        {
            "host": "127.0.0.1",
            "port": server.sockets[0].getsockname()[1],
            "token": "test-token",
            "protocol": 1,
            "pid": 123,
            "delphi_root": str(Path.cwd()),
        },
        calls,
    )
    server.close()
    await server.wait_closed()
    for writer in writers:
        writer.close()


@pytest.mark.asyncio
async def test_auth_failure_closes_connection(fake_bridge):
    endpoint, _ = fake_bridge
    rpc = JsonRpcClient()
    with pytest.raises(BridgeError, match="Unauthorized"):
        await rpc.connect({**endpoint, "token": "wrong"})
    assert rpc.writer is None


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["hang", "disconnect"])
async def test_failure_does_not_replay_mutation(fake_bridge, method):
    endpoint, calls = fake_bridge
    rpc = JsonRpcClient()
    await rpc.connect(endpoint)
    with pytest.raises(BridgeError, match="unknown"):
        await rpc.call(method, timeout=0.05)
    assert calls.count(method) == 1
    assert rpc.writer is None


@pytest.mark.asyncio
async def test_parallel_calls_are_serialized(fake_bridge):
    endpoint, _ = fake_bridge
    rpc = JsonRpcClient()
    await rpc.connect(endpoint)
    results = await asyncio.gather(*(rpc.call("debug/status") for _ in range(10)))
    assert all(r["pid"] == 123 for r in results)
    await rpc.close()


@pytest.mark.asyncio
async def test_wrong_version_is_not_discovered(fake_bridge, tmp_path):
    endpoint, calls = fake_bridge
    (tmp_path / "123.json").write_text(json.dumps(endpoint))
    b = DebuggerBridge(Path("other-version"), tmp_path)
    with pytest.raises(BridgeError, match="found"):
        await b.connect()
    assert calls == []


@pytest.mark.asyncio
async def test_identity_verified_after_handshake(fake_bridge, tmp_path):
    endpoint, _ = fake_bridge
    (tmp_path / "123.json").write_text(json.dumps({**endpoint, "pid": 999}))
    b = DebuggerBridge(Path.cwd(), tmp_path)
    with pytest.raises(BridgeError, match="found"):
        await b.connect()
    assert b.rpc.writer is None


@pytest.mark.asyncio
async def test_connect_and_reconnect(fake_bridge, tmp_path):
    endpoint, _ = fake_bridge
    (tmp_path / "123.json").write_text(json.dumps(endpoint))
    b = DebuggerBridge(Path.cwd(), tmp_path)
    assert (await b.connect(123))["pid"] == 123
    await b.rpc.close()
    assert (await b.call("debug/status"))["state"] == "stopped"
    assert (await b.call("debug/status"))["pid"] == 123
    await b.close()
