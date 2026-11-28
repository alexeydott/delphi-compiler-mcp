import ctypes
import json
import os
import subprocess
from pathlib import Path

import pytest

from delphi_mcp_server.eurekalog import EurekaLogTools
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.services import service_evidence
from delphi_mcp_server.toolchain import Toolchain


@pytest.fixture(scope="module")
def pause_helper():
    import asyncio

    server = DelphiMCPServer()
    result = asyncio.run(
        server._compile_project(
            str(Path(__file__).parents[1] / "helpers/DelphiMcpWin64Pause.dpr"),
            platform="Win64",
            config="Release",
            rebuild=True,
        )
    )
    assert result["success"], result
    return Path(result["output_dir"]) / "DelphiMcpWin64Pause.exe"


@pytest.mark.parametrize(
    "arguments,expected",
    [
        ([], "Usage:"),
        (["inspect", "0"], "positive"),
        (["inspect", "2147483647"], "System Error"),
        (["inspect", str(os.getpid())], "not debugged"),
        (["break", str(os.getpid()), "0000000000000000"], "not debugged"),
    ],
)
def test_helper_refuses_invalid_or_undebugged_process(
    pause_helper, tmp_path, arguments, expected
):
    output = tmp_path / "response.json"
    command = [str(pause_helper), *arguments]
    if arguments:
        command.append(str(output))
    result = subprocess.run(command, capture_output=True, timeout=10)
    reply = json.loads(
        output.read_text(encoding="utf-8-sig") if output.exists() else result.stdout
    )
    assert (
        result.returncode != 0 and not reply["success"] and expected in reply["error"]
    ), reply


def test_helper_rejects_debugged_process_identity_before_break(pause_helper, tmp_path):
    # The creator owns the debug port; no IDE is involved. No break-in may be
    # injected when the process creation time differs, even though the PID is live.
    target = subprocess.Popen(
        [str(pause_helper)], creationflags=2 | subprocess.CREATE_NO_WINDOW
    )
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.DebugActiveProcessStop.argtypes = [ctypes.c_ulong]
    try:
        output = tmp_path / "reply.json"
        result = subprocess.run(
            [
                str(pause_helper),
                "break",
                str(target.pid),
                "wrong_identity",
                str(output),
            ],
            capture_output=True,
            timeout=10,
        )
        reply = json.loads(output.read_text(encoding="utf-8-sig"))
        assert result.returncode != 0 and "identity changed" in reply["error"], reply
        assert target.poll() is None
    finally:
        assert kernel.DebugActiveProcessStop(target.pid), ctypes.get_last_error()
        target.wait(timeout=10)


def test_read_only_scm_evidence_is_locale_independent():
    result = service_evidence("EventLog")
    assert result["state"] == "running" and result["process_id"] > 0
    assert result["config"]["binary_path"] and result["config"]["account"]
    assert result["win32_exit_code"] == 0


@pytest.mark.parametrize("name", ["", "bad\0name"])
def test_scm_rejects_invalid_names(name):
    with pytest.raises(ValueError):
        service_evidence(name)


def test_scm_missing_service_has_real_windows_error():
    with pytest.raises(OSError) as error:
        service_evidence("DelphiMcpTest_Nonexistent_ReadOnly_519824")
    assert error.value.winerror == 1060


@pytest.mark.asyncio
async def test_public_service_status_contains_native_pid_and_configuration():
    _, value = await DelphiMCPServer().mcp.call_tool(
        "eurekalog_service_status", {"service_name": "EventLog"}
    )
    assert value["success"] and value["process_id"] > 0 and value["state"] == "running"
    assert value["config"]["account"] and value["config"]["binary_path"]


def test_diagnostics_only_installation_does_not_claim_instrumentation(tmp_path):
    info = EurekaLogTools(Toolchain(), tmp_path).info()
    assert info["postprocessor"] is None and not info["instrumentation_available"]
    with pytest.raises(FileNotFoundError):
        EurekaLogTools(Toolchain(), tmp_path).package()
