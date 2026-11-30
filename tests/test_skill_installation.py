"""Exercise the real skill deployment stage on clean and pre-rename installations."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "skill_installer", ROOT / "scripts/install_skill.py"
)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


@pytest.fixture
def package(tmp_path):
    source = tmp_path / "source checkout"
    for name in ("README.md", "AGENTS.md", "LICENSE"):
        source.mkdir(exist_ok=True)
        shutil.copy2(ROOT / name, source / name)
    shutil.copytree(ROOT / "docs", source / "docs")
    shutil.copytree(ROOT / "skills", source / "skills")
    # A local translation must never become part of the installed references.
    (source / "docs/PRIVATE.ru.md").write_bytes(b"local original")
    profile = tmp_path / "installation.json"
    profile.write_text(
        json.dumps(
            {
                "delphi_root": str(tmp_path / "Chosen IDE"),
                "components": {
                    "lookup": {"home": str(tmp_path / "Lookup installation")},
                    "autopilot": {"source_root": str(tmp_path / "Autopilot source")},
                },
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "client config.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "delphi-compiler-mcp": {
                        "command": "selected-python.exe",
                        "args": [
                            "-m",
                            "delphi_mcp_server.main",
                            "--bridge-dir",
                            "chosen bridge directory",
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    return source, tmp_path / "installed skill", profile, config


def test_upgrade_retires_owned_legacy_guides_and_preserves_other_files(package):
    source, destination, profile, config = package
    docs = destination / "references/docs"
    docs.mkdir(parents=True)
    for name in installer.LEGACY_GUIDES:
        (docs / (name + "_RU.md")).write_text("stale generated guide")
    (docs / "personal.md").write_text("user notes")
    (docs / "local.ru.md").write_bytes(b"retained local original")
    result = installer.install(source, destination, profile, config)
    assert len(result["removed_legacy"]) == 6
    assert not list(docs.glob("*_RU.md"))
    assert (docs / "personal.md").read_text() == "user notes"
    assert (docs / "local.ru.md").read_bytes() == b"retained local original"
    assert not (docs / "PRIVATE.ru.md").exists()
    assert (destination / "references/LICENSE").read_bytes() == (
        source / "LICENSE"
    ).read_bytes()
    assert (
        destination / "references/INSTALLATION.json"
    ).read_bytes() == profile.read_bytes()
    assert (
        destination / "references/mcp_config.json"
    ).read_bytes() == config.read_bytes()
    text = (destination / "references/AGENTS.md").read_text(encoding="utf-8")
    assert str(profile.parent / "Lookup installation") in text
    assert r"D:\Embarcadero RAD Studio\23.0" not in text
    assert "../../AGENTS.md" not in (destination / "SKILL.md").read_text()
    assert installer.verify_links(destination)["local_links"] >= 80
    repeated = installer.install(source, destination, profile, config)
    assert repeated["removed_legacy"] == []


@pytest.mark.parametrize(
    "link",
    [
        "missing.md",
        "references/AGENTS.md#missing-heading",
        "references/docs/DPT_RU.md",
        "../outside.md",
    ],
)
def test_broken_payload_links_do_not_modify_existing_installation(package, link):
    source, destination, profile, config = package
    destination.mkdir()
    (destination / "SKILL.md").write_text("existing skill")
    stale = destination / "references/docs/DPT_RU.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("existing legacy guide")
    entry = source / "skills/delphi-compiler-mcp/SKILL.md"
    entry.write_text(entry.read_text() + f"\n[broken]({link})\n")
    with pytest.raises(ValueError, match="Broken installed skill links"):
        installer.install(source, destination, profile, config)
    assert (destination / "SKILL.md").read_text() == "existing skill"
    assert stale.read_text() == "existing legacy guide"
    assert not (destination / "references/LICENSE").exists()


def test_destination_junction_cannot_write_or_delete_outside_skill(package, tmp_path):
    source, destination, profile, config = package
    outside = tmp_path / "outside skill"
    outside.mkdir()
    (outside / "DPT_RU.md").write_text("preserve outside file")
    target = destination / "references/docs"
    target.parent.mkdir(parents=True)
    if os.name == "nt":
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(target), str(outside)],
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr
    else:
        target.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        installer.install(source, destination, profile, config)
    assert (outside / "DPT_RU.md").read_text() == "preserve outside file"
    assert not (outside / "DPT.md").exists()
    assert not (destination / "SKILL.md").exists()


def test_skill_stage_cli_and_read_only_link_verification(package):
    source, destination, profile, config = package
    command = [
        sys.executable,
        str(ROOT / "scripts/install_skill.py"),
        "--repo-root",
        str(source),
        "--destination",
        str(destination),
        "--profile",
        str(profile),
        "--client-config",
        str(config),
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", timeout=20
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["local_links"] >= 80
    result = subprocess.run(
        [*command[:2], "--destination", str(destination), "--verify-only"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["markdown_files"] >= 15


def test_explicit_companion_path_is_not_rewritten_a_second_time(package):
    source, destination, profile, config = package
    data = json.loads(profile.read_text())
    lookup = r"D:\Embarcadero RAD Studio\23.0\tools\chosen-lookup"
    data["components"]["lookup"]["home"] = lookup
    profile.write_text(json.dumps(data))
    installer.install(source, destination, profile, config)
    text = (destination / "references/AGENTS.md").read_text(encoding="utf-8")
    assert lookup in text
    assert str(profile.parent / "Chosen IDE") in text


def test_verify_only_reports_stale_names_and_missing_installed_license(package):
    source, destination, profile, config = package
    installer.install(source, destination, profile, config)
    command = [
        sys.executable,
        str(ROOT / "scripts/install_skill.py"),
        "--destination",
        str(destination),
        "--verify-only",
    ]
    old = destination / "references/docs/DPT_RU.md"
    old.write_text("stale generated guide")
    result = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", timeout=20
    )
    assert result.returncode != 0 and "DPT_RU.md" in result.stderr
    old.unlink()
    (destination / "references/LICENSE").unlink()
    result = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", timeout=20
    )
    assert result.returncode != 0 and "LICENSE (missing file)" in result.stderr
