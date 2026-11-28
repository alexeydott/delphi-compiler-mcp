"""Inject OS failures at the WinAPI boundary; verify acquired handles close."""

import ctypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from delphi_mcp_server import eurekalog, services, settings


@pytest.mark.parametrize(
    "stage,closed",
    [
        ("manager", []),
        ("service", [101]),
        ("status", [202, 101]),
        ("size", [202, 101]),
        ("config", [202, 101]),
    ],
)
def test_scm_failures_close_only_acquired_handles(monkeypatch, stage, closed):
    def status(handle, info, target, size, needed):
        if stage == "status":
            ctypes.set_last_error(5)
            return False
        ctypes.cast(
            target, ctypes.POINTER(services.ServiceStatus)
        ).contents.current_state = 4
        return True

    def config(handle, buffer, size, needed):
        ctypes.set_last_error(5)
        ctypes.cast(needed, ctypes.POINTER(ctypes.c_ulong)).contents.value = (
            0 if stage == "size" else ctypes.sizeof(services.ServiceConfig)
        )
        return False

    api = SimpleNamespace(
        OpenSCManagerW=Mock(return_value=0 if stage == "manager" else 101),
        OpenServiceW=Mock(return_value=0 if stage == "service" else 202),
        QueryServiceStatusEx=status,
        QueryServiceConfigW=config,
        CloseServiceHandle=Mock(),
    )
    monkeypatch.setattr(services, "scm_api", lambda: api)
    ctypes.set_last_error(5)
    with pytest.raises(OSError) as error:
        services.service_evidence("FixtureService")
    assert error.value.winerror == 5
    assert [c.args[0] for c in api.CloseServiceHandle.call_args_list] == closed


@pytest.mark.parametrize("stage,expected_closes", [("open", 0), ("query", 1)])
def test_process_image_failure_closes_handle(monkeypatch, stage, expected_closes):
    api = SimpleNamespace(
        OpenProcess=Mock(return_value=0 if stage == "open" else 101),
        QueryFullProcessImageNameW=Mock(return_value=False),
        CloseHandle=Mock(),
    )
    monkeypatch.setattr(eurekalog.ctypes, "WinDLL", lambda *a, **kw: api)
    ctypes.set_last_error(5)
    with pytest.raises(OSError) as error:
        eurekalog.process_image(19)
    assert error.value.winerror == 5 and api.CloseHandle.call_count == expected_closes


def test_discovery_registry_and_default_are_explicit(tmp_path, monkeypatch):
    import winreg
    from contextlib import nullcontext

    monkeypatch.delenv("DELPHI_MCP_BRIDGE_DIR", raising=False)
    with monkeypatch.context() as patch:
        patch.setattr(winreg, "OpenKey", lambda *a: nullcontext("key"))
        patch.setattr(winreg, "QueryValueEx", lambda *a: (str(tmp_path), winreg.REG_SZ))
        assert settings.bridge_directory() == (tmp_path, "registry")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path, origin = settings.bridge_directory(version="CoverageNoRegisteredVersion")
    assert path == tmp_path / "delphi-compiler-mcp/bridges" and origin == "default"


@pytest.mark.parametrize(
    "signature,machine,message",
    [(b"BAD!", 0x14C, "signature"), (b"PE\0\0", 0xAA64, "machine")],
)
def test_pe_invalid_signature_and_unsupported_machine(
    tmp_path, signature, machine, message
):
    import struct

    image = bytearray(128)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, 64)
    image[64:68] = signature
    struct.pack_into("<H", image, 68, machine)
    path = tmp_path / "invalid.exe"
    path.write_bytes(image)
    with pytest.raises(ValueError, match=message):
        eurekalog.pe_platform(path)
