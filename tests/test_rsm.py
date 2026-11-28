"""RsmDesk reader integration: actual sidecars, paging and transport failures."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server import dpt
from delphi_mcp_server.dpt import DptTools
from delphi_mcp_server.server import DelphiMCPServer


async def call(server, tool, **arguments):
    return (await server.mcp.call_tool(tool, arguments))[1]


@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_real_rsm_reader_procedures_locals_types_imports_and_paging(
    tmp_path, platform
):
    source = tmp_path / "RsmTarget.dpr"
    source.write_text("""program RsmTarget;
{$APPTYPE CONSOLE}
uses System.SysUtils;
type TAgentColor = (acRed=3, acGreen=7, acBlue=9);
  TAgentSample = class
  private FCount: Integer; FColor: TAgentColor;
    function GetCount: Integer;
  public constructor Create;
    function Calculate(A: Integer): Integer;
    property Count: Integer read FCount;
    property Computed: Integer read GetCount;
  end;
constructor TAgentSample.Create; begin inherited; FCount:=40; FColor:=acGreen end;
function TAgentSample.GetCount: Integer; begin Result:=FCount+1 end;
function TAgentSample.Calculate(A: Integer): Integer;
var LocalCounter: Integer;
begin LocalCounter:=FCount+A; Result:=LocalCounter end;
var Obj: TAgentSample; GlobalValue: Integer;
begin
  GlobalValue:=42; Obj:=TAgentSample.Create;
  try Writeln(Obj.Calculate(2), Obj.Count, Obj.Computed, Ord(Obj.FColor), GlobalValue);
  finally Obj.Free; end;
end.
""")
    project = source.with_suffix(".dproj")
    template = (Path(__file__).parent / "fixtures/DebugTarget.dproj").read_text(
        encoding="utf-8-sig"
    )
    project.write_text(template.replace("DebugTarget", "RsmTarget"), encoding="utf-8")
    server = DelphiMCPServer()
    built = await call(server, "compile", project=str(project), platform=platform)
    assert built["success"], built
    module = tmp_path / ".mcp-build" / platform / "Debug" / "RsmTarget.exe"
    symbols = module.with_suffix(".rsm")
    before = hashlib.sha256(symbols.read_bytes()).hexdigest()
    info = await call(server, "rsm_backend_info")
    assert info["available"] and info["gui_available"]
    summary = await call(server, "rsm_analyze", file=str(module))
    assert summary["rsm_sha256"] == before and summary["module_sha256"]
    assert (
        summary["provenance"] == "static_debug_metadata"
        and not summary["matching_build_verified"]
    )
    assert summary["analysis"]["procedures"] > 0 and summary["analysis"]["sources"] > 0
    procedures = (
        await call(
            server,
            "rsm_analyze",
            file=str(module),
            collection="procedures",
            query="TAgentSample.Calculate",
        )
    )["analysis"]
    assert procedures["matched"] == 1, procedures
    assert "LocalCounter" in {v["name"] for v in procedures["items"][0]["locals"]}
    types = (
        await call(
            server,
            "rsm_analyze",
            file=str(module),
            collection="types",
            query="TAgentSample",
        )
    )["analysis"]
    assert types["matched"] >= 1
    assert "FCount" in {m["name"] for row in types["items"] for m in row["members"]}
    for collection in ("enums", "imports", "sources"):
        result = (
            await call(
                server,
                "rsm_analyze",
                file=str(symbols),
                collection=collection,
                limit=2,
                nested_limit=1,
            )
        )["analysis"]
        assert result["matched"] > 0 and 0 < len(result["items"]) <= 2
    page = (
        await call(
            server,
            "rsm_analyze",
            file=str(symbols),
            collection="procedures",
            query="TAgentSample.Calculate",
            nested_offset=1,
            nested_limit=1,
        )
    )["analysis"]
    assert len(page["items"][0]["locals"]) == 1 and page["items"][0]["locals_total"] > 1
    absent = (
        await call(
            server,
            "rsm_analyze",
            file=str(symbols),
            collection="global",
            query="MissingGlobal_123",
        )
    )["analysis"]
    assert absent["matched"] == 0 and not absent["items"][0]["found"]
    assert hashlib.sha256(symbols.read_bytes()).hexdigest() == before


@pytest.mark.parametrize(
    "parameters",
    [
        {"collection": "wrong"},
        {"collection": "global"},
        {"query": "x" * 1025},
        {"offset": -1},
        {"limit": 0},
        {"limit": 201},
        {"nested_offset": -1},
        {"nested_limit": 0},
        {"nested_limit": 201},
        {"timeout": 0},
        {"timeout": 601},
    ],
)
async def test_invalid_rsm_requests_never_start_parser(
    tmp_path, monkeypatch, parameters
):
    symbols = tmp_path / "One.rsm"
    symbols.touch()
    server = DelphiMCPServer()
    execute = AsyncMock()
    monkeypatch.setattr(dpt, "run_process", execute)
    with pytest.raises(ToolError):
        await call(server, "rsm_analyze", file=str(symbols), **parameters)
    execute.assert_not_awaited()


@pytest.mark.parametrize(
    "outcome,message",
    [
        ("missing", "inspector is missing"),
        ("exit", "inspector failed"),
        ("json", "invalid JSON"),
        ("list", "Unexpected"),
        ("backend", "Unexpected"),
        ("kind", "Unexpected"),
        ("symbols_changed", "changed during"),
        ("module_changed", "changed during"),
        ("timeout", "expired"),
    ],
)
async def test_rsm_failures_and_build_consistency(
    tmp_path, monkeypatch, outcome, message
):
    module = tmp_path / "One.exe"
    symbols = module.with_suffix(".rsm")
    module.write_bytes(b"original module")
    symbols.write_bytes(b"original symbols")
    inspector = tmp_path / "inspector.exe"
    if outcome != "missing":
        inspector.touch()
    server = DelphiMCPServer(rsm_exe=inspector)
    server.dpt.state = tmp_path / "state"

    async def execute(arguments, cwd, env, timeout):
        if outcome == "timeout":
            raise TimeoutError("expired")
        if outcome == "symbols_changed":
            symbols.write_bytes(b"changed")
        if outcome == "module_changed":
            module.write_bytes(b"changed")
        if outcome == "exit":
            return 2, '{"error":"bad RSM"}'
        if outcome == "json":
            return 0, "not JSON"
        if outcome == "list":
            return 0, "[]"
        return 0, json.dumps(
            {
                "backend": "wrong"
                if outcome == "backend"
                else "WDDelphiTools.DPT.Rsm.Reader",
                "kind": "wrong" if outcome == "kind" else "summary",
            }
        )

    monkeypatch.setattr(dpt, "run_process", execute)
    with pytest.raises(ToolError, match=message):
        await call(server, "rsm_analyze", file=str(module))


async def test_rsm_info_missing_and_tds_presence(tmp_path, monkeypatch):
    server = DelphiMCPServer(rsm_exe=tmp_path / "missing.exe")
    assert not (await call(server, "rsm_backend_info"))["available"]
    symbols = tmp_path / "One.rsm"
    symbols.touch()
    symbols.with_suffix(".tds").write_bytes(b"presence marker, not parsed as TD32")
    server.dpt.rsm_executable = symbols
    monkeypatch.setattr(
        dpt,
        "run_process",
        AsyncMock(
            return_value=(
                0,
                '{"backend":"WDDelphiTools.DPT.Rsm.Reader","kind":"summary"}',
            )
        ),
    )
    result = await call(server, "rsm_analyze", file=str(symbols))
    assert result["tds_sidecar_present"] and result["module_sha256"] is None


def test_per_installation_profile_survives_another_active_ide(tmp_path, monkeypatch):
    root = (tmp_path / "Selected IDE").resolve()
    selected = SimpleNamespace(root=root)
    state = tmp_path / "state"
    monkeypatch.setenv("LOCALAPPDATA", str(state))
    monkeypatch.setattr(
        dpt,
        "installed_configuration",
        lambda: {"delphi_root": str(tmp_path / "Other IDE")},
    )
    key = hashlib.sha256(str(root).lower().encode()).hexdigest()[:12]
    file = state / "delphi-compiler-mcp/installations" / key / "dependencies.json"
    file.parent.mkdir(parents=True)
    executable = tmp_path / "selected-dpt.exe"
    file.write_text(
        json.dumps(
            {
                "delphi_root": str(root),
                "components": {"dpt": {"executable": str(executable)}},
            }
        )
    )
    assert DptTools(selected).executable == executable
    file.write_text(
        json.dumps(
            {
                "delphi_root": str(tmp_path / "Wrong IDE"),
                "components": {"dpt": {"executable": str(executable)}},
            }
        )
    )
    assert DptTools(selected).executable != executable
    file.unlink()
    monkeypatch.setattr(dpt, "installed_configuration", lambda: {})
    assert DptTools(selected).executable != executable
