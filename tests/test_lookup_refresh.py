"""Pinned native executables, context export and scope-aware adapter regression checks."""

import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from test_hybrid_lsp import call, wait_index
from test_lsp import project as project
from test_setup import setup

from delphi_mcp_server import lsp
from delphi_mcp_server.lsp import LspBridge
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain, installed_configuration, run_process


def test_pinned_installed_payload_matches_built_executables():
    component = installed_configuration()["components"]["lookup"]
    home = Path(component["home"])
    manifest = setup.validate_lookup_manifest(home)
    assert (
        manifest["source_revision"]
        == component["source_revision"]
        == setup.SOURCES["lookup"][1]
    )
    assert (
        manifest["parser_revision"]
        == component["parser_revision"]
        == setup.LOOKUP_AST_REVISION
    )
    assert Path(component["library_database"]) != home / "delphi_symbols.db"
    assert manifest["platform"] == "Win64"


async def test_context_export_mixed_inputs_and_stale_include_rejection(
    project, tmp_path
):
    root, config = project
    unit = root / "ContextProbe.pas"
    unit.write_text(
        "unit ContextProbe; interface\n"
        "{$IFDEF DEBUG} type TSelectedDebug = class end; {$ELSE} type TWrongRelease = class end; {$ENDIF}\n"
        "{$IFDEF WIN32} type TSelectedWin32 = class end; {$ENDIF}\n"
        "{$IFOPT O-} type TSelectedUnoptimized = class end; {$ENDIF}\n"
        "{$I declarations.inc}\nimplementation end.",
        encoding="utf-8",
    )
    include = root / "declarations.inc"
    include.write_text("type TIncludedBefore = class end;", encoding="utf-8")
    (root / "Additional.pp").write_text(
        "unit Additional; interface type TExtraPascal = class end; implementation end."
    )
    bridge = LspBridge(Toolchain())
    context = tmp_path / "private context.json"
    database = tmp_path / "isolated symbols.db"
    exporter = bridge.lookup_home / "Tools/write-index-context.py"
    export = [
        sys.executable,
        str(exporter),
        "--workspace",
        str(root),
        "--delphi-root",
        str(bridge.toolchain.root),
        "--settings",
        str(config),
        "--output",
        str(context),
    ]

    async def refresh_context():
        code, output = await run_process(
            export, root, bridge.toolchain.environment(), 45
        )
        assert code == 0, output

    await refresh_context()
    first_context = context.read_bytes()
    server = DelphiMCPServer()

    async def index():
        return await call(
            server,
            "lsp_index_workspace",
            workspace=str(root),
            database=str(database),
            index_context=str(context),
            extensions="pas,dpr,pp",
            force=True,
        )

    assert (await index())["success"]
    with sqlite3.connect(database) as db:
        names = {row[0] for row in db.execute("select name from symbols")}
        assert {
            "TSelectedDebug",
            "TSelectedWin32",
            "TSelectedUnoptimized",
            "TIncludedBefore",
            "TExtraPascal",
        } <= names
        assert "TWrongRelease" not in names
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    include.write_text("type TIncludedAfter = class end;", encoding="utf-8")
    stale = await index()
    assert not stale["success"] and stale["exit_code"] != 0, stale
    await refresh_context()
    assert context.read_bytes() != first_context
    assert (await index())["success"]
    with sqlite3.connect(database) as db:
        names = {row[0] for row in db.execute("select name from symbols")}
        assert "TIncludedAfter" in names and "TIncludedBefore" not in names
    unbound = await bridge.index(root, database)
    assert not unbound["success"], unbound


async def test_hybrid_scope_metadata_survives_mcp_adapter(project, monkeypatch):
    root, config = project
    unit = root / "ScopeProbe.pas"
    text = (
        "unit ScopeProbe;\ninterface\nvar Value: Integer;\nprocedure Run;\nimplementation\n"
        "procedure Run;\nvar Value: Integer;\nbegin\n  Value := 42;\nend;\nend.\n"
    )
    unit.write_text(text, encoding="utf-8")
    start = lsp.LspClient.start

    async def index_only(client, command, cwd, env):
        return await start(client, [*command, "--index-only"], cwd, env)

    monkeypatch.setattr(lsp.LspClient, "start", index_only)
    server = DelphiMCPServer()
    try:
        await call(
            server,
            "lsp_connect",
            workspace=str(root),
            backend="hybrid",
            settings_file=str(config),
        )
        status = await wait_index(server)
        project_status = status["projects"][0]
        assert project_status["contextValid"] and project_status["contextFingerprint"]
        reply = await call(
            server, "lsp_definition", file=str(unit), line=8, character=3
        )
        assert reply["provenance"] == "index" and reply["approximate"], reply
        candidate = reply["result"][0]
        assert candidate["range"]["start"]["line"] == 6, reply
        assert candidate["scopeCandidate"]["approximate"]
        assert (
            candidate["scopeCandidate"]["configurationFingerprint"]
            == project_status["contextFingerprint"]
        )
        # Changing compiler settings invalidates the context rather than serving old project symbols.
        configuration = json.loads(config.read_text())
        configuration["settings"]["dccOptions"] += " -DCHANGED_CONTEXT"
        config.write_text(json.dumps(configuration))
        await call(server, "lsp_reindex")
        import asyncio

        for _ in range(100):
            changed = await call(server, "lsp_index_status")
            if changed["status"]["projects"][0]["requiresReconnect"]:
                break
            await asyncio.sleep(0.05)
        assert changed["status"]["projects"][0]["requiresReconnect"], changed
    finally:
        await server.lsp.close()


async def test_index_options_validate_and_clear_inherited_overrides(
    tmp_path, monkeypatch
):
    bridge = LspBridge(Toolchain(), lookup_database=tmp_path / "shared.db")
    with pytest.raises(ValueError, match="shared"):
        await bridge.index(tmp_path, bridge.library_database)
    for extensions in ("", "pas,exe", "pas,", "../pas"):
        with pytest.raises(ValueError, match="extensions"):
            await bridge.index(
                tmp_path, tmp_path.parent / "private.db", extensions=extensions
            )
    env = dict(
        os.environ,
        EMBEDDING_URL="invalid",
        OLLAMA_URL="invalid",
        DELPHI_LOOKUP_FILE_LIST="unrelated",
    )
    monkeypatch.setattr(bridge.toolchain, "environment", lambda: env)
    run = AsyncMock(return_value=(0, "indexed"))
    monkeypatch.setattr(lsp, "run_process", run)
    await bridge.index(tmp_path, tmp_path.parent / "private.db", extensions="PAS,PP")
    command, _, child_env, _ = run.await_args.args
    assert command[-3:] == ["--no-config", "--extensions", "pas,pp"]
    assert (
        not {"EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"}
        & child_env.keys()
    )
    assert env["EMBEDDING_URL"] == "invalid"


def test_external_library_database_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("DELPHI_LOOKUP_DATABASE", str(tmp_path / "environment.db"))
    assert LspBridge(Toolchain()).library_database == tmp_path / "environment.db"
    assert (
        LspBridge(
            Toolchain(), lookup_database=tmp_path / "explicit.db"
        ).library_database
        == tmp_path / "explicit.db"
    )


async def test_parser_pin_mismatch_rejected_before_build(monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "run_process", AsyncMock(return_value=(0, "a" * 40)))
    with pytest.raises(RuntimeError, match="submodule"):
        await setup.verify_lookup_parser(tmp_path, {})


@pytest.mark.parametrize("mutation", ["changed", "missing", "escape"])
def test_manifest_refuses_modified_or_incomplete_payload(tmp_path, mutation):
    home = Path(installed_configuration()["components"]["lookup"]["home"])
    manifest = json.loads((home / "build-manifest.json").read_text())
    # A fresh small synthetic distribution exercises all recorded-file guards.
    for name in manifest["files"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
        manifest["files"][name] = hashlib.sha256(b"fixture").hexdigest()
    if mutation == "changed":
        (tmp_path / "delphi-indexer.exe").write_bytes(b"changed")
    elif mutation == "missing":
        del manifest["files"]["Tools/write-index-context.py"]
    else:
        manifest["files"]["../outside.exe"] = "a" * 64
    (tmp_path / "build-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(RuntimeError, match="payload changed"):
        setup.validate_lookup_manifest(tmp_path)
