"""Project feature switches remain child-only and preserve project settings."""

from pathlib import Path

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_real_project_properties_compile_and_build(tmp_path, platform):
    project = tmp_path / "PropertyTarget.dproj"
    template = (Path(__file__).parent / "fixtures/DebugTarget.dproj").read_text(
        encoding="utf-8-sig"
    )
    template = template.replace("DebugTarget", "PropertyTarget").replace(
        "  <Import Project=",
        "  <PropertyGroup Condition=\"'$(AgentFlag)'=='one;100%'\">"
        "<DCC_Define>AGENT_PROPERTY;$(DCC_Define)</DCC_Define></PropertyGroup>\n"
        "  <Import Project=",
    )
    template = template.replace(
        "<DCC_RemoteDebug>true</DCC_RemoteDebug>",
        "<DCC_RemoteDebug>false</DCC_RemoteDebug>",
    )
    project.write_text(template, encoding="utf-8")
    source = project.with_suffix(".dpr")
    source.write_text(
        "program PropertyTarget; {$APPTYPE CONSOLE} begin "
        "{$IFDEF AGENT_PROPERTY} Writeln(42) {$ELSE} Writeln(7) {$ENDIF} end."
    )
    original = project.read_bytes()
    server = DelphiMCPServer()
    for tool, properties, expected in [
        ("compile", {}, "7"),
        ("build", {"AgentFlag": "one;100%"}, "42"),
    ]:
        response = (
            await server.mcp.call_tool(
                tool,
                {
                    "project": str(source),
                    "platform": platform,
                    "config": "Debug",
                    "msbuild_properties": properties,
                },
            )
        )[1]
        assert response["success"], response
        executable = tmp_path / ".mcp-build" / platform / "Debug/PropertyTarget.exe"
        assert executable.with_suffix(".rsm").stat().st_size > 0
        code, output = await run_process(
            [str(executable)], tmp_path, server.toolchain.environment(), 10
        )
        assert code == 0 and output.strip() == expected
        assert project.read_bytes() == original
        if properties:
            assert "AgentFlag=one%3B100%25" in Path(response["log"]).read_text()


@pytest.mark.parametrize(
    "properties",
    [
        {"BDS": "C:/other"},
        {"bdsBin": "C:/other"},
        {"DCC_Define": "OTHER"},
        {"MSBuildToolsPath": "C:/other"},
        {"FrameworkDir": "C:/other"},
        {"Platform": "Win64"},
        {"Configuration": "Other"},
        {"Bad;Name": "yes"},
        {"Feature": "bad\0value"},
        {"Feature": "bad\nvalue"},
    ],
)
async def test_property_validation_preserves_toolchain(tmp_path, properties):
    project = tmp_path / "Project.dproj"
    project.write_text("<Project/>")
    with pytest.raises(ToolError, match="Invalid/reserved"):
        await DelphiMCPServer().mcp.call_tool(
            "compile",
            {
                "project": str(project),
                "msbuild_properties": properties,
            },
        )


async def test_bare_compiler_does_not_silently_ignore_msbuild_properties(tmp_path):
    project = tmp_path / "Bare.dpr"
    project.write_text("program Bare; begin end.")
    with pytest.raises(ToolError, match="require a .dproj"):
        await DelphiMCPServer().mcp.call_tool(
            "compile",
            {
                "project": str(project),
                "msbuild_properties": {"WithFeature": "true"},
            },
        )
