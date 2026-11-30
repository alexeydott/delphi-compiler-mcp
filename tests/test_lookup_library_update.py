"""Real small library refreshes exercise migration, backup and failed publication."""

import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from delphi_mcp_server.lsp import LspBridge
from delphi_mcp_server.toolchain import Toolchain

spec = importlib.util.spec_from_file_location(
    "update_lookup_library",
    Path(__file__).parents[1] / "scripts/update_lookup_library.py",
)
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


async def library_fixture(tmp_path):
    source = tmp_path / "library source"
    source.mkdir()
    unit = source / "LibraryProbe.pas"
    unit.write_text(
        "unit LibraryProbe; interface type TBeforeRefresh = class end; implementation end."
    )
    database = tmp_path / "installation" / "delphi_symbols.db"
    database.parent.mkdir()
    bridge = LspBridge(Toolchain())
    result = await bridge.index(source, database)
    assert result["success"], result
    config = tmp_path / "sources.json"
    config.write_text(
        json.dumps(
            {"schemaVersion": 1, "roots": [{"path": str(source), "category": "stdlib"}]}
        )
    )
    return bridge, unit, database, config


async def test_library_refresh_migrates_copy_and_retains_previous_snapshot(tmp_path):
    bridge, unit, database, config = await library_fixture(tmp_path)
    with closing(sqlite3.connect(database)) as db:
        db.execute("UPDATE metadata SET value='13' WHERE key='index_format'")
        db.commit()
    unit.write_text(
        "unit LibraryProbe; interface type TAfterRefresh = class end; implementation end."
    )
    preview = updater.update(
        bridge.lookup_home, database, config, bridge.toolchain.root, inventory_only=True
    )
    assert preview["status"] == "inventory"
    with closing(sqlite3.connect(database)) as db:
        assert (
            db.execute(
                "select value from metadata where key='index_format'"
            ).fetchone()[0]
            == "13"
        )
    result = updater.update(bridge.lookup_home, database, config, bridge.toolchain.root)
    assert result["status"] == "completed"
    with closing(sqlite3.connect(database)) as db:
        assert (
            db.execute(
                "select value from metadata where key='index_format'"
            ).fetchone()[0]
            == "14"
        )
        assert db.execute(
            "select name from symbols where name='TAfterRefresh'"
        ).fetchone()
        assert not db.execute(
            "select name from symbols where name='TBeforeRefresh'"
        ).fetchone()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with closing(sqlite3.connect(result["backup"])) as db:
        assert db.execute(
            "select name from symbols where name='TBeforeRefresh'"
        ).fetchone()
    coverage = json.loads(
        (Path(result["report_directory"]) / "coverage.json").read_text()
    )
    assert coverage["fts_integrity"] == "ok" and not coverage["without_symbols"]


async def test_failed_library_index_never_replaces_live_database(tmp_path, monkeypatch):
    bridge, unit, database, config = await library_fixture(tmp_path)
    before = database.read_bytes()
    monkeypatch.setattr(
        updater,
        "subprocess",
        SimpleNamespace(
            STDOUT=updater.subprocess.STDOUT,
            run=lambda *args, **kwargs: SimpleNamespace(returncode=91),
        ),
    )
    with pytest.raises(RuntimeError, match="91"):
        updater.update(bridge.lookup_home, database, config, bridge.toolchain.root)
    assert database.read_bytes() == before
    latest = json.loads(
        (database.parent / "local-index/mcp-latest-update.json").read_text()
    )
    assert (
        latest["status"] == "failed"
        and Path(latest["report_directory"], "working.db").exists()
    )


async def test_library_updater_refuses_wrong_database_and_extensions(tmp_path):
    bridge, unit, database, config = await library_fixture(tmp_path)
    with pytest.raises(ValueError, match="existing shared"):
        updater.update(
            bridge.lookup_home, tmp_path / "project.db", config, bridge.toolchain.root
        )
    with pytest.raises(ValueError, match="extensions"):
        updater.update(
            bridge.lookup_home,
            database,
            config,
            bridge.toolchain.root,
            extensions="pas,exe",
        )


async def test_open_reader_blocks_publication_and_preserves_live_symbols(tmp_path):
    bridge, unit, database, config = await library_fixture(tmp_path)
    unit.write_text(
        "unit LibraryProbe; interface type TAfterRefresh = class end; implementation end."
    )
    with closing(sqlite3.connect(database)) as reader:
        assert reader.execute(
            "select name from symbols where name='TBeforeRefresh'"
        ).fetchone()
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            updater.update(bridge.lookup_home, database, config, bridge.toolchain.root)
        assert reader.execute(
            "select name from symbols where name='TBeforeRefresh'"
        ).fetchone()
        assert not reader.execute(
            "select name from symbols where name='TAfterRefresh'"
        ).fetchone()
