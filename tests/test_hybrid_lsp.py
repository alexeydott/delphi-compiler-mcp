"""Real updated fork: native provenance, indexed fallback and project refresh."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from test_lsp import project as project
from test_lsp import rpc as rpc

from delphi_mcp_server import lsp
from delphi_mcp_server.lsp import LspBridge, LspError
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain


async def call(server, name, **args):
    return (await server.mcp.call_tool(name, args))[1]


async def wait_index(server):
    for _ in range(200):
        status = (await call(server, "lsp_index_status"))["status"]
        if status["projects"] and all(
            p["state"] == "ready" for p in status["projects"]
        ):
            return status
        assert not any(p["state"] == "error" for p in status["projects"]), status
        await asyncio.sleep(0.1)
    raise AssertionError(status)


@pytest.mark.asyncio
async def test_real_hybrid_native_unsaved_navigation_search_and_refresh(project):
    root, config = project
    server = DelphiMCPServer()
    shared = server.lsp.lookup_home / "delphi_symbols.db"
    stamp = shared.stat().st_mtime_ns if shared.exists() else None
    main = root / "Main.dpr"
    original = main.read_text()
    try:
        info = await call(
            server,
            "lsp_connect",
            workspace=str(root),
            backend="hybrid",
            settings_file=str(config),
        )
        assert info["server"]["name"] == "delphi-lookup-hybrid"
        status = await wait_index(server)
        assert status["native"]["state"] == "connected", status
        assert Path(status["native"]["delphiRoot"]) == server.toolchain.root
        assert all(
            not Path(p["database"]).is_relative_to(root) for p in status["projects"]
        )
        found = await call(
            server,
            "lsp_search_identifiers",
            query="AddValues",
            scope="project",
            limit=5,
        )
        assert (
            found["approximate"]
            and found["provenance"] == "index"
            and "MathUnit.pas" in json.dumps(found)
        )
        assert (await call(server, "lsp_search_identifiers", query="", limit=1))[
            "result"
        ]
        for _ in range(30):
            definition = await call(
                server, "lsp_definition", file=str(main), line=5, character=14
            )
            if definition["result"]:
                break
            await asyncio.sleep(0.1)
        assert definition["provenance"] == "native" and not definition["approximate"], (
            definition
        )
        assert "MathUnit.pas" in json.dumps(definition)
        text = original.replace("Total", "UnsavedTotal")
        await call(server, "lsp_open_document", file=str(main), text=text)
        hover = await call(server, "lsp_hover", file=str(main), line=5, character=4)
        assert hover["provenance"] == "native" and "UnsavedTotal" in json.dumps(
            hover
        ), hover
        assert main.read_text() == original
        assert (
            await call(
                server, "lsp_search_identifiers", query="UnsavedTotal", scope="project"
            )
        )["result"] == []
        symbols = await call(
            server, "lsp_document_symbols", file=str(root / "MathUnit.pas")
        )
        assert "AddValues" in json.dumps(symbols)
        references = await call(
            server, "lsp_references", file=str(main), line=5, character=20
        )
        assert (
            references["approximate"]
            and references["semantics"] == "indexed_candidates"
        ), references
        changed = await call(server, "lsp_reindex", force=True)
        assert changed["supported"] and changed["status"]["projects"]
        await wait_index(server)
    finally:
        await server.lsp.close()
    assert (shared.stat().st_mtime_ns if shared.exists() else None) == stamp
    assert main.read_text() == original


@pytest.mark.asyncio
async def test_real_hybrid_without_settings_reports_index_fallback(project):
    root, config = project
    config.unlink()
    server = DelphiMCPServer()
    try:
        await call(server, "lsp_connect", workspace=str(root), backend="hybrid")
        status = await wait_index(server)
        assert status["native"]["state"] == "unavailable" and status["native"]["reason"]
        result = await call(
            server, "lsp_definition", file=str(root / "Main.dpr"), line=5, character=14
        )
        assert (
            result["provenance"] == "index"
            and result["approximate"]
            and result["result"]
        ), result
    finally:
        await server.lsp.close()


@pytest.mark.asyncio
async def test_hybrid_requires_complete_installation_and_matching_native(
    tmp_path, monkeypatch
):
    bridge = LspBridge(Toolchain(), lookup_home=tmp_path)
    with pytest.raises(ValueError, match="updated alexeydott"):
        await bridge.connect(tmp_path, "hybrid")
    with monkeypatch.context() as patch:
        patch.setattr(lsp, "sys", SimpleNamespace(version_info=(3, 10)))
        with pytest.raises(ValueError, match="Python 3.11"):
            await bridge.connect(tmp_path, "hybrid")
    (tmp_path / "delphi-lsp-server.exe").touch()
    (tmp_path / "LSP").mkdir()
    (tmp_path / "LSP/delphi_lsp.py").touch()
    bridge.executable = tmp_path / "foreign/DelphiLSP.exe"
    with pytest.raises(ValueError, match="selected Delphi"):
        await bridge.connect(tmp_path, "hybrid")
    assert bridge.rpc.process is None


@pytest.mark.asyncio
async def test_hybrid_only_tools_refuse_other_backends_and_validate_search():
    server = DelphiMCPServer()
    for name, args in [
        ("lsp_index_status", {}),
        ("lsp_reindex", {}),
        ("lsp_search_identifiers", {"query": "X"}),
    ]:
        assert not (await call(server, name, **args))["supported"]
    for args in [{"query": "X", "scope": "invalid"}, {"query": "X", "limit": 0}]:
        with pytest.raises(ToolError, match="scope"):
            await call(server, "lsp_search_identifiers", **args)
    bridge = server.lsp
    bridge.backend = "hybrid"
    bridge.workspace = Path.cwd()
    bridge.capabilities = {"typeDefinitionProvider": True}
    source = Path(__file__)
    bridge.documents[source.resolve().as_uri()] = {
        "uri": source.resolve().as_uri(),
        "text": "SomeType",
        "version": 1,
    }
    bridge.rpc.request = AsyncMock(
        return_value={
            "backend": "native",
            "approximate": False,
            "result": {"uri": "file:///type.pas"},
        }
    )
    result = await call(
        server, "lsp_type_definition", file=str(source), line=0, character=2
    )
    assert result["provenance"] == "native" and not result["approximate"]
    assert bridge.rpc.request.await_args.args[0] == "delphi/navigation"


@pytest.mark.asyncio
async def test_legacy_no_sync_backend_still_rejects_unsaved_buffers(tmp_path):
    source = tmp_path / "Old.pas"
    source.write_text("unit Old;")
    bridge = LspBridge(Toolchain())
    bridge.workspace, bridge.backend = tmp_path, "lookup"
    with pytest.raises(LspError, match="unsaved"):
        await bridge.open(source, "unit Unsaved;")
    assert bridge.documents == {} and source.read_text() == "unit Old;"


@pytest.mark.asyncio
async def test_framed_hybrid_navigation_preserves_origin_and_original_position(
    rpc, tmp_path
):
    source = tmp_path / "Original.pas"
    source.write_text("unit Original;")
    server = DelphiMCPServer()
    bridge = server.lsp
    bridge.rpc, bridge.workspace, bridge.backend = rpc, tmp_path, "hybrid"
    bridge.capabilities = {
        "typeDefinitionProvider": True,
        "referencesProvider": True,
        "documentSymbolProvider": True,
    }
    result = await call(
        server, "lsp_type_definition", file=str(source), line=0, character=5
    )
    assert result["provenance"] == "native" and not result["approximate"]
    assert result["result"]["params"] == {
        "textDocument": {"uri": source.as_uri()},
        "position": {"line": 0, "character": 5},
    }
    references = await call(
        server,
        "lsp_references",
        file=str(source),
        line=0,
        character=5,
        include_declaration=False,
    )
    assert (
        references["provenance"] == "index"
        and references["semantics"] == "indexed_candidates"
    )
    assert references["result"]["params"]["context"] == {"includeDeclaration": False}
    symbols = await call(server, "lsp_document_symbols", file=str(source))
    assert symbols["result"]["method"] == "textDocument/documentSymbol"
    assert (await bridge.at("hover", source, 0, 5))["method"] == "textDocument/hover"
