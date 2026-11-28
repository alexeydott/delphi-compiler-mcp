"""Compiler entry points, environment failures and owned-process cancellation."""

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from delphi_mcp_server import main as cli
from delphi_mcp_server import toolchain
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain, decode_output, run_process


@pytest.mark.asyncio
@pytest.mark.parametrize("debug,expected", [(True, "Debug"), (False, "Release")])
async def test_legacy_configuration_and_implicit_project_compile(
    tmp_path, monkeypatch, debug, expected
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "Implicit.dpr"
    source.write_text("program Implicit; begin end.")
    server = DelphiMCPServer(log_file=tmp_path / "full.log", debug=True)
    result = await server._compile_project(debug_build=debug, map_file=True)
    assert result["success"] and result["config"] == expected
    assert Path(result["project"]) == source
    assert "BDS=" in (tmp_path / "full.log").read_text()
    assert (Path(result["output_dir"]) / "Implicit.map").is_file()


@pytest.mark.asyncio
async def test_public_timeout_releases_build_lock_and_next_compile_runs(tmp_path):
    source = tmp_path / "Recovery.dpr"
    source.write_text("program Recovery; {$APPTYPE CONSOLE} begin Writeln(913); end.")
    server = DelphiMCPServer()
    _, timed_out = await server.mcp.call_tool(
        "compile", {"project": str(source), "timeout": 0.001}
    )
    assert timed_out["timed_out"] and not timed_out["success"]
    _, recovered = await asyncio.wait_for(
        server.mcp.call_tool("compile", {"project": str(source)}), 30
    )
    assert recovered["success"], recovered
    assert recovered["log"] != timed_out["log"]
    assert "process tree terminated" in Path(timed_out["log"]).read_text()
    code, text = await run_process(
        [str(Path(recovered["output_dir"]) / "Recovery.exe")],
        tmp_path,
        server.toolchain.environment(),
        10,
    )
    assert code == 0 and text.strip() == "913"


@pytest.mark.asyncio
async def test_msbuild_search_defines_and_map_are_observed_by_compiler(tmp_path):
    source = tmp_path / "Options.dpr"
    source.write_text(
        "program Options; {$IFNDEF OPTION_SENTINEL}{$MESSAGE FATAL 'Missing define'}{$ENDIF} uses ExtraUnit; begin Writeln(Answer); end."
    )
    library = tmp_path / "local units"
    library.mkdir()
    (library / "ExtraUnit.pas").write_text(
        "unit ExtraUnit; interface const Answer = 317; implementation end."
    )
    project = source.with_suffix(".dproj")
    template = Path(__file__).parent / "fixtures/DebugTarget.dproj"
    project.write_text(template.read_text().replace("DebugTarget", "Options"))
    server = DelphiMCPServer()
    result = await server._compile_project(
        str(project),
        search_paths=[str(library)],
        defines=["OPTION_SENTINEL"],
        map_file=True,
    )
    assert result["success"], result
    output = tmp_path / ".mcp-build/Win32/Debug"
    assert (output / "Options.map").is_file()
    code, text = await run_process(
        [str(output / "Options.exe")], tmp_path, server.toolchain.environment(), 10
    )
    assert code == 0 and text.strip() == "317"


def test_environment_decoding_and_missing_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert (
        toolchain.installed_configuration() == {}
        and toolchain.installed_delphi() is None
    )
    assert decode_output("Текст".encode("utf-16")) == "Текст"
    assert decode_output(b"\xff")
    with pytest.raises(FileNotFoundError, match="rsvars"):
        Toolchain(tmp_path).environment()
    with pytest.raises(FileNotFoundError, match="MSBuild"):
        Toolchain(tmp_path).msbuild({"FRAMEWORKDIR": str(tmp_path)})
    monkeypatch.setattr(toolchain, "os", SimpleNamespace(name="posix"))
    assert toolchain.registered_ide_roots() == []


def test_registry_scan_skips_relative_and_unreadable_installations(
    tmp_path, monkeypatch
):
    import winreg
    from contextlib import nullcontext

    monkeypatch.setattr(
        winreg, "OpenKey", lambda parent, path, *args: nullcontext(path)
    )
    monkeypatch.setattr(winreg, "QueryInfoKey", lambda key: (3, 0, 0))
    monkeypatch.setattr(winreg, "EnumKey", lambda key, index: f"version{index}")

    def value(key, name):
        if key == "version2":
            raise FileNotFoundError("registry value missing")
        return (str(tmp_path) if key == "version0" else "relative-root", winreg.REG_SZ)

    monkeypatch.setattr(winreg, "QueryValueEx", value)
    assert toolchain.registered_ide_roots() == [tmp_path]


@pytest.mark.parametrize(
    "body,error",
    [
        ("@echo setup sentinel 1>&2\n@exit /b 7", "setup sentinel"),
        ("@set BDS=C:\\DifferentIDE", "different BDS"),
    ],
)
def test_actual_invalid_rsvars_is_rejected(tmp_path, body, error):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/rsvars.bat").write_text(body)
    with pytest.raises(RuntimeError, match=error):
        Toolchain(tmp_path).environment()


def test_rsvars_noise_and_unversioned_metadata(monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/rsvars.bat").write_text("@rem Missing version metadata")
    with pytest.raises(ValueError, match="determine BDS"):
        _ = Toolchain(tmp_path).ide_version
    monkeypatch.setattr(
        toolchain.subprocess,
        "run",
        Mock(
            return_value=SimpleNamespace(
                returncode=0, stdout=f"noise\n=hidden\nBDS={tmp_path}\n".encode()
            )
        ),
    )
    assert Toolchain(tmp_path).environment()["BDS"] == str(tmp_path)
    assert "" not in Toolchain(tmp_path).environment()
    assert Toolchain(tmp_path / "bin64").root == tmp_path
    monkeypatch.setenv("PATH", "")
    assert (
        Toolchain(tmp_path / "missing-parent/child").clean_environment()["PATH"] == ""
    )


@pytest.mark.asyncio
async def test_cancel_owned_process_and_portable_kill_path(tmp_path, monkeypatch):
    # Exercise the portable termination path with a real owned subprocess.
    monkeypatch.setattr(toolchain, "os", SimpleNamespace(name="posix"))
    started, children = asyncio.Event(), []
    create = asyncio.create_subprocess_exec

    async def observe_child(*args, **kwargs):
        child = await create(*args, **kwargs)
        children.append(child)
        started.set()
        return child

    monkeypatch.setattr(toolchain.asyncio, "create_subprocess_exec", observe_child)
    task = asyncio.create_task(
        run_process(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            tmp_path,
            dict(os.environ),
            30,
        )
    )
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(children) == 1 and children[0].returncode is not None


@pytest.mark.asyncio
async def test_timeout_after_process_exit_does_not_kill_another_process(
    tmp_path, monkeypatch
):
    child = SimpleNamespace(
        returncode=0, communicate=AsyncMock(side_effect=TimeoutError)
    )
    create = AsyncMock(return_value=child)
    monkeypatch.setattr(toolchain.asyncio, "create_subprocess_exec", create)
    with pytest.raises(TimeoutError):
        await run_process(["owned-child"], tmp_path, {}, 1)
    create.assert_awaited_once()


@pytest.mark.parametrize(
    "transport,failure,exit_code",
    [
        ("stdio", None, None),
        ("http", None, None),
        ("stdio", KeyboardInterrupt, 0),
        ("http", RuntimeError("startup sentinel"), 1),
    ],
)
def test_cli_transports_and_failure_exit_status(
    monkeypatch, capsys, transport, failure, exit_code
):
    server = Mock()
    server.run_stdio.side_effect = failure
    server.run_http.side_effect = failure
    factory = Mock(return_value=server)
    monkeypatch.setattr(cli, "DelphiMCPServer", factory)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "delphi-compiler-mcp",
            "--transport",
            transport,
            "--host",
            "localhost",
            "--port",
            "38113",
        ],
    )
    if exit_code is None:
        cli.main()
    else:
        with pytest.raises(SystemExit) as stopped:
            cli.main()
        assert stopped.value.code == exit_code
        assert (
            "stopped by user" if exit_code == 0 else "startup sentinel"
        ) in capsys.readouterr().err
    if transport == "http":
        server.run_http.assert_called_once_with(host="localhost", port=38113)
    else:
        server.run_stdio.assert_called_once_with()


def test_server_transport_configuration_without_blocking(monkeypatch):
    server = DelphiMCPServer()
    run = Mock()
    monkeypatch.setattr(server.mcp, "run", run)
    server.run_stdio()
    run.assert_called_with(transport="stdio")
    server.run_http("::1", 38114)
    assert server.mcp.settings.host == "::1" and server.mcp.settings.port == 38114
    run.assert_called_with(transport="streamable-http")
