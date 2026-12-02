"""Linux options stay explicit and never reuse Windows process/argv semantics."""

import asyncio
import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server import server as server_module
from delphi_mcp_server.gui import AutopilotAdapter
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain


def test_disposable_ide_copies_private_deployment_definitions_only(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/start_test_ide.py"
    spec = importlib.util.spec_from_file_location("linux_test_ide", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "Embarcadero/BDS/23.0"
    source.mkdir(parents=True)
    for name in (
        "Selected.profile",
        "Selected.sdk",
        "EnvOptions.proj",
        "unrelated.dat",
    ):
        (source / name).write_bytes(b"private test content")
    (source / "SDK-cache").mkdir()
    result = module.copy_deployment_settings(
        tmp_path, "23.0", "DelphiMcpTest0123456789ab"
    )
    assert {file.name for file in result.iterdir()} == {
        "Selected.profile",
        "Selected.sdk",
        "EnvOptions.proj",
    }
    assert (result / "Selected.profile").read_bytes() == (
        source / "Selected.profile"
    ).read_bytes()
    with pytest.raises(ValueError, match="new private"):
        module.copy_deployment_settings(tmp_path, "23.0", "DelphiMcpTest0123456789ab")
    with pytest.raises(ValueError, match="owned test"):
        module.copy_deployment_settings(tmp_path, "23.0", "../other-profile")


@pytest.mark.asyncio
async def test_platform_list_reports_actual_selected_payload_without_choosing(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/rsvars.bat").write_text(
        r"@SET BDSCOMMONDIR=C:\SelectedCommon\23.0"
    )
    server = DelphiMCPServer(tmp_path)
    for platform, compiler in (("Win32", "dcc32.exe"), ("Linux64", "dcclinux64.exe")):
        (tmp_path / "bin").mkdir(exist_ok=True)
        (tmp_path / "bin" / compiler).touch()
        (tmp_path / "lib" / platform.lower() / "release").mkdir(parents=True)
    _, result = await server.mcp.call_tool("list_build_platforms", {})
    platforms = {p["platform"]: p for p in result["platforms"]}
    assert result["selection_required"] and result["delphi_root"] == str(tmp_path)
    assert platforms["Win32"]["available"] and platforms["Linux64"]["available"]
    assert not platforms["Win64"]["available"]
    assert (
        platforms["Linux64"]["sdk_required"]
        and platforms["Linux64"]["remote_debugger_required"]
    )
    assert not platforms["Win32"]["sdk_required"]


@pytest.mark.asyncio
async def test_linux_public_tools_preserve_selections_and_ide_arguments(tmp_path):
    project = tmp_path / "Linux Probe.dproj"
    project.touch()
    server = DelphiMCPServer()
    server.debugger.call = AsyncMock(
        return_value={
            "accepted": True,
            "debug_platforms": ["Win32", "Win64", "Linux64"],
        }
    )
    await server.mcp.call_tool(
        "debug_prepare_project",
        {
            "project": str(project),
            "platform": "Linux64",
            "config": "Test Debug",
            "remote_profile": "Chosen Linux",
            "sdk_name": "Chosen SDK",
            "add_platform": True,
            "test_connection": True,
        },
    )
    server.debugger.call.assert_awaited_with(
        "debug/prepareProject",
        {
            "project": str(project),
            "platform": "Linux64",
            "config": "Test Debug",
            "remote_profile": "Chosen Linux",
            "sdk_name": "Chosen SDK",
            "add_platform": True,
            "test_connection": True,
        },
    )
    arguments = [
        "",
        "two words",
        "quote'",
        '"quoted"',
        "$HOME",
        ";touch nope",
        r"a\b",
        "Юникод",
    ]
    await server.mcp.call_tool(
        "debug_launch",
        {"project": str(project), "platform": "Linux64", "args": arguments},
    )
    method, params = server.debugger.call.await_args.args
    assert method == "debug/launch" and params["platform"] == "Linux64"
    assert params["arguments"] == subprocess.list2cmdline(arguments)
    assert "remote_profile" not in params and "sdk_name" not in params


@pytest.mark.asyncio
async def test_old_loaded_ide_package_refuses_linux_before_mutation(tmp_path):
    project = tmp_path / "Probe.dproj"
    project.touch()
    server = DelphiMCPServer()
    server.debugger.call = AsyncMock(return_value={"state": "no_process"})
    for tool in ("debug_prepare_project", "debug_launch"):
        with pytest.raises(ToolError, match="updated IDE debugger package"):
            await server.mcp.call_tool(
                tool, {"project": str(project), "platform": "Linux64"}
            )
    assert all(
        call.args[0] == "debug/status" for call in server.debugger.call.await_args_list
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool,options",
    [
        ("debug_launch", {"remote_profile": "Linux"}),
        ("debug_prepare_project", {"sdk_name": "Linux SDK"}),
        ("debug_prepare_project", {"add_platform": True}),
        ("debug_prepare_project", {"test_connection": True}),
        ("debug_prepare_project", {"platform": "Linux64", "sdk_name": ""}),
        ("debug_launch", {"platform": "Linux64", "remote_profile": "bad\nname"}),
        ("debug_launch", {"platform": "Linux64", "args": ["bad\0argument"]}),
    ],
)
async def test_invalid_remote_options_never_reach_the_ide(tmp_path, tool, options):
    project = tmp_path / "Probe.dproj"
    project.touch()
    server = DelphiMCPServer()
    server.debugger.call = AsyncMock()
    with pytest.raises(ToolError):
        await server.mcp.call_tool(tool, {"project": str(project), **options})
    server.debugger.call.assert_not_awaited()


def test_linux_compiler_is_selected_only_from_explicit_ide(tmp_path):
    selected = tmp_path / "IDE"
    (selected / "bin").mkdir(parents=True)
    compiler = selected / "bin/dcclinux64.exe"
    with pytest.raises(FileNotFoundError):
        Toolchain(selected).compiler("Linux64")
    compiler.touch()
    assert Toolchain(selected).compiler("Linux64") == compiler


@pytest.mark.asyncio
async def test_bare_linux_source_requires_sdk_project_before_build(tmp_path):
    source = tmp_path / "Unbound.dpr"
    source.touch()
    server = DelphiMCPServer()
    server.toolchain.environment = Mock()
    with pytest.raises(ValueError, match="imported Linux SDK"):
        await server._compile_project(str(source), platform="Linux64")
    server.toolchain.environment.assert_not_called()


@pytest.mark.asyncio
async def test_linux_msbuild_keeps_explicit_sdk_and_omits_windows_remote_symbols(
    tmp_path, monkeypatch
):
    project = tmp_path / "Probe.dproj"
    project.touch()
    server = DelphiMCPServer()
    env = {"BDSCOMMONDIR": "selected common"}
    server.toolchain.environment = Mock(return_value=env)
    server.toolchain.msbuild = Mock(return_value=Path("selected-msbuild.exe"))
    process = AsyncMock(return_value=(0, "Built"))
    monkeypatch.setattr(server_module, "run_process", process)
    result = await server._compile_project(
        str(project),
        platform="Linux64",
        msbuild_properties={"PlatformSDK": "Chosen.sdk", "Profile": "Chosen Linux"},
    )
    assert result["success"]
    argv, cwd, child_env, _ = process.await_args.args
    assert "/p:Platform=Linux64" in argv and "/p:PlatformSDK=Chosen.sdk" in argv
    assert "/p:Profile=Chosen Linux" in argv and "/p:DCC_DebugInfoInExe=true" in argv
    assert "/p:DCC_RemoteDebug=true" not in argv
    assert cwd == tmp_path and child_env == env


@pytest.mark.asyncio
async def test_remote_linux_pid_cannot_block_unrelated_local_gui():
    debugger = SimpleNamespace(
        ide_pid=77,
        rpc=SimpleNamespace(writer=True),
        call=AsyncMock(
            return_value={
                "process_id": 123,
                "state": "stopped",
                "process_scope": "remote",
            }
        ),
    )
    adapter = AutopilotAdapter(debugger)
    adapter.start = AsyncMock()
    adapter.tools = {"click": {}}

    async def respond():
        _, arguments, future = await adapter.queue.get()
        assert arguments == {"pid": 123}
        future.set_result({"success": True})

    worker = asyncio.create_task(respond())
    assert (await adapter.call("click", {"pid": 123}))["success"]
    await worker
