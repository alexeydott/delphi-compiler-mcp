"""Exercise literal profile paths and scoped global instruction deployment."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = load("lookup_skill_installer", ROOT / "scripts/install_skill.py")
checker = load("lookup_paths", ROOT / "skills/delphi-lookup/scripts/lookup_paths.py")


@pytest.fixture
def installation(tmp_path):
    home = tmp_path / "managed tools"
    home.mkdir()
    for name in ("delphi-lookup.exe", "delphi-indexer.exe"):
        (home / name).write_bytes(b"test placeholder; never executed")
    library = tmp_path / "separate library.db"
    library.write_bytes(b"test placeholder; never opened")
    profile = tmp_path / "installation.json"
    profile.write_text(
        json.dumps(
            {
                "delphi_root": str(tmp_path / "Selected IDE"),
                "components": {
                    "lookup": {"home": str(home), "library_database": str(library)}
                },
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "mcp_config.json"
    config.write_text('{"mcpServers":{}}')
    return profile, config, home, library


def test_profile_paths_ignore_redirected_shell_environment(
    installation, monkeypatch, tmp_path
):
    profile, _, home, library = installation
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "#!sandbox.fake"))
    result = checker.inspect(profile)
    assert result["success"]
    assert result["lookup_home"] == str(home)
    assert result["database"] == str(library)
    assert result["search_argv"] == [
        str(home / "delphi-lookup.exe"),
        "TStringList",
        "--no-config",
        "--database",
        str(library),
        "-n",
        "10",
    ]
    assert not (tmp_path / "#!sandbox.fake").exists()


def test_missing_project_database_never_substitutes_library(installation, tmp_path):
    profile, _, _, library = installation
    missing = tmp_path / "not indexed" / "symbols.db"
    result = checker.inspect(profile, missing, "CheckPending")
    assert not result["success"]
    assert result["problems"] == [{"code": "database_missing", "path": str(missing)}]
    assert result["database"] != str(library)
    assert str(missing) in result["search_argv"]
    assert not missing.parent.exists()


def test_missing_explicit_profile_does_not_fall_back(installation, tmp_path):
    missing = tmp_path / "missing-profile.json"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "skills/delphi-lookup/scripts/lookup_paths.py"),
            "--profile",
            str(missing),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert not json.loads(result.stdout)["success"]
    assert not missing.exists()


def test_relative_db_is_rejected(installation):
    with pytest.raises(ValueError, match="absolute literal"):
        checker.inspect(installation[0], Path("relative/symbols.db"))


def test_missing_executable_is_reported(installation):
    profile, _, home, _ = installation
    (home / "delphi-indexer.exe").unlink()
    result = checker.inspect(profile)
    assert not result["success"]
    assert result["problems"][0]["code"] == "executable_missing"


def test_lookup_skill_deployment_and_default_adjacent_profile(installation, tmp_path):
    profile, config, _, library = installation
    destination = tmp_path / "installed skill"
    result = installer.install(ROOT, destination, profile, config, "delphi-lookup")
    assert result["local_links"] > 80
    assert not list(destination.rglob("*.pyc"))
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path / "#!sandbox.other")}
    process = subprocess.run(
        [sys.executable, str(destination / "scripts/lookup_paths.py")],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=10,
    )
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["database"] == str(library)
    assert installer.verify_links(destination)["local_links"] > 80


def test_global_section_upgrade_preserves_other_instructions_and_backup(
    installation, tmp_path
):
    profile, config, _, _ = installation
    destination = tmp_path / "installed"
    installer.install(ROOT, destination, profile, config, "delphi-lookup")
    global_file = tmp_path / "AGENTS.md"
    prefix = "# Global rules\n\nUnrelated rule.\n\n"
    suffix = "## GUI testing\n\nPreserve this rule.\n"
    original = (
        prefix + "## Delphi/Pascal: delphi-lookup\n\nOld instructions.\n\n" + suffix
    )
    global_file.write_text(original, encoding="utf-8")
    report = installer.update_global_agents(global_file, destination)
    updated = global_file.read_text(encoding="utf-8")
    assert updated.startswith(prefix) and updated.endswith(suffix)
    assert str(destination) in updated and "{{LOOKUP_SKILL}}" not in updated
    assert Path(report["backup"]).read_text(encoding="utf-8") == original
    assert installer.update_global_agents(global_file, destination)["changed"] is False


def test_ambiguous_global_sections_are_preserved(installation, tmp_path):
    profile, config, _, _ = installation
    destination = tmp_path / "installed"
    installer.install(ROOT, destination, profile, config, "delphi-lookup")
    global_file = tmp_path / "AGENTS.md"
    original = (
        "## Delphi/Pascal: delphi-lookup\nA\n## Delphi/Pascal: delphi-lookup\nB\n"
    )
    global_file.write_text(original)
    with pytest.raises(ValueError, match="ambiguous"):
        installer.update_global_agents(global_file, destination)
    assert global_file.read_text() == original
