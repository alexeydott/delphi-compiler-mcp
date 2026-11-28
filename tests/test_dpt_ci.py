"""Real DPT CI builds/runs plus controlled export/registry boundaries."""

import ctypes
import json
from ctypes import wintypes as W
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server.dpt import DptTools
from delphi_mcp_server.server import DelphiMCPServer


async def call(server, tool, **arguments):
    return (await server.mcp.call_tool(tool, arguments))[1]


@pytest.fixture
def project(tmp_path):
    file = tmp_path / "CiTarget.dproj"
    template = (Path(__file__).parent / "fixtures/DebugTarget.dproj").read_text(
        encoding="utf-8-sig"
    )
    file.write_text(template.replace("DebugTarget", "CiTarget"), encoding="utf-8")
    source = file.with_suffix(".dpr")
    source.write_text(
        """program CiTarget;
{$APPTYPE CONSOLE}
uses System.SysUtils, System.JSON, System.IOUtils, Winapi.Windows, Winapi.ShellAPI;
type TArgv = array[0..32767] of PWideChar; PArgv = ^TArgv;
var A: TJSONArray; I, Count: Integer; Deadline: UInt64; Args: PPWideChar;
begin
  SetTextCodePage(Output, 65001);
  if ParamStr(1) = '--exit' then begin ExitCode := StrToInt(ParamStr(2)); Exit; end;
  if ParamStr(1) = '--mark' then TFile.WriteAllText(ParamStr(2), 'ran');
  if ParamStr(1) = '--wait' then
  begin
    Deadline := GetTickCount64 + 10000;
    while not FileExists(ParamStr(2)) and (GetTickCount64 < Deadline) do Sleep(25);
  end;
  A := TJSONArray.Create;
  try
    Args := CommandLineToArgvW(GetCommandLineW, Count);
    if Args = nil then RaiseLastOSError;
    try for I := 1 to Count - 1 do A.Add(string(PArgv(Args)^[I]));
    finally LocalFree(HLOCAL(Args)); end;
    Writeln('ARGS=' + A.ToJSON);
    Writeln('CWD=' + GetCurrentDir);
  finally A.Free; end;
end.
""",
        encoding="utf-8",
    )
    return file


@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_real_dpt_build_and_run_arguments_exit_failure_and_detached_pid(
    project, platform
):
    server = DelphiMCPServer()
    arguments = ["--echo", "two words", "", 'a"b', "end\\", "Карта +#"]
    working = project.parent / "Working dir Карта"
    working.mkdir()
    result = await call(
        server,
        "dpt_build_and_run",
        project=str(project),
        platform=platform,
        arguments=arguments,
        working_directory=str(working),
    )
    assert result["success"] and result["runtime_exit_code"] == 0, result
    rows = result["output"].splitlines()
    observed = json.loads(next(line[5:] for line in rows if line.startswith("ARGS=")))
    assert observed == arguments
    assert next(line[4:] for line in rows if line.startswith("CWD=")) == str(
        working
    )
    nonzero = await call(
        server,
        "dpt_build_and_run",
        project=str(project),
        platform=platform,
        arguments=["--exit", "7"],
        only_if_changed=True,
    )
    assert not nonzero["success"] and nonzero["runtime_exit_code"] == 7, nonzero
    stop = project.parent / "stop.txt"
    detached = await call(
        server,
        "dpt_build_and_run",
        project=str(project),
        platform=platform,
        arguments=["--wait", str(stop)],
        only_if_changed=True,
        no_wait=True,
    )
    assert (
        detached["success"]
        and detached["process_id"] > 0
        and "runtime_exit_code" not in detached
    )
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        W.HANDLE,
        W.DWORD,
        W.LPWSTR,
        ctypes.POINTER(W.DWORD),
    ]
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, detached["process_id"])
    assert handle, ctypes.get_last_error()
    try:
        name, length = ctypes.create_unicode_buffer(32768), W.DWORD(32768)
        assert kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length))
        assert Path(name.value) == Path(detached["target"])
        assert kernel.WaitForSingleObject(handle, 0) == 258
    finally:
        stop.write_text("stop")
        assert kernel.WaitForSingleObject(handle, 10000) == 0
        kernel.CloseHandle(handle)
    project.with_suffix(".dpr").write_text(
        "program CiTarget; this is not valid Pascal end."
    )
    receipt = project.parent / "must-not-run.txt"
    failed = await call(
        server,
        "dpt_build_and_run",
        project=str(project),
        platform=platform,
        arguments=["--mark", str(receipt)],
    )
    assert (
        not failed["success"] and not failed["launch_reported"] and not receipt.exists()
    )


async def test_adapter_prerequisites_and_build_refusals(tmp_path, project):
    server = DelphiMCPServer()
    with pytest.raises(ToolError, match="installer-built"):
        missing = DelphiMCPServer(dpt_exe=tmp_path / "missing.exe")
        await call(missing, "dpt_build_and_run", project=str(project))
    for arguments in [
        dict(arguments=["a"] * 101),
        dict(arguments=["a" * 16001]),
        dict(arguments=["a\0b"]),
        dict(working_directory="."),
    ]:
        with pytest.raises(ToolError):
            await call(server, "dpt_build_and_run", project=str(project), **arguments)
    server.dpt.run = AsyncMock(
        side_effect=lambda *args: {"output": "Debug\n", "exit_code": 0, "log": "log"}
    )
    # The real project-info adapter still runs all stages; only the vendor boundary is prepared.
    with pytest.raises(ToolError, match="EXE project"):
        await call(server, "dpt_build_and_run", project=str(project))
    server.dpt.run.side_effect = [
        {"output": "Debug\n", "log": "log"},
        {"output": "Debug", "log": "log"},
        {"output": str(tmp_path / "A.exe"), "log": "log"},
        {"output": "paths", "log": "log"},
        {"output": "Starting A.exe (detached)...", "exit_code": 0, "log": "log"},
    ]
    with pytest.raises(ToolError, match="outcome unknown"):
        await call(server, "dpt_build_and_run", project=str(project), no_wait=True)


def test_registry_view_selection_and_absent_installation(tmp_path):
    class Registry:
        KEY_READ, KEY_WOW64_32KEY, KEY_WOW64_64KEY, HKEY_LOCAL_MACHINE = 1, 2, 4, 7

        def __init__(self, mode):
            self.mode = mode

        def OpenKey(self, root, path, unused, flags):
            assert path.endswith("23.0")
            if self.mode == "absent" or (self.mode == "64" and flags == 3):
                raise OSError("not installed")
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def QueryValueEx(self, key, name):
            return (str(tmp_path) if self.mode != "foreign" else "C:/foreign", 1)

    assert DptTools.registry_view(tmp_path, "23.0", Registry("32")) == "32"
    assert DptTools.registry_view(tmp_path, "23.0", Registry("64")) == "64"
    for mode in ("absent", "foreign"):
        with pytest.raises(ValueError, match="either HKLM"):
            DptTools.registry_view(tmp_path, "23.0", Registry(mode))


@pytest.mark.parametrize("complete", [True, False])
async def test_export_manifest_and_incomplete_bundle_preservation(tmp_path, complete):
    server = DelphiMCPServer()
    target = tmp_path / "export"
    server.dpt.registry_view = lambda *args: "32"

    async def export(arguments, *args):
        assert arguments == ["ExportBuildEnvironment", str(target)]
        target.mkdir()
        required = [
            "BDS/bin/dcc32.exe",
            "BDS/bin/dcc64.exe",
            "DPT.exe",
            "Templates/ConsoleApp.TMPL.dproj",
            "Registry/BDS_Registry_HKCU.reg",
            "Registry/BDS_Registry_HKLM.reg",
            "InitD12BuildEnvironment.bat",
        ]
        for name in required if complete else required[:1]:
            file = target / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"controlled export artifact")
        return {
            "exit_code": 0,
            "output": "Export completed successfully",
            "log": "private log",
        }

    server.dpt.run = export
    if complete:
        result = await call(
            server, "dpt_export_build_environment", target_directory=str(target)
        )
        assert result["success"] and result["file_count"] == 7 and result["bytes"] > 0
        assert not result["destination_validated"] and result["activation_required"]
        assert (target / "delphi-mcp-export.json").is_file()
    else:
        with pytest.raises(ToolError, match="incomplete"):
            await call(
                server, "dpt_export_build_environment", target_directory=str(target)
            )
        assert (target / "BDS/bin/dcc32.exe").is_file()


async def test_export_refuses_existing_ide_and_git_directories(tmp_path):
    server = DelphiMCPServer()
    for directory in (
        "relative",
        str(tmp_path),
        str(server.toolchain.root / "new-export"),
    ):
        with pytest.raises(ToolError, match="new absolute"):
            await call(
                server, "dpt_export_build_environment", target_directory=directory
            )
    (tmp_path / ".git").mkdir()
    with pytest.raises(ToolError, match="outside Git"):
        await call(
            server,
            "dpt_export_build_environment",
            target_directory=str(tmp_path / "export"),
        )


async def test_failed_process_creation_is_not_a_runtime_exit_code(project):
    server = DelphiMCPServer()
    server.dpt.run = AsyncMock(
        side_effect=[
            {"output": "Debug", "log": "log"},
            {"output": "Debug", "log": "log"},
            {"output": str(project.with_suffix(".exe")), "log": "log"},
            {"output": "paths", "log": "log"},
            {
                "output": "Running target.exe...\nAccess denied",
                "exit_code": 1,
                "log": "log",
            },
        ]
    )
    result = await call(server, "dpt_build_and_run", project=str(project))
    assert not result["success"] and result["launch_reported"]
    assert "runtime_exit_code" not in result and "process_id" not in result
