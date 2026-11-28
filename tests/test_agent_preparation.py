"""Persisted project settings must work without external feature properties."""

import importlib.util
from pathlib import Path

import pytest

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import installed_configuration, run_process

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prepare_agent_project", ROOT / "scripts/prepare_agent_project.py")
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


def fixture(tmp_path):
    project = tmp_path / "AgentTarget.dproj"
    text = (ROOT / "tests/fixtures/DebugTarget.dproj").read_text(encoding="utf-8-sig")
    text = text.replace("DebugTarget", "AgentTarget").replace(
        "<FrameworkType>None</FrameworkType>", "<FrameworkType>VCL</FrameworkType>"
    ).replace(
        "<AppType>Console</AppType>", "<AppType>Application</AppType>"
    ).replace(
        "<DCC_Namespace>", "<DCC_Define>PROJECT_KEEP;$(DCC_Define)</DCC_Define><DCC_Namespace>"
    )
    project.write_text(text, encoding="utf-8-sig")
    return project


def bridge():
    return Path(installed_configuration()["components"]["autopilot"]["bridge_source"])


@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_debug_settings_survive_plain_build_and_preserve_release(tmp_path, monkeypatch, platform):
    project = fixture(tmp_path)
    bridge_source = bridge()
    original = project.read_bytes()
    preview = prepare.prepare(project, bridge_source, isolate_dcus=True)
    assert preview["changes_required"] and not preview["applied"]
    assert project.read_bytes() == original
    with monkeypatch.context() as changes:
        changes.setenv("LOCALAPPDATA", str(tmp_path / "private-state"))
        applied = prepare.prepare(project, bridge_source, apply=True, isolate_dcus=True)
        assert applied["applied"] and Path(applied["backup"]).read_bytes() == original
        assert project.read_bytes().startswith(b"\xef\xbb\xbf")
        assert not prepare.prepare(project, bridge_source, apply=True, isolate_dcus=True)["changes_required"]
    project.with_suffix(".dpr").write_text(
        "program AgentTarget; uses "
        "{$IFDEF AUTOPILOT} Autopilot.Bridge.Vcl, {$ENDIF} System.SysUtils; "
        "begin {$IFNDEF PROJECT_KEEP} Halt(9); {$ENDIF} "
        "{$IFDEF AUTOPILOT} Halt(42) {$ELSE} Halt(7) {$ENDIF} end."
    )
    server = DelphiMCPServer()
    for config, expected in [("Debug", 42), ("Release", 7)]:
        # No msbuild_properties/defines/search_paths: the persisted config must suffice.
        built = await server._compile_project(str(project), platform=platform, config=config, rebuild=True)
        assert built["success"], built
        exe = project.parent / ".mcp-build" / platform / config / "AgentTarget.exe"
        code, stdout = await run_process([str(exe)], project.parent, server.toolchain.environment(), 10)
        assert code == expected, stdout
    assert project.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("config", ["Release", "Base", "Missing"])
def test_refuses_wrong_configuration_without_edits(tmp_path, config):
    project = fixture(tmp_path)
    original = project.read_bytes()
    with pytest.raises(ValueError, match="Debug/test|exactly one"):
        prepare.prepare(project, bridge(), config=config, apply=True)
    assert project.read_bytes() == original


def test_refuses_release_inheritance_and_console_project(tmp_path):
    project = fixture(tmp_path)
    original = project.read_text(encoding="utf-8-sig")
    project.write_text(original.replace("<Key>Cfg_2</Key><CfgParent>Base", "<Key>Cfg_2</Key><CfgParent>Cfg_1"))
    with pytest.raises(ValueError, match="Release inherits"):
        prepare.prepare(project, bridge(), apply=True)
    project.write_text(original.replace("<FrameworkType>VCL", "<FrameworkType>None"))
    with pytest.raises(ValueError, match="VCL or FMX"):
        prepare.prepare(project, bridge(), apply=True)
    project.write_text(original.replace("<AppType>Application", "<AppType>Library"))
    with pytest.raises(ValueError, match="host workflow"):
        prepare.prepare(project, bridge(), apply=True)


def test_refuses_incomplete_bridge_source(tmp_path):
    project = fixture(tmp_path)
    original = project.read_bytes()
    with pytest.raises(ValueError, match="vendor VCL and FMX"):
        prepare.prepare(project, tmp_path / "missing", apply=True)
    assert project.read_bytes() == original
