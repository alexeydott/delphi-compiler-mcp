from pathlib import Path

import pytest

from delphi_mcp_server.debugger import DebuggerBridge
from delphi_mcp_server.settings import bridge_directory


def test_explicit_directory_overrides_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DELPHI_MCP_BRIDGE_DIR", str(tmp_path / "environment"))
    path, source = bridge_directory(tmp_path / "explicit")
    assert path == tmp_path / "explicit" and source == "argument"


def test_environment_directory_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("DELPHI_MCP_BRIDGE_DIR", str(tmp_path / "Настройки & bridges"))
    path, source = bridge_directory()
    assert path == tmp_path / "Настройки & bridges" and source == "environment"


@pytest.mark.parametrize("value", ["", ".", "relative/bridges"])
def test_relative_directory_rejected(value):
    with pytest.raises(ValueError, match="absolute"):
        bridge_directory(value)


def test_discovery_ignores_corrupt_files_and_wrong_protocol(tmp_path):
    (tmp_path / "bad.json").write_text("not json")
    (tmp_path / "missing.json").write_text("{}")
    (tmp_path / "wrong.json").write_text(
        '{"delphi_root": "'
        + str(Path.cwd()).replace("\\", "\\\\")
        + '", "protocol": 999}'
    )
    assert DebuggerBridge(Path.cwd(), tmp_path).endpoints() == []
