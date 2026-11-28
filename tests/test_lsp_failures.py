"""Protocol edge cases use a real framed stdio peer; session failures inject I/O."""

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from delphi_mcp_server.lsp import LspBridge, LspClient, LspError, source_text
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain


@pytest.fixture
async def peer():
    client = LspClient()
    await client.start(
        [sys.executable, "-u", str(Path(__file__).parent / "fixtures/fake_lsp.py")],
        Path.cwd(),
        dict(os.environ),
    )
    try:
        yield client
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_late_error_and_cancelled_replies_do_not_poison_next_request(peer):
    with pytest.raises(TimeoutError):
        await peer.request("late", timeout=0.02)
    assert await peer.request("echo", {"value": 42}) == {"value": 42}
    with pytest.raises(LspError, match="unknown method sentinel"):
        await peer.request("error")
    cancelled = asyncio.get_running_loop().create_future()
    cancelled.cancel()
    peer.pending[456] = cancelled
    await peer.request("cancelled_response")
    peer.pending.pop(456)
    assert not peer.pending
    await peer.request("log")
    for _ in range(100):
        if peer.stderr:
            break
        await asyncio.sleep(0.01)
    assert "stderr sentinel" in "".join(peer.stderr)
    assert peer.notifications[-1]["params"]["message"] == "notification sentinel"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,expected",
    [
        (
            "workspace/applyEdit",
            {"applied": False, "failureReason": "Read-only navigation bridge"},
        ),
        ("unknown/request", None),
    ],
)
async def test_server_edit_and_unknown_requests_are_answered_without_writing(
    peer, method, expected, tmp_path
):
    source = tmp_path / "Protected.pas"
    source.write_text("original source", encoding="utf-8")
    edit = {
        "edit": {
            "changes": {
                source.as_uri(): [
                    {
                        "range": {
                            "start": {"line": 0, "character": 0},
                            "end": {"line": 0, "character": 8},
                        },
                        "newText": "REPLACED",
                    }
                ]
            }
        }
    }
    assert (
        await peer.request("server_request", {"request": method, "requestParams": edit})
        == expected
    )
    assert source.read_text() == "original source"
    assert await peer.request("echo", {"reusable": True}) == {"reusable": True}


@pytest.mark.asyncio
async def test_stubborn_owned_lsp_process_is_killed_on_close(peer):
    await peer.request("ignore_shutdown")
    child = peer.process
    await peer.close()
    assert child.returncode is not None and peer.process is None


@pytest.mark.asyncio
async def test_disconnected_and_already_exited_sessions_are_safe():
    client = LspClient()
    with pytest.raises(LspError, match="disconnected"):
        await client.request("echo")
    assert not client.pending
    client.process = SimpleNamespace(returncode=0)
    await client.close()
    assert client.process is None


def test_source_bom_and_legacy_encoding(tmp_path):
    file = tmp_path / "Unit.pas"
    file.write_bytes("unit Тест;".encode("utf-16"))
    assert source_text(file) == "unit Тест;"
    file.write_bytes(b"unit Legacy; // \xff")
    assert source_text(file).startswith("unit Legacy;")


@pytest.mark.asyncio
async def test_invalid_workspaces_backends_databases_and_native_settings(tmp_path):
    bridge = LspBridge(Toolchain())
    for action in [
        bridge.index(tmp_path / "missing"),
        bridge.connect(tmp_path / "missing"),
        bridge.connect(tmp_path, "lookup"),
        bridge.connect(tmp_path),
    ]:
        with pytest.raises(ValueError):
            await action
    foreign = LspBridge(Toolchain(), executable=tmp_path / "OtherLSP.exe")
    with pytest.raises(ValueError, match="selected Delphi"):
        await foreign.connect(tmp_path)
    settings = tmp_path / "settings.json"
    for data, message in [
        ({}, "settings object"),
        ({"settings": {}}, "compiler DLL"),
        ({"settings": {"dllname": "missing.dll"}}, "compiler DLL"),
        ({"settings": {"dllname": "../../foreign.dll"}}, "compiler DLL"),
    ]:
        settings.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=message):
            await bridge.connect(tmp_path, settings_file=settings)
    assert bridge.rpc.process is None


@pytest.mark.asyncio
async def test_failed_initialize_closes_owned_lsp_and_discards_session(
    tmp_path, monkeypatch
):
    settings = tmp_path / "settings.json"
    settings.write_text('{"settings":{"dllname":"dcc32290.dll"}}')
    start, close = AsyncMock(), AsyncMock()
    monkeypatch.setattr(LspClient, "start", start)
    monkeypatch.setattr(
        LspClient, "request", AsyncMock(side_effect=LspError("initialize failed"))
    )
    monkeypatch.setattr(LspClient, "close", close)
    bridge = LspBridge(Toolchain())
    with pytest.raises(LspError, match="initialize failed"):
        await bridge.connect(tmp_path, settings_file=settings)
    assert (
        bridge.workspace is None and bridge.documents == {} and close.await_count == 2
    )


@pytest.mark.asyncio
async def test_document_sync_unchanged_buffers_and_native_references(tmp_path):
    file = tmp_path / "Unit.pas"
    file.write_text("unit Unit; // 😀", encoding="utf-8")
    server = DelphiMCPServer()
    bridge = server.lsp
    with pytest.raises(LspError, match="lsp_connect"):
        await bridge.open(file)
    bridge.workspace, bridge.backend = tmp_path, "delphi"
    bridge.capabilities = {
        "textDocumentSync": {"change": 1},
        "referencesProvider": True,
    }
    bridge.rpc.notify = AsyncMock()
    bridge.rpc.request = AsyncMock(return_value=[])
    first = await bridge.open(file)
    assert await bridge.open(file) is first
    assert first["version"] == 1 and bridge.rpc.notify.await_count == 1
    _, result = await server.mcp.call_tool(
        "lsp_references", {"file": str(file), "line": 0, "character": 5}
    )
    assert result["semantics"] == "backend_references" and result["result"] == []
    assert bridge.rpc.request.await_args.args[1]["context"] == {
        "includeDeclaration": True
    }
    bridge.capabilities = {}
    bridge.documents.clear()
    assert (await bridge.open(file, file.read_text(encoding="utf-8")))["version"] == 1
    assert (await server.mcp.call_tool("lsp_diagnostics", {}))[1]["diagnostics"] == {}


@pytest.mark.asyncio
async def test_reader_failure_leaves_already_cancelled_request_cancelled(peer):
    cancelled = asyncio.get_running_loop().create_future()
    cancelled.cancel()
    peer.pending[456] = cancelled
    await peer.close()
    assert cancelled.cancelled()
    peer.pending.clear()


@pytest.mark.asyncio
async def test_updated_lookup_syncs_unsaved_buffers_without_disk_writes(tmp_path):
    file = tmp_path / "Unit.pas"
    file.write_text("unit Unit;", encoding="utf-8")
    bridge = LspBridge(Toolchain())
    bridge.workspace, bridge.backend = tmp_path, "lookup"
    bridge.capabilities = {"textDocumentSync": {"change": 1}}
    bridge.rpc.notify = AsyncMock()
    doc = await bridge.open(file, "unit Unsaved;")
    assert doc["version"] == 1 and file.read_text() == "unit Unit;"
    bridge.rpc.notify.assert_awaited_once()
    assert bridge.rpc.notify.await_args.args[0] == "textDocument/didOpen"
    assert (await bridge.open(file))["text"] == "unit Unit;"
    assert bridge.rpc.notify.await_args.args[0] == "textDocument/didChange"
