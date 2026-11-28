"""Locate companions or build pinned upstream sources in a private installation directory."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path

from delphi_mcp_server.eurekalog import pe_platform
from delphi_mcp_server.toolchain import Toolchain, run_process

SOURCES = {
    "lookup": (
        "https://github.com/alexeydott/delphi-lookup",
        "main",
    ),
    "autopilot": (
        "https://github.com/GabrielOnDelphi/Autopilot-for-Delphi",
        "9b126dfddfb8d3edfeab7770855fb3aa57da4d79",
    ),
    "refactoring_light": (
        "https://github.com/alexeydott/DelphiRefactoringLight",
        "33ce32590e96771b0c42562f403cf50910a7d40d",
    ),
}


def first_complete(candidates, files):
    return next(
        (
            p.resolve()
            for p in candidates
            if all((p / name).is_file() for name in files)
        ),
        None,
    )


async def resolved_revision(name, managed, offline, env):
    url, revision = SOURCES[name]
    if re.fullmatch(r"[0-9a-f]{40}", revision):
        return revision
    lock = managed / "source-lock.json"
    entries = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else {}
    if offline:
        entry = entries.get(name, {})
        if (
            entry.get("url") != url
            or entry.get("ref") != revision
            or not re.fullmatch(r"[0-9a-f]{40}", entry.get("commit", ""))
        ):
            raise RuntimeError(
                f"Offline: missing resolved {name} {revision}; obtain it from {url}"
            )
        return entry["commit"]
    code, output = await run_process(
        [shutil.which("git") or "git", "ls-remote", url, "refs/heads/" + revision],
        managed,
        env,
        60,
    )
    commit = output.split()[0] if output.split() else ""
    if code or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError(f"Cannot resolve {name} {revision}: {output[-1000:]}")
    entries[name] = {"url": url, "ref": revision, "commit": commit}
    temporary = lock.with_name(lock.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    temporary.replace(lock)
    return commit


async def checkout(name, managed, offline, env):
    url, _ = SOURCES[name]
    revision = await resolved_revision(name, managed, offline, env)
    folder = managed / "sources" / (name + "-" + revision[:12])
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Git is required to fetch missing companion sources")
    if (folder / ".git").is_dir():
        code, current = await run_process(
            [git, "-C", str(folder), "rev-parse", "HEAD"], managed, env, 20
        )
        if code == 0 and current.strip() == revision:
            code, _ = await run_process(
                [git, "-C", str(folder), "diff", "--quiet", "HEAD"], managed, env, 20
            )
            if code == 0:
                return folder
        raise RuntimeError(f"Managed checkout was changed; preserving it: {folder}")
    if offline:
        raise RuntimeError(f"Offline: missing {name}; obtain it from {url}")
    if folder.exists():
        raise RuntimeError(f"Preserving unexpected existing directory: {folder}")
    folder.mkdir(parents=True)
    for arguments in (
        ["init", str(folder)],
        ["-C", str(folder), "remote", "add", "origin", url],
        ["-C", str(folder), "fetch", "--depth=1", "origin", revision],
        ["-C", str(folder), "checkout", "--detach", revision],
        ["-C", str(folder), "submodule", "update", "--init", "--recursive"],
    ):
        code, output = await run_process([git, *arguments], managed, env, 180)
        if code:
            raise RuntimeError(output[-4000:])
    return folder


async def build(toolchain, project, output, platform):
    output.mkdir(parents=True, exist_ok=True)
    env = toolchain.environment()
    command = [
        str(toolchain.msbuild(env)),
        str(project),
        "/t:Build",
        "/nologo",
        "/v:minimal",
        "/nr:false",
        "/p:Config=Release",
        "/p:Platform=" + platform,
        "/p:BDS=" + str(toolchain.root),
    ]
    command += [
        f"/p:DCC_{kind}Output={output}" for kind in ("Exe", "Dcu", "Dcp", "Bpl")
    ]
    code, log = await run_process(command, project.parent, env, 300)
    # This pinned upstream uses hyphenated project files and underscored Pascal
    # program identifiers. DCC expands {$R *.res} using the latter; MSBuild
    # generates the former. Supply a generated-resource alias without editing source.
    if code and "E1026" in log and resource_alias(project):
        code, retried = await run_process(command, project.parent, env, 300)
        log += "\nGenerated Pascal program resource alias; rebuilt.\n" + retried
    (output / (project.stem + "-build.log")).write_text(log, encoding="utf-8")
    if code:
        raise RuntimeError(
            f"{project.name}: build failed; see {output / (project.stem + '-build.log')}. "
            + log[-1500:]
        )


def resource_alias(project):
    source = project.with_suffix(".dpr")
    if not source.is_file():
        return False
    text = source.read_text(encoding="utf-8-sig")
    program = re.search(r"\bprogram\s+(\w+)\s*;", text, re.I)
    generated = project.with_suffix(".res")
    if not program or not re.search(r"\{\$R\s+\*\.res\s*\}", text, re.I):
        return False
    alias = project.parent / (program[1] + ".res")
    if alias.exists() or not generated.is_file():
        return False
    shutil.copy2(generated, alias)
    return True


async def configure(args):
    toolchain = Toolchain(args.delphi_path)
    env = toolchain.environment()
    managed = args.managed_root.resolve()
    managed.mkdir(parents=True, exist_ok=True)
    siblings = args.sources_root.resolve()
    key = hashlib.sha256(str(toolchain.root).casefold().encode()).hexdigest()[:12]
    report = {
        "schema": 1,
        "delphi_root": str(toolchain.root),
        "ide_version": toolchain.ide_version,
        "arguments": ["--delphi-path", str(toolchain.root)],
        "components": {},
    }
    components = report["components"]
    native = toolchain.root / "bin/DelphiLSP.exe"
    components["native_lsp"] = {
        "status": "ready" if native.is_file() else "missing",
        "executable": str(native),
    }
    files = [
        "delphi-lookup.exe",
        "delphi-indexer.exe",
        "delphi-lsp-server.exe",
        "sqlite3.dll",
        "vec0.dll",
    ]
    candidates = (
        [args.lookup_home]
        if args.lookup_home
        else (
            []
            if args.managed_only
            else [
                toolchain.root / "tools/delphi-lookup",
                siblings / "delphi-lookup/bin",
                siblings / "delphi-lookup/Release",
            ]
        )
    )
    lookup = first_complete(candidates, files)
    if args.lookup_home and lookup is None:
        raise ValueError(
            "Explicit lookup home must contain all three EXEs, sqlite3.dll and vec0.dll"
        )
    if args.autopilot_exe and not args.autopilot_exe.is_file():
        raise ValueError("Explicit Autopilot executable does not exist")
    try:
        acquisition = "existing"
        source_revision = None
        if not lookup:
            source = await checkout("lookup", managed, args.offline, env)
            acquisition = "managed_build"
            code, revision = await run_process(
                [shutil.which("git") or "git", "-C", str(source), "rev-parse", "HEAD"],
                managed,
                env,
                20,
            )
            if code or not re.fullmatch(r"[0-9a-f]{40}", revision.strip()):
                raise RuntimeError("Cannot identify managed lookup source revision")
            source_revision = revision.strip()
            lookup = managed / "bin" / ("lookup-" + key + "-" + source_revision[:12])
            if not first_complete([lookup], files):
                for project in ("delphi-lookup", "delphi-indexer", "delphi-lsp-server"):
                    await build(
                        toolchain, source / (project + ".dproj"), lookup, "Win64"
                    )
                for name in ("sqlite3.dll", "vec0.dll"):
                    shutil.copy2(source / "bin" / name, lookup / name)
                if (source / "LSP/delphi_lsp.py").is_file():
                    (lookup / "LSP").mkdir(exist_ok=True)
                    for python_file in (source / "LSP").glob("*.py"):
                        shutil.copy2(python_file, lookup / "LSP" / python_file.name)
        assert first_complete([lookup], files)
        assert all(pe_platform(lookup / name) == "Win64" for name in files[:3])
        components["lookup"] = {
            "status": "ready",
            "home": str(lookup),
            "library_database": str(lookup / "delphi_symbols.db"),
            "hybrid_available": (lookup / "LSP/delphi_lsp.py").is_file(),
            "source": SOURCES["lookup"][0],
            "acquisition": acquisition,
            "source_revision": source_revision,
        }
        database = lookup / "delphi_symbols.db"
        command = [
            str(lookup / "delphi-indexer.exe"),
            str(toolchain.root / "source"),
            "--no-config",
            "--database",
            str(database),
            "--category",
            "stdlib",
        ]
        components["lookup"]["library_index_command"] = command
        components["lookup"]["library_index"] = (
            "existing_preserved" if database.is_file() else "not_created"
        )
        if not database.exists() and not args.no_stdlib_index:
            index_env = dict(env)
            for key_name in ("EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"):
                index_env.pop(key_name, None)
            code, log = await run_process(command, lookup, index_env, 1800)
            log_path = lookup / "stdlib-index.log"
            log_path.write_text(log, encoding="utf-8")
            components["lookup"]["library_index"] = "created" if code == 0 else "failed"
            components["lookup"]["library_index_log"] = str(log_path)
        report["arguments"] += ["--lookup-home", str(lookup)]
    except Exception as error:
        components["lookup"] = {
            "status": "unavailable",
            "reason": str(error),
            "source": SOURCES["lookup"][0],
        }
    try:
        pilot_source = (
            None
            if args.managed_only
            else first_complete(
                [siblings / "delphi-autopilot"],
                ["Source/McpServer/Autopilot.Mcp.dproj"],
            )
        )
        if not pilot_source:
            pilot_source = await checkout("autopilot", managed, args.offline, env)
        executable = (
            args.autopilot_exe
            or pilot_source / "Source/McpServer/Win32_Release/Autopilot.Mcp.exe"
        )
        if not executable.is_file():
            output = managed / "bin" / ("autopilot-" + key)
            if not (output / "Autopilot.Mcp.exe").is_file():
                await build(
                    toolchain,
                    pilot_source / "Source/McpServer/Autopilot.Mcp.dproj",
                    output,
                    "Win32",
                )
            executable = output / "Autopilot.Mcp.exe"
        assert executable.is_file()
        components["autopilot"] = {
            "status": "ready",
            "executable": str(executable.resolve()),
            "source_root": str(pilot_source),
            "bridge_source": str(pilot_source / "Source/Bridge"),
        }
        report["arguments"] += ["--autopilot-exe", str(executable.resolve())]
    except Exception as error:
        components["autopilot"] = {
            "status": "unavailable",
            "reason": str(error),
            "source": SOURCES["autopilot"][0],
        }
    reference = args.refactoring_root or (
        managed / "missing-reference"
        if args.managed_only
        else siblings / "DelphiRefactoringLight"
    )
    if not reference.is_dir():
        try:
            reference = await checkout("refactoring_light", managed, args.offline, env)
        except Exception as error:
            components["refactoring_light"] = {
                "status": "optional_missing",
                "reason": str(error),
                "source": SOURCES["refactoring_light"][0],
            }
    if reference.is_dir():
        components["refactoring_light"] = {
            "status": "reference_source",
            "root": str(reference.resolve()),
            "note": "Optional IDE expert; not required by the native LSP bridge. See its README/installer for the selected IDE.",
        }
    eureka = args.eurekalog_path or siblings / "EurekaLog7"
    if (
        toolchain.ide_version == "23.0"
        and (eureka / "Packages/Studio29/ecc32.exe").is_file()
    ):
        components["eurekalog"] = {"status": "ready", "root": str(eureka.resolve())}
        report["arguments"] += ["--eurekalog-path", str(eureka.resolve())]
    elif (eureka / "Bin64/ThreadsSnapshot.exe").is_file() or (
        eureka / "Bin64/ModuleInformer.exe"
    ).is_file():
        components["eurekalog"] = {
            "status": "tools_only",
            "root": str(eureka.resolve()),
            "note": "Diagnostics available; compiler preparation requires licensed EurekaLog.",
        }
        report["arguments"] += ["--eurekalog-path", str(eureka.resolve())]
    else:
        components["eurekalog"] = {
            "status": "optional_missing",
            "source": "https://www.eurekalog.com/downloads_delphi",
            "note": "Install the vendor licensed product for compiler instrumentation; the free Tools Pack supplies diagnostics only.",
        }
    components["upstream_sources"] = {
        name: {"url": url, "revision": revision}
        for name, (url, revision) in SOURCES.items()
    }
    lock = managed / "source-lock.json"
    if lock.is_file():
        report["resolved_sources"] = json.loads(lock.read_text(encoding="utf-8"))
    destination = args.output or managed / ("dependencies-" + key + ".json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(destination),
                "components": {
                    k: v.get("status")
                    for k, v in components.items()
                    if k != "upstream_sources"
                },
            }
        )
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delphi-path", type=Path, required=True)
    parser.add_argument(
        "--sources-root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument(
        "--managed-root",
        type=Path,
        default=Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp/dependencies",
    )
    parser.add_argument("--lookup-home", type=Path)
    parser.add_argument("--autopilot-exe", type=Path)
    parser.add_argument("--refactoring-root", type=Path)
    parser.add_argument("--eurekalog-path", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--managed-only",
        action="store_true",
        help="Validate bootstrap without reusing sibling installations",
    )
    parser.add_argument(
        "--index-stdlib",
        dest="no_stdlib_index",
        action="store_false",
        help="Also build the initial full RTL/library index; may take a long time",
    )
    parser.add_argument(
        "--no-stdlib-index",
        action="store_true",
        default=True,
        help="Leave the initial full RTL index explicit (default); project indexing remains available",
    )
    asyncio.run(configure(parser.parse_args()))
