"""Exercise public MCP schemas, real MSBuild dispatch, and rejected mutations."""

import shutil
from pathlib import Path

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


async def call(server, name, **args):
    content, structured = await server.mcp.call_tool(name, args)
    assert structured is not None, content
    return structured


@pytest.mark.asyncio
async def test_public_tool_schemas_and_toolchain():
    server = DelphiMCPServer()
    tools = await server.mcp.list_tools()
    names = [tool.name for tool in tools]
    assert len(names) == len(set(names))
    for name in (
        "compile",
        "build",
        "debug_pause",
        "gui_run_scenario",
        "eurekalog_read_report",
        "lsp_definition",
        "lsp_references",
    ):
        assert name in names
    info = await call(server, "toolchain_info")
    assert Path(info["dcc32"]).is_file() and "23.0" in info["bds"]
    with pytest.raises(ValueError, match="local-only"):
        server.run_http("0.0.0.0")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("compile", {"project": "missing.dpr"}),
        ("compile", {"timeout": 0}),
        ("compile", {"config": "Debug;Injected"}),
        ("debug_attach", {"process_id": -1}),
        ("debug_launch", {"project": "missing.dproj"}),
        ("debug_set_breakpoint", {"file": "missing.pas", "line": 0}),
        ("debug_stack_trace", {"max_frames": 201}),
        ("debug_evaluate", {"expression": ""}),
        ("debug_wait_for_stop", {"timeout": 0}),
        ("debug_poll_events", {"max_items": 501}),
        ("debug_open_unit", {"file": "missing.pas"}),
        ("debug_set_data_breakpoint", {"address": "1234"}),
        ("debug_set_data_breakpoint", {"address": "0xinvalid"}),
        ("debug_set_data_breakpoint", {"address": "0x0"}),
        ("debug_set_data_breakpoint", {"address": "0x10000000000000000"}),
        ("debug_set_data_breakpoint", {"address": "0x1000", "size": 3}),
        ("debug_set_data_breakpoint", {"address": "0x1001", "size": 4}),
        ("debug_set_data_breakpoint", {"address": "0x1000", "pass_count": -1}),
        ("debug_set_data_breakpoint", {"address": "0x1000", "condition": "x" * 8193}),
        ("debug_remove_data_breakpoint", {"id": ""}),
        ("debug_remove_data_breakpoint", {"id": "x" * 81}),
        ("lsp_workspace_symbols", {"query": "X", "limit": 0}),
        ("lsp_connect", {"workspace": ".", "backend": "invented"}),
        ("gui_run_scenario", {"pid": 1, "steps": []}),
    ],
)
async def test_invalid_requests_fail_before_mutation(tool, arguments):
    with pytest.raises(ToolError):
        await call(DelphiMCPServer(), tool, **arguments)


async def test_open_unit_requires_explicit_connected_ide(tmp_path):
    source = tmp_path / "One.pas"
    source.touch()
    server = DelphiMCPServer()
    with pytest.raises(ToolError, match="positive line"):
        await call(server, "debug_open_unit", file=str(source), line=0)
    with pytest.raises(ToolError, match="debug_connect"):
        await call(server, "debug_open_unit", file=str(source))


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["Win32", "Win64"])
@pytest.mark.parametrize("tool,config", [("compile", "Debug"), ("build", "Release")])
async def test_real_mcp_dproj_prefers_matching_project(
    tmp_path, platform, tool, config
):
    fixtures = Path(__file__).parent / "fixtures"
    for suffix in (".dpr", ".dproj"):
        shutil.copy2(fixtures / ("DebugTarget" + suffix), tmp_path)
    server = DelphiMCPServer()
    built = await call(
        server,
        tool,
        project=str(tmp_path / "DebugTarget.dpr"),
        platform=platform,
        config=config,
    )
    assert built["success"], built
    assert built["project"].endswith(".dproj")
    exe = tmp_path / ".mcp-build" / platform / config / "DebugTarget.exe"
    code, output = await run_process(
        [str(exe)], tmp_path, server.toolchain.environment(), 10
    )
    assert code == 0 and "Value=42" in output
    log = Path(built["log"]).read_text(encoding="utf-8")
    assert "/t:Build" in log if tool == "build" else "/t:Make" in log


@pytest.mark.asyncio
async def test_lsp_disconnected_capabilities_are_not_empty_success():
    server = DelphiMCPServer()
    for name, args in [
        ("lsp_definition", {"file": "none.pas", "line": 0, "character": 0}),
        ("lsp_references", {"file": "none.pas", "line": 0, "character": 0}),
        ("lsp_workspace_symbols", {"query": "Missing"}),
        ("lsp_document_symbols", {"file": "none.pas"}),
    ]:
        result = await call(server, name, **args)
        assert result["supported"] is False
    diagnostics = await call(server, "lsp_diagnostics")
    assert diagnostics["diagnostics"] == {}
    assert (await call(server, "lsp_disconnect"))["disconnected"]


@pytest.mark.asyncio
async def test_compiler_timeout_is_publicly_reported_with_log(tmp_path):
    source = tmp_path / "TimeoutProbe.dpr"
    source.write_text("program TimeoutProbe; begin end.")
    built = await call(DelphiMCPServer(), "compile", project=str(source), timeout=0.001)
    assert not built["success"] and built["timed_out"]
    assert "process tree terminated" in Path(built["log"]).read_text()


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_real_bare_package_output(tmp_path, platform):
    source = tmp_path / "RuntimeProbe.dpk"
    source.write_text(
        "package RuntimeProbe; {$RUNONLY} requires rtl; contains ProbeUnit in 'ProbeUnit.pas'; end."
    )
    (tmp_path / "ProbeUnit.pas").write_text(
        "unit ProbeUnit; interface function Answer: Integer; implementation function Answer: Integer; begin Result := 42; end; end."
    )
    built = await call(
        DelphiMCPServer(), "compile", project=str(source), platform=platform
    )
    assert built["success"], built
    folder = Path(built["output_dir"])
    assert (folder / "RuntimeProbe.bpl").is_file()
    assert (folder / "RuntimeProbe.dcp").is_file()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,target", [("compile", "Make"), ("build", "Build")])
async def test_real_group_project_routes_msbuild_target(tmp_path, tool, target):
    fixtures = Path(__file__).parent / "fixtures"
    for suffix in (".dpr", ".dproj"):
        shutil.copy2(fixtures / ("DebugTarget" + suffix), tmp_path)
    group = tmp_path / "Acceptance.groupproj"
    group.write_text("""<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
<ItemGroup><Projects Include="DebugTarget.dproj"><Dependencies/></Projects></ItemGroup>
<Target Name="Build"><MSBuild Projects="@(Projects)" Targets="Build"/></Target>
<Target Name="Make"><MSBuild Projects="@(Projects)" Targets="Make"/></Target>
</Project>""")
    built = await call(DelphiMCPServer(), tool, project=str(group), config="Debug")
    assert built["success"], built
    assert (tmp_path / ".mcp-build/Win32/Debug/DebugTarget.exe").is_file()
    assert "/t:" + target in Path(built["log"]).read_text(encoding="utf-8")
