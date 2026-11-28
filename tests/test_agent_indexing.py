"""The documented CLI route uses a separate DB and needs no embedding service."""

import os
import sqlite3
from pathlib import Path

from delphi_mcp_server.toolchain import installed_configuration, run_process


async def test_isolated_cli_index_refresh_and_search(tmp_path):
    profile = installed_configuration()
    home = Path(profile["components"]["lookup"]["home"])
    workspace = tmp_path / "source with spaces"
    workspace.mkdir()
    (workspace / "NavigationProbe.pas").write_text(
        "unit NavigationProbe; interface type TAgentNavigationProbe = class "
        "public procedure Investigate; end; implementation "
        "procedure TAgentNavigationProbe.Investigate; begin end; end."
    )
    database = tmp_path / "private index" / "symbols.db"
    database.parent.mkdir()
    env = dict(os.environ)
    for key in ("EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"):
        env.pop(key, None)
    command = [str(home / "delphi-indexer.exe"), str(workspace), "--no-config",
               "--database", str(database), "--category", "user"]
    for _ in range(2):
        code, output = await run_process(command, workspace, env, 30)
        assert code == 0 and database.stat().st_size > 0, output
        code, found = await run_process(
            [str(home / "delphi-lookup.exe"), "TAgentNavigationProbe", "--database", str(database), "-n", "5"],
            workspace, env, 15,
        )
        assert code == 0 and "TAgentNavigationProbe" in found and "NavigationProbe.pas" in found, found
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
