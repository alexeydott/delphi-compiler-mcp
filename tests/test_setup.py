import importlib.util
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from delphi_mcp_server.toolchain import Toolchain

REPO = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location(
    "setup_dependencies", REPO / "scripts/setup_dependencies.py"
)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def options(tmp_path, **values):
    result = dict(
        delphi_path=Toolchain().root,
        managed_root=tmp_path / "managed",
        sources_root=REPO.parent,
        lookup_home=None,
        lookup_library_database=None,
        update_lookup=False,
        autopilot_exe=None,
        refactoring_root=None,
        eurekalog_path=None,
        output=tmp_path / "installation.json",
        offline=True,
        managed_only=False,
        no_stdlib_index=True,
    )
    result.update(values)
    return SimpleNamespace(**result)


def test_dependency_detection_requires_complete_distribution(tmp_path):
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    (tmp_path / "one/a.exe").touch()
    for name in ("a.exe", "b.dll"):
        (tmp_path / "two" / name).touch()
    assert (
        setup.first_complete([tmp_path / "one", tmp_path / "two"], ["a.exe", "b.dll"])
        == (tmp_path / "two").resolve()
    )


def test_generated_resource_alias_preserves_source_and_existing_file(tmp_path):
    project = tmp_path / "my-project.dproj"
    project.touch()
    source = project.with_suffix(".dpr")
    text = "program my_project; {$R *.res} begin end."
    source.write_text(text, encoding="utf-8")
    project.with_suffix(".res").write_bytes(b"generated-resource")
    assert setup.resource_alias(project)
    assert (tmp_path / "my_project.res").read_bytes() == b"generated-resource"
    assert source.read_text(encoding="utf-8") == text
    (tmp_path / "my_project.res").write_bytes(b"preserved")
    assert not setup.resource_alias(project)
    assert (tmp_path / "my_project.res").read_bytes() == b"preserved"


@pytest.mark.asyncio
async def test_offline_checkout_never_creates_partial_sources(tmp_path):
    with pytest.raises(RuntimeError, match="Offline"):
        await setup.checkout("lookup", tmp_path, True, dict(os.environ))
    assert not (tmp_path / "sources").exists()


@pytest.mark.asyncio
async def test_managed_checkout_refuses_unrelated_existing_directory(
    tmp_path, monkeypatch
):
    revision = "a" * 40
    monkeypatch.setitem(setup.SOURCES, "lookup", (setup.SOURCES["lookup"][0], revision))
    source = tmp_path / "sources" / ("lookup-" + revision[:12])
    source.mkdir(parents=True)
    (source / "keep.txt").write_text("preserve")
    with pytest.raises(RuntimeError, match="Preserving unexpected"):
        await setup.checkout("lookup", tmp_path, False, dict(os.environ))
    assert (source / "keep.txt").read_text() == "preserve"


@pytest.mark.asyncio
async def test_lookup_main_is_resolved_once_to_an_immutable_recorded_commit(
    tmp_path, monkeypatch
):
    import json

    revision = "a" * 40
    remote = AsyncMock(return_value=(0, revision + "\trefs/heads/main\n"))
    monkeypatch.setitem(setup.SOURCES, "lookup", (setup.SOURCES["lookup"][0], "main"))
    monkeypatch.setattr(setup, "run_process", remote)
    assert await setup.resolved_revision("lookup", tmp_path, False, {}) == revision
    assert await setup.resolved_revision("lookup", tmp_path, True, {}) == revision
    remote.assert_awaited_once()
    entry = json.loads((tmp_path / "source-lock.json").read_text())["lookup"]
    assert entry == {
        "url": "https://github.com/alexeydott/delphi-lookup",
        "ref": "main",
        "commit": revision,
    }


@pytest.mark.asyncio
async def test_lookup_resolution_failure_preserves_previous_source_lock(
    tmp_path, monkeypatch
):
    lock = tmp_path / "source-lock.json"
    monkeypatch.setitem(setup.SOURCES, "lookup", (setup.SOURCES["lookup"][0], "main"))
    lock.write_text("{}")
    monkeypatch.setattr(
        setup, "run_process", AsyncMock(return_value=(1, "remote failure"))
    )
    with pytest.raises(RuntimeError, match="Cannot resolve"):
        await setup.resolved_revision("lookup", tmp_path, False, {})
    assert lock.read_text() == "{}"
    with pytest.raises(RuntimeError, match="Offline"):
        await setup.resolved_revision("lookup", tmp_path, True, {})


@pytest.mark.asyncio
async def test_setup_reuses_existing_tools_without_network_or_library_writes(
    tmp_path, monkeypatch
):
    lookup = Toolchain().root / "tools/delphi-lookup"
    database = lookup / "delphi_symbols.db"
    before = database.stat().st_mtime_ns
    parent_environment = dict(os.environ)
    fetch = AsyncMock(side_effect=AssertionError("Network fetch must not occur"))
    monkeypatch.setattr(setup, "checkout", fetch)
    report = await setup.configure(options(tmp_path, lookup_home=lookup))
    assert report["components"]["lookup"]["status"] == "ready"
    assert report["components"]["autopilot"]["status"] == "ready"
    assert report["components"]["eurekalog"]["status"] == "ready"
    assert report["ide_version"] == "23.0"
    assert database.stat().st_mtime_ns == before
    assert dict(os.environ) == parent_environment
    fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_offline_components_are_explicit(tmp_path):
    report = await setup.configure(
        options(
            tmp_path,
            managed_only=True,
            sources_root=tmp_path / "empty",
            refactoring_root=tmp_path / "no-reference",
            eurekalog_path=tmp_path / "no-eureka",
        )
    )
    assert report["components"]["lookup"]["status"] == "unavailable"
    assert report["components"]["autopilot"]["status"] == "unavailable"
    assert "Offline" in report["components"]["lookup"]["reason"]
    assert report["components"]["native_lsp"]["status"] == "ready"


@pytest.mark.asyncio
async def test_wrong_explicit_tool_path_never_silently_falls_back(tmp_path):
    with pytest.raises(ValueError, match="Explicit lookup"):
        await setup.configure(options(tmp_path, lookup_home=tmp_path / "wrong"))


async def test_changed_managed_lookup_cannot_replace_an_existing_profile(tmp_path):
    import json

    home = tmp_path / "modified managed lookup"
    home.mkdir()
    for name in (
        "delphi-lookup.exe",
        "delphi-indexer.exe",
        "delphi-lsp-server.exe",
        "sqlite3.dll",
        "vec0.dll",
    ):
        (home / name).touch()
    (home / "build-manifest.json").write_text(
        json.dumps(
            {
                "source_revision": "a" * 40,
                "parser_revision": setup.LOOKUP_AST_REVISION,
                "files": {},
            }
        )
    )
    args = options(tmp_path, lookup_home=home)
    args.output.write_text("preserve previous profile")
    with pytest.raises(RuntimeError, match="activation refused"):
        await setup.configure(args)
    assert args.output.read_text() == "preserve previous profile"


async def test_incomplete_active_managed_lookup_does_not_fall_back(
    tmp_path, monkeypatch
):
    import json

    home = tmp_path / "incomplete managed lookup"
    home.mkdir()
    (home / "build-manifest.json").write_text(
        json.dumps(
            {
                "source_revision": setup.SOURCES["lookup"][1],
                "parser_revision": setup.LOOKUP_AST_REVISION,
                "files": {},
            }
        )
    )
    args = options(tmp_path)
    monkeypatch.setattr(
        setup,
        "installed_configuration",
        lambda: {
            "delphi_root": str(args.delphi_path),
            "components": {"lookup": {"home": str(home)}},
        },
    )
    with pytest.raises(RuntimeError, match="payload changed"):
        await setup.configure(args)
    assert not args.output.exists()


def test_ide_version_is_independent_of_installation_folder_name(tmp_path):
    root = tmp_path / "My chosen Delphi folder"
    (root / "bin").mkdir(parents=True)
    (root / "bin/rsvars.bat").write_text(
        "@SET BDSCOMMONDIR=C:\\Public\\Embarcadero\\Studio\\23.0\n"
    )
    assert Toolchain(root).ide_version == "23.0"


def test_installer_rejects_wrong_ide_before_writing_settings(tmp_path):
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(REPO / "scripts/install.ps1"),
            "-DelphiPath",
            str(tmp_path),
            "-NoRegisterCodex",
            "-Offline",
        ],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0 and b"23.0" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_installed_selection_and_explicit_overrides(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("DELPHI_PATH", raising=False)
    chosen = tmp_path / "Chosen IDE"
    profile = tmp_path / "delphi-compiler-mcp/active-installation.json"
    profile.parent.mkdir()
    profile.write_text(json.dumps({"delphi_root": str(chosen)}), encoding="utf-8")
    assert Toolchain().root == chosen
    assert Toolchain(tmp_path / "Explicit IDE").root == tmp_path / "Explicit IDE"
    monkeypatch.setenv("DELPHI_PATH", str(tmp_path / "Environment IDE"))
    assert Toolchain().root == tmp_path / "Environment IDE"


def test_invalid_installed_selection_never_falls_back_to_author_machine(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("DELPHI_PATH", raising=False)
    profile = tmp_path / "delphi-compiler-mcp/active-installation.json"
    profile.parent.mkdir()
    profile.write_text('{"delphi_root":"relative-ide"}', encoding="utf-8")
    with pytest.raises(ValueError, match="absolute"):
        Toolchain()


def test_installed_companion_paths_follow_the_selected_machine(tmp_path, monkeypatch):
    import json

    from delphi_mcp_server.server import DelphiMCPServer

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for name in (
        "DELPHI_PATH",
        "AUTOPILOT_MCP_EXE",
        "EUREKALOG_PATH",
        "DELPHI_LOOKUP_HOME",
    ):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "Different IDE installation"
    (root / "bin").mkdir(parents=True)
    (root / "bin/rsvars.bat").write_text("@SET BDSCOMMONDIR=C:\\Public\\Studio\\23.0\n")
    profile = tmp_path / "delphi-compiler-mcp/active-installation.json"
    profile.parent.mkdir()
    profile.write_text(
        json.dumps(
            {
                "delphi_root": str(root),
                "components": {
                    "lookup": {"home": str(tmp_path / "lookup")},
                    "autopilot": {"executable": str(tmp_path / "autopilot.exe")},
                    "eurekalog": {"root": str(tmp_path / "eureka")},
                },
            }
        ),
        encoding="utf-8",
    )
    server = DelphiMCPServer()
    assert server.toolchain.root == root and server.debugger.version == "23.0"
    assert server.lsp.lookup_home == tmp_path / "lookup"
    assert server.gui.executable == tmp_path / "autopilot.exe"
    assert server.eurekalog.root == tmp_path / "eureka"
