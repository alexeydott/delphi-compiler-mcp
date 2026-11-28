import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from delphi_mcp_server.lsp import LspBridge, LspClient, LspError
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain


@pytest.fixture
async def rpc():
    client = LspClient()
    await client.start(
        [sys.executable, "-u", str(Path(__file__).parent / "fixtures/fake_lsp.py")],
        Path.cwd(),
        dict(os.environ),
    )
    yield client
    await client.close()


@pytest.mark.asyncio
async def test_utf8_byte_framing_and_parallel_responses(rpc):
    results = await asyncio.gather(
        *(rpc.request("echo", {"value": "Карта 😀 " + str(i)}) for i in range(5))
    )
    assert [r["value"] for r in results] == ["Карта 😀 " + str(i) for i in range(5)]


@pytest.mark.asyncio
async def test_server_configuration_request_does_not_deadlock(rpc):
    rpc.configuration = {"settings": {"project": "test.dpr"}}
    assert await rpc.request("server_request") == [{"project": "test.dpr"}]


@pytest.mark.asyncio
async def test_notification_preserved_while_response_pending(rpc):
    await rpc.request("diagnostics")
    assert (
        rpc.diagnostics["file:///test.pas"]["diagnostics"][0]["message"]
        == "real notification"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["crash", "oversized"])
async def test_transport_failures_wake_pending_requests(rpc, method):
    with pytest.raises(LspError, match="transport closed"):
        await rpc.request(method, timeout=2)
    assert not rpc.pending


@pytest.mark.asyncio
async def test_timeout_does_not_poison_next_request(rpc):
    with pytest.raises(TimeoutError):
        await rpc.request("hang", timeout=0.05)
    assert not rpc.pending
    assert await rpc.request("echo", {"value": 42}) == {"value": 42}


@pytest.mark.asyncio
async def test_session_deadline_applies_without_per_request_override(rpc):
    rpc.request_timeout = 0.05
    with pytest.raises(TimeoutError):
        await rpc.request("hang")
    assert not rpc.pending
    assert await rpc.request("echo", {"value": "recovered"}, timeout=2) == {
        "value": "recovered"
    }


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "Проект navigation"
    root.mkdir()
    fixtures = Path(__file__).parent / "fixtures/lsp"
    for p in fixtures.iterdir():
        shutil.copy2(p, root / p.name)
    t = Toolchain()
    settings = {
        "settings": {
            "project": (root / "Main.dpr").as_uri(),
            "dllname": "dcc32290.dll",
            "dccOptions": f'-NSSystem;Winapi -U"{t.root / "lib/win32/release"}";"{root}" -I"{root}" -$D+ -$Y+ -$L+ -$O- -DDEBUG',
            "projectFiles": [(root / "MathUnit.pas").as_uri()],
            "browsingPaths": [
                root.as_uri(),
                (t.root / "source/rtl/common").as_uri(),
                (t.root / "source/rtl/sys").as_uri(),
            ],
        }
    }
    path = root / "Main.delphilsp.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    return root, path


@pytest.mark.asyncio
async def test_real_native_lsp_cross_unit_definition_and_hover(project):
    root, config = project
    b = LspBridge(Toolchain())
    try:
        info = await b.connect(root, "delphi", config)
        assert info["capabilities"]["definitionProvider"]
        assert not info["capabilities"].get("referencesProvider")
        for _ in range(30):
            definition = await b.at("definition", root / "Main.dpr", 5, 14)
            if definition:
                break
            await asyncio.sleep(0.1)
        assert "MathUnit.pas" in definition["uri"], definition
        assert definition["range"]["start"]["line"] in (2, 4), definition
        hover = await b.at("hover", root / "Main.dpr", 5, 14)
        assert "AddValues" in json.dumps(hover), hover
        doc = await b.open(root / "MathUnit.pas")
        version = doc["version"]
        changed = await b.open(
            root / "MathUnit.pas", doc["text"] + "\r\n// unsaved buffer\r\n"
        )
        assert changed["version"] == version + 1
        assert "unsaved buffer" not in (root / "MathUnit.pas").read_text()
        with pytest.raises(ValueError):
            await b.at("hover", root / "Main.dpr", 999, 0)
    finally:
        await b.close()


@pytest.mark.asyncio
async def test_real_lookup_lsp_project_symbols_and_definition(project):
    root, _ = project
    b = LspBridge(Toolchain())
    try:
        indexed = await b.index(root)
        assert indexed["success"], indexed
        assert not Path(indexed["database"]).is_relative_to(root)
        info = await b.connect(root, "lookup", database=Path(indexed["database"]))
        assert info["capabilities"]["workspaceSymbolProvider"]
        symbols = await b.rpc.request("workspace/symbol", {"query": "AddValues"})
        assert symbols and "AddValues" in json.dumps(symbols), symbols
        definition = await b.at("definition", root / "Main.dpr", 5, 14)
        assert definition and "MathUnit.pas" in json.dumps(definition), definition
        original = (root / "MathUnit.pas").read_text()
        if info["capabilities"].get("textDocumentSync"):
            document = await b.open(
                root / "MathUnit.pas", original + "\n// unsaved text"
            )
            assert "unsaved text" in document["text"]
            assert (root / "MathUnit.pas").read_text() == original
        else:
            with pytest.raises(LspError, match="unsaved"):
                await b.open(root / "MathUnit.pas", "changed unsaved text")
    finally:
        await b.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["delphi", "lookup"])
async def test_real_public_navigation_tools(project, backend):
    root, config = project
    server = DelphiMCPServer()

    async def call(name, **args):
        _, value = await server.mcp.call_tool(name, args)
        return value

    try:
        arguments = {"workspace": str(root), "backend": backend}
        if backend == "delphi":
            arguments["settings_file"] = str(config)
        else:
            index = await call("lsp_index_workspace", workspace=str(root))
            assert index["success"]
            arguments["database"] = index["database"]
        await call("lsp_connect", **arguments)
        main = str(root / "Main.dpr")
        await call("lsp_open_document", file=main)
        for _ in range(30):
            result = await call("lsp_definition", file=main, line=5, character=14)
            if result["result"]:
                break
            await asyncio.sleep(0.1)
        assert result["supported"] and "MathUnit.pas" in json.dumps(result)
        for tool in (
            "lsp_hover",
            "lsp_declaration",
            "lsp_completion",
            "lsp_implementation",
            "lsp_signature_help",
        ):
            result = await call(tool, file=main, line=5, character=14)
            assert "supported" in result
        symbols = await call("lsp_document_symbols", file=str(root / "MathUnit.pas"))
        assert symbols["supported"] and "AddValues" in json.dumps(symbols)
        references = await call("lsp_references", file=main, line=5, character=14)
        workspace = await call("lsp_workspace_symbols", query="AddValues", limit=1)
        if backend == "delphi":
            assert not references["supported"] and not workspace["supported"]
        else:
            assert references["semantics"] == "indexed_candidates"
            assert workspace["supported"] and len(workspace["result"]) == 1
        diagnostics = await call("lsp_diagnostics", file=main)
        assert diagnostics["backend"] == backend
    finally:
        await call("lsp_disconnect")


@pytest.mark.asyncio
async def test_index_refuses_shared_database_and_checkout_database(tmp_path):
    b = LspBridge(Toolchain())
    with pytest.raises(ValueError, match="shared"):
        await b.index(tmp_path, b.lookup_home / "delphi_symbols.db")
    with pytest.raises(ValueError, match="outside"):
        await b.index(tmp_path, tmp_path / "symbols.db")


@pytest.mark.asyncio
async def test_native_lsp_rejects_other_version_file_uri(project):
    root, config = project
    settings = json.loads(config.read_text())
    settings["settings"]["browsingPaths"].append(
        (Toolchain().root.parent / "37.0/source").as_uri()
    )
    config.write_text(json.dumps(settings), encoding="utf-8")
    bridge = LspBridge(Toolchain())
    with pytest.raises(ValueError, match="another RAD Studio version"):
        await bridge.connect(root, "delphi", config)
    assert bridge.rpc.process is None
