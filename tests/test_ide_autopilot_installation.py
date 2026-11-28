"""Package lifecycle guards preserve other installations and vendor registrations."""

import importlib.util
import runpy
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
import winreg

from delphi_mcp_server import toolchain

ROOT = Path(__file__).resolve().parents[1]


async def test_ide_bridge_refuses_another_abi_before_installing(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("install_ide_autopilot", ROOT / "scripts/install_ide_autopilot.py")
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    monkeypatch.setattr(installer, "Toolchain", lambda _: SimpleNamespace(ide_version="22.0"))
    with pytest.raises(ValueError, match="BDS 23.0"):
        await installer.install(tmp_path, tmp_path, tmp_path / "report.json")
    assert not list(tmp_path.iterdir())


def test_uninstall_removes_only_owned_debugger_and_ide_bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    owned = tmp_path / "delphi-compiler-mcp/23.0/Win32"
    registrations = {
        str(owned / "debugger/DelphiMcpDebugger.bpl"): "own debugger",
        str(owned / "autopilot/Autopilot.IdeBridge290.bpl"): "own IDE bridge",
        str(tmp_path / "vendor/Autopilot.IdeBridge290.bpl"): "vendor bridge",
        str(owned / "OtherExpert.bpl"): "unrelated expert",
        str(tmp_path / "another/DelphiMcpDebugger.bpl"): "other registration",
    }
    removed = []

    def enum_value(_, index):
        values = list(registrations.items())
        if index >= len(values):
            raise OSError("End of values")
        return (*values[index], winreg.REG_SZ)

    def delete_value(_, name):
        removed.append(registrations.pop(name))

    monkeypatch.setattr(toolchain, "Toolchain", lambda _: SimpleNamespace(ide_version="23.0"))
    monkeypatch.setattr(winreg, "CreateKey", lambda *_: nullcontext(object()))
    monkeypatch.setattr(winreg, "EnumValue", enum_value)
    monkeypatch.setattr(winreg, "DeleteValue", delete_value)
    monkeypatch.setattr(sys, "argv", ["uninstall_plugin.py"])
    runpy.run_path(str(ROOT / "scripts/uninstall_plugin.py"), run_name="__main__")
    assert sorted(removed) == ["own IDE bridge", "own debugger"]
    assert sorted(registrations.values()) == ["other registration", "unrelated expert", "vendor bridge"]
