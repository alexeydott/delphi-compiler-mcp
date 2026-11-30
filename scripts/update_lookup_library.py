"""Refresh the existing shared DB with the selected managed lookup, retaining a backup.

The pinned vendor implements source selection, fallback coverage, integrity checks
and rollback publication. This adapter separates executable and database homes.
Private configuration, inventory and reports remain beside the database.
"""

import argparse
import importlib.util
import json
import msvcrt
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from pathlib import Path

from delphi_mcp_server.toolchain import Toolchain, installed_configuration

_bootstrap_spec = importlib.util.spec_from_file_location(
    "lookup_update_bootstrap", Path(__file__).with_name("setup_dependencies.py")
)
_bootstrap = importlib.util.module_from_spec(_bootstrap_spec)
_bootstrap_spec.loader.exec_module(_bootstrap)


def update(
    home,
    database,
    config,
    delphi_root,
    *,
    force=True,
    inventory_only=False,
    extensions="pas",
):
    home, database, config = home.resolve(), database.resolve(), config.resolve()
    _bootstrap.validate_lookup_manifest(home)
    if database.name != "delphi_symbols.db" or not database.is_file():
        raise ValueError(
            "Select the existing shared delphi_symbols.db; project DBs use the separate indexing workflow"
        )
    suffixes = [value.strip().lower() for value in extensions.split(",")]
    if not suffixes or any(
        value not in {"pas", "inc", "dpr", "dpk", "lpr", "pp"} for value in suffixes
    ):
        raise ValueError("Invalid Pascal extensions")
    spec = importlib.util.spec_from_file_location(
        "lookup_library_updater", home / "Tools/index-local-sources.py"
    )
    vendor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vendor)
    vendor.ROOTS = vendor.load_roots(config)
    vendor.INSTALL = database.parent
    state = database.parent / "local-index"
    state.mkdir(exist_ok=True)
    # Share the official updater's lock, even when executables live elsewhere.
    with (state / "update.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError(
                "Another local index update is already running"
            ) from None
        try:
            vendor.STATE = state / (
                "mcp-update-"
                + time.strftime("%Y%m%d-%H%M%S")
                + "-"
                + uuid.uuid4().hex[:8]
            )
            roots, manifest = vendor.prepare(suffixes)
            progress = {
                "status": "inventory" if inventory_only else "running",
                "completed": [],
                "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                "lookup_home": str(home),
                "database": str(database),
                "config": str(config),
                "report_directory": str(vendor.STATE),
            }
            if inventory_only:
                vendor.write_json(vendor.STATE / "progress.json", progress)
                return progress
            env = dict(Toolchain(delphi_root).environment())
            for key in ("EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"):
                env.pop(key, None)
            env["DELPHI_LOOKUP_FILE_LIST"] = str(manifest)
            working = vendor.STATE / "working.db"
            with closing(
                sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
            ) as source:
                with closing(sqlite3.connect(working)) as destination:
                    source.backup(destination)
            try:
                for index, root in enumerate(roots, 1):
                    if not root["files"]:
                        continue
                    progress["current"] = root["path"]
                    vendor.write_json(vendor.STATE / "progress.json", progress)
                    log = vendor.STATE / f"root-{index:03d}.log"
                    command = [
                        str(home / "delphi-indexer.exe"),
                        root["path"],
                        "--no-config",
                        "--database",
                        str(working),
                        "--category",
                        root["category"],
                        "--extensions",
                        ",".join(suffixes),
                    ]
                    if force:
                        command.append("--force")
                    print(
                        f"Indexing root {index}/{len(roots)}: {len(root['files'])} selected inputs",
                        flush=True,
                    )
                    with log.open("wb") as output:
                        result = subprocess.run(
                            command,
                            cwd=home,
                            env=env,
                            stdout=output,
                            stderr=subprocess.STDOUT,
                        )
                    if result.returncode:
                        raise RuntimeError(
                            f"Indexer exited {result.returncode}; see {log}"
                        )
                    progress["completed"].append(
                        {"path": root["path"], "log": str(log)}
                    )
                vendor.publish_working(roots, progress)
            except BaseException as error:
                progress.update(status="failed", error=str(error))
                raise
            finally:
                vendor.write_json(vendor.STATE / "progress.json", progress)
                vendor.write_json(state / "mcp-latest-update.json", progress)
            return progress
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    profile = installed_configuration()
    lookup = profile.get("components", {}).get("lookup", {})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lookup-home", type=Path, default=lookup.get("home"))
    parser.add_argument("--database", type=Path, default=lookup.get("library_database"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--delphi-path", type=Path, default=profile.get("delphi_root"))
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--extensions", default="pas")
    args = parser.parse_args()
    if not args.lookup_home or not args.database or not args.delphi_path:
        parser.error(
            "Select the installed lookup home, shared database and Delphi root"
        )
    config = args.config or args.database.parent / "local-index/sources.json"
    result = update(
        args.lookup_home,
        args.database,
        config,
        args.delphi_path,
        force=not args.incremental,
        inventory_only=args.inventory_only,
        extensions=args.extensions,
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
