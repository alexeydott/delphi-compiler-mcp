import os
from pathlib import Path

import pytest

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import DEFAULT_DELPHI, Toolchain, run_process


def test_explicit_installation_never_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(DEFAULT_DELPHI / "bin"))
    with pytest.raises(FileNotFoundError):
        Toolchain(tmp_path).compiler("Win32")


def test_rejects_unknown_platform():
    with pytest.raises(ValueError):
        Toolchain().compiler("Android")


def test_parent_environment_is_unchanged(monkeypatch):
    monkeypatch.setenv("BDS", r"D:\Embarcadero RAD Studio\37.0")
    monkeypatch.setenv("BDSLIB", r"D:\Embarcadero RAD Studio\37.0\lib")
    monkeypatch.setenv("DCC_UnitSearchPath", "foreign")
    monkeypatch.setenv("MSBuildExtensionsPath", "foreign")
    monkeypatch.setenv(
        "PATH",
        str(DEFAULT_DELPHI.parent / "37.0/bin") + os.pathsep + os.environ["PATH"],
    )
    before = dict(os.environ)
    env = Toolchain(DEFAULT_DELPHI).environment()
    assert Path(env["BDS"]) == DEFAULT_DELPHI
    assert "37.0" not in env["PATH"]
    assert "DCC_UNITSEARCHPATH" not in env
    assert "MSBUILDEXTENSIONSPATH" not in env
    assert dict(os.environ) == before


@pytest.mark.parametrize("foreign_root", [r"C:\Custom IDE", r"E:\Pascal Legacy"])
def test_custom_registered_installation_is_removed_from_child_path(
    monkeypatch, foreign_root
):
    from delphi_mcp_server import toolchain

    foreign = Path(foreign_root)
    similar_but_unrelated = str(foreign) + "-utilities\\bin"
    monkeypatch.setattr(toolchain, "registered_ide_roots", lambda: [foreign])
    monkeypatch.setenv(
        "PATH",
        os.pathsep.join(
            [
                str(foreign / "bin"),
                '"' + str(foreign) + '"',
                similar_but_unrelated,
                os.environ["PATH"],
            ]
        ),
    )
    before = dict(os.environ)
    env = Toolchain(DEFAULT_DELPHI).environment()
    paths = [p.strip('"').casefold() for p in env["PATH"].split(os.pathsep)]
    assert str(foreign).casefold() not in paths
    assert str(foreign / "bin").casefold() not in paths
    assert similar_but_unrelated.casefold() in paths
    assert Path(env["BDS"]) == DEFAULT_DELPHI
    assert dict(os.environ) == before


def test_discovery_refuses_ambiguity(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "one.dproj").touch()
    (tmp_path / "two.dproj").touch()
    with pytest.raises(ValueError, match="explicit"):
        DelphiMCPServer().discover_project()


@pytest.mark.asyncio
async def test_build_timeout_terminates_owned_process(tmp_path):
    import sys

    with pytest.raises(TimeoutError):
        await run_process(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            tmp_path,
            dict(os.environ),
            0.1,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["Win32", "Win64"])
@pytest.mark.parametrize("config", ["Debug", "Release"])
async def test_real_direct_build_with_unicode_spaces_and_shell_characters(
    tmp_path, platform, config
):
    directory = tmp_path / "Проект & проверка"
    directory.mkdir()
    source = directory / "ExactTarget.dpr"
    source.write_text(
        "program ExactTarget; {$APPTYPE CONSOLE} uses System.SysUtils; begin Writeln('42'); end.",
        encoding="utf-8",
    )
    # The old implementation silently compiled the first neighbouring DPR.
    (directory / "AAAWrong.dpr").write_text("this is not Pascal")
    result = await DelphiMCPServer(DEFAULT_DELPHI)._compile_project(
        str(source), platform=platform, config=config, rebuild=True
    )
    assert result["success"], result
    exe = Path(result["output_dir"]) / "ExactTarget.exe"
    code, output = await run_process([str(exe)], directory, dict(os.environ), 10)
    assert code == 0 and output.strip() == "42"


@pytest.mark.asyncio
async def test_real_compiler_error_is_reported(tmp_path):
    source = tmp_path / "Broken.dpr"
    source.write_text("program Broken; begin UnknownIdentifier; end.")
    result = await DelphiMCPServer(DEFAULT_DELPHI)._compile_project(str(source))
    assert not result["success"]
    assert any("E2003" in d for d in result["diagnostics"])
    assert "UnknownIdentifier" in Path(result["log"]).read_text(encoding="utf-8")
