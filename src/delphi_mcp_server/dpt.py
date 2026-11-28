"""Read-only compiled-artifact analysis with WDDelphiTools DPT."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .toolchain import installed_configuration, run_process


class DptTools:
    def __init__(self, toolchain, executable=None, rsm_executable=None):
        self.toolchain = toolchain
        profile = installed_configuration()
        if (
            not profile.get("delphi_root")
            or Path(profile["delphi_root"]).resolve() != toolchain.root
        ):
            key = hashlib.sha256(str(toolchain.root).lower().encode()).hexdigest()[:12]
            local_profile = (
                Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
                / "delphi-compiler-mcp/installations"
                / key
                / "dependencies.json"
            )
            if local_profile.is_file():
                profile = json.loads(local_profile.read_text(encoding="utf-8-sig"))
        selected = (
            profile.get("delphi_root")
            and Path(profile["delphi_root"]).resolve() == toolchain.root
        )
        configured = (
            profile.get("components", {}).get("dpt", {}).get("executable")
            if selected
            else None
        )
        self.executable = Path(
            executable
            or os.environ.get("DELPHI_DPT_EXE")
            or configured
            or toolchain.root / "tools/WDDelphiTools/DPT.exe"
        ).resolve()
        self.state = (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "delphi-compiler-mcp/dpt"
        )
        component = profile.get("components", {}).get("dpt", {}) if selected else {}
        self.fitnesse_home = Path(
            os.environ.get("DELPHI_DPT_FITNESSE_HOME")
            or component.get("fitnesse_home")
            or self.executable.parent / "FitNesse"
        )
        self.java_home = Path(
            os.environ.get("DELPHI_DPT_JAVA_HOME")
            or component.get("java_home")
            or self.executable.parent / "java"
        )
        self.lint_digest = component.get("lint_executable_sha256")
        self.adaptations = component.get("adaptations", [])
        self.rsm_executable = Path(
            rsm_executable
            or os.environ.get("DELPHI_RSM_INSPECTOR_EXE")
            or component.get("rsm_inspector")
            or self.executable.parent / "DelphiMcpRsmInspector.exe"
        ).resolve()
        self.rsm_desk = Path(
            component.get("rsm_desk") or self.executable.parent / "RsmDesk.exe"
        ).resolve()

    @staticmethod
    def digest(file):
        result = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                result.update(block)
        return result.hexdigest()

    @staticmethod
    def file(path, suffixes):
        value = Path(path)
        if (
            not value.is_absolute()
            or not value.is_file()
            or value.suffix.lower() not in suffixes
        ):
            raise ValueError(
                "Require an existing absolute artifact path with extension "
                + "/".join(suffixes)
            )
        return value.resolve()

    def require_adaptation(self, name):
        if (
            name not in self.adaptations
            or not self.lint_digest
            or not self.executable.is_file()
            or hashlib.sha256(self.executable.read_bytes()).hexdigest()
            != self.lint_digest
        ):
            raise ValueError(
                "This operation requires the installer-built adapted DPT executable; rerun installation"
            )

    @staticmethod
    def registry_view(root, version, registry=None):
        registry = registry or __import__("winreg")
        for view, flag in (
            ("32", registry.KEY_WOW64_32KEY),
            ("64", registry.KEY_WOW64_64KEY),
        ):
            try:
                with registry.OpenKey(
                    registry.HKEY_LOCAL_MACHINE,
                    "Software\\Embarcadero\\BDS\\" + version,
                    0,
                    registry.KEY_READ | flag,
                ) as key:
                    value = registry.QueryValueEx(key, "RootDir")[0]
                    if Path(value).resolve() == root:
                        return view
            except OSError:
                continue
        raise ValueError(
            "Selected Delphi root was not found in either HKLM registry view"
        )

    async def run(self, arguments, timeout=60, codes=(0,), env_add=None):
        if not self.executable.is_file():
            raise ValueError(
                "DPT is not installed; run the installer with -DptExe or set DELPHI_DPT_EXE"
            )
        if not 0 < timeout <= 600:
            raise ValueError("timeout must be in (0, 600]")
        # Binary-analysis tasks do not use the IDE, but never allow DPT's LATEST
        # default to select a foreign installation behind the selected toolchain.
        alias = {
            "18.0": "D10.1",
            "20.0": "D10.3",
            "22.0": "D11",
            "23.0": "D12",
            "37.0": "D13",
        }.get(self.toolchain.ide_version)
        if alias is None and arguments[0] != "Help":
            raise ValueError(
                "DPT has no verified version selector for the selected Delphi"
            )
        folder = self.state / "runs" / uuid.uuid4().hex
        folder.mkdir(parents=True)
        # Stop DPT from discovering project/executable-directory AI workflows.
        (folder / ".DptAiWorkflow").write_text(
            "# Artifact analysis: no workflow actions\n", encoding="utf-8"
        )
        command = (
            [str(self.executable), *arguments]
            if arguments[0] == "Help"
            else [str(self.executable), alias, *arguments]
        )
        env = await asyncio.to_thread(self.toolchain.environment)
        env["DELPHI_MCP_BDS_VERSION"] = self.toolchain.ide_version
        if env_add:
            env.update(env_add)
        if arguments[0] in (
            "DProjPrintConfigs",
            "DProjPrintCurConfig",
            "DProjPrintOutputFile",
            "DProjPrintSearchPaths",
            "Lint",
            "BuildAndRun",
            "ExportBuildEnvironment",
        ):
            code, selected_root = await run_process(
                [str(self.executable), alias, "PrintPath", "BDSPath"], folder, env, 20
            )
            if code or Path(selected_root.strip()).resolve() != self.toolchain.root:
                raise ValueError(
                    "DPT version selector does not match the selected Delphi root"
                )
        code, output = await run_process(command, folder, env, timeout)
        log = folder / "output.txt"
        log.write_text(output, encoding="utf-8")
        if code not in codes:
            raise RuntimeError(
                f"DPT failed with exit code {code}; log: {log}: {output[-1500:]}"
            )
        return {
            "exit_code": code,
            "output": output,
            "log": str(log),
            "executable": str(self.executable),
        }

    async def json(self, arguments, timeout=60, codes=(0,)):
        result = await self.run([*arguments, "--Format=Json"], timeout, codes)
        try:
            result["analysis"] = json.loads(result.pop("output"))
        except ValueError as error:
            raise RuntimeError(
                "DPT did not return valid JSON; inspect " + result["log"]
            ) from error
        return result

    def register_tools(self, mcp):
        @mcp.tool()
        async def rsm_backend_info() -> dict[str, Any]:
            """Locate the built RsmDesk GUI and bounded CLI inspector using the same vendor TRsmReader. No target process or GUI is started. Reader metadata does not prove runtime addresses or sidecar/build identity."""
            return {
                "available": self.rsm_executable.is_file(),
                "inspector": str(self.rsm_executable),
                "gui_available": self.rsm_desk.is_file(),
                "gui": str(self.rsm_desk),
                "backend": "WDDelphiTools.DPT.Rsm.Reader",
            }

        @mcp.tool()
        async def rsm_analyze(
            file: str,
            collection: str = "summary",
            query: str = "",
            offset: int = 0,
            limit: int = 20,
            nested_offset: int = 0,
            nested_limit: int = 50,
            timeout: float = 120,
        ) -> dict[str, Any]:
            """Inspect RsmDesk's RSM metadata: summary, procedures/locals, types/members/properties, enums, imports, sources or exact global lookup. EXE/DLL/BPL requires its adjacent .rsm. Results are paged static metadata with index-domain/provenance labels, not live values. Zero offsets/sizes may be unresolved; link tokens are not addresses. Match the exact built module/sidecars before runtime conclusions."""
            module = self.file(file, (".exe", ".dll", ".bpl", ".rsm"))
            symbols = self.file(str(module.with_suffix(".rsm")), (".rsm",))
            if (
                collection
                not in (
                    "summary",
                    "procedures",
                    "types",
                    "enums",
                    "imports",
                    "sources",
                    "global",
                )
                or len(query) > 1024
                or (collection == "global" and not query)
            ):
                raise ValueError(
                    "Require a supported RSM collection/query; global lookup needs an exact name"
                )
            if (
                offset < 0
                or not 1 <= limit <= 200
                or nested_offset < 0
                or not 1 <= nested_limit <= 200
                or not 0 < timeout <= 600
            ):
                raise ValueError("Invalid RSM paging bounds or timeout")
            if not self.rsm_executable.is_file():
                raise ValueError(
                    "RSM inspector is missing; run the installer or configure --rsm-exe / DELPHI_RSM_INSPECTOR_EXE"
                )
            fingerprint = self.digest(symbols)
            module_digest = (
                self.digest(module) if module.suffix.lower() != ".rsm" else None
            )
            folder = self.state / "rsm" / uuid.uuid4().hex
            folder.mkdir(parents=True)
            env = await asyncio.to_thread(self.toolchain.environment)
            code, output = await run_process(
                [
                    str(self.rsm_executable),
                    str(module),
                    collection,
                    query,
                    str(offset),
                    str(limit),
                    str(nested_offset),
                    str(nested_limit),
                ],
                folder,
                env,
                timeout,
            )
            log = folder / "output.json"
            log.write_text(output, encoding="utf-8")
            if code:
                raise RuntimeError(
                    f"RSM inspector failed ({code}); log: {log}: {output[-1000:]}"
                )
            try:
                analysis = json.loads(output)
            except ValueError as error:
                raise RuntimeError(
                    "RSM inspector returned invalid JSON; inspect " + str(log)
                ) from error
            if (
                not isinstance(analysis, dict)
                or analysis.get("backend") != "WDDelphiTools.DPT.Rsm.Reader"
                or analysis.get("kind") != collection
            ):
                raise RuntimeError(
                    "Unexpected RSM inspector response; inspect " + str(log)
                )
            if self.digest(symbols) != fingerprint or (
                module_digest is not None and self.digest(module) != module_digest
            ):
                raise RuntimeError(
                    "Module/symbols changed during analysis; acquire a consistent build before retrying"
                )
            return {
                "analysis": analysis,
                "provenance": "static_debug_metadata",
                "approximate": True,
                "matching_build_verified": False,
                "input": str(module),
                "rsm_file": str(symbols),
                "rsm_sha256": fingerprint,
                "module_sha256": module_digest,
                "tds_sidecar_present": module.with_suffix(".tds").is_file(),
                "inspector": str(self.rsm_executable),
                "log": str(log),
            }

        @mcp.tool()
        async def dpt_make_url(
            file: str, line: int = 1, ide_pid: int | None = None
        ) -> dict[str, Any]:
            """Create a percent-encoded dpt://openunit link for local Pascal source and an optional explicit IDE PID. Install the per-user URL handler with scripts/install.ps1. No file is opened by this tool."""
            from .protocol import make_url

            return {
                "url": make_url(
                    self.file(file, (".pas", ".pp", ".inc", ".dpr", ".dpk")),
                    line,
                    ide_pid,
                )
            }

        @mcp.tool()
        async def dpt_info() -> dict[str, Any]:
            """Discover optional DPT artifact analyzer and actual installed command help. Does not start its debugger/IDE or run workflows."""
            result = {
                "available": self.executable.is_file(),
                "executable": str(self.executable),
            }
            if result["available"]:
                result["help"] = (await self.run(["Help", "DcuIndex"]))["output"]
            return result

        @mcp.tool()
        async def dpt_analyze_dcu(file: str, timeout: float = 60) -> dict[str, Any]:
            """Inspect a DCU's detected compiler/platform, interface/implementation dependencies and imported/exported symbols. Binary-format evidence, not a semantic source binding. Never resolves dependencies against another IDE's registry paths."""
            return await self.json(
                ["DcuAnalyze", str(self.file(file, (".dcu",)))], timeout
            )

        @mcp.tool()
        async def dpt_diff_dcu(
            first: str, second: str, timeout: float = 60
        ) -> dict[str, Any]:
            """Compare tracked DCU structure/dependency order; exit 1 means a difference, not command failure. Identical tracked dimensions do not prove byte identity or ABI compatibility."""
            result = await self.json(
                [
                    "DcuDiff",
                    str(self.file(first, (".dcu",))),
                    str(self.file(second, (".dcu",))),
                ],
                timeout,
                (0, 1),
            )
            result["different"] = result["exit_code"] == 1
            return result

        @mcp.tool()
        async def dpt_analyze_executable(
            file: str,
            index_file: str | None = None,
            sort_by: str = "Size",
            timeout: float = 60,
        ) -> dict[str, Any]:
            """Inspect Delphi PE sections and linked units with MAP/TD32/heuristic provenance. Optional DCU index provides candidates, not proof of which exact DCU was linked. Does not run/postprocess the binary."""
            if sort_by not in ("Size", "Name", "VA"):
                raise ValueError("sort_by must be Size, Name or VA")
            arguments = [
                "ExeAnalyze",
                str(self.file(file, (".exe", ".dll", ".bpl"))),
                "--SortBy=" + sort_by,
            ]
            if index_file:
                arguments.append("--Index=" + str(self.file(index_file, (".json",))))
            return await self.json(arguments, timeout)

        @mcp.tool()
        async def dpt_index_dcus(
            directories: list[str], recursive: bool = False, timeout: float = 120
        ) -> dict[str, Any]:
            """Index explicit DCU directories outside Git for binary dependency/consumer queries. No source indexing or shared lookup DB writes. Full RTL recursion is opt-in; retain index/build revision when interpreting results."""
            if not 1 <= len(directories) <= 16:
                raise ValueError("Provide 1..16 explicit DCU directories")
            paths = [Path(p) for p in directories]
            if any(not p.is_absolute() or not p.is_dir() for p in paths):
                raise ValueError("Require existing absolute DCU directories")
            key = hashlib.sha256(
                json.dumps([str(p.resolve()) for p in paths]).encode()
            ).hexdigest()[:16]
            destination = self.state / "indexes" / key / (uuid.uuid4().hex + ".json")
            destination.parent.mkdir(parents=True, exist_ok=True)
            result = await self.run(
                [
                    "DcuIndex",
                    "Build",
                    *(str(p.resolve()) for p in paths),
                    "--Recursive" if recursive else "--NoRecursive",
                    "--Output=" + str(destination),
                ],
                timeout,
            )
            json.loads(destination.read_text(encoding="utf-8-sig"))
            result["index_file"] = str(destination)
            return result

        @mcp.tool()
        async def dpt_query_dcus(
            index_file: str, operation: str, name: str, timeout: float = 60
        ) -> dict[str, Any]:
            """Query a DCU index: unit, imports_of, imported_by, references or defined_in. Results are compiled-artifact candidates; no overload resolution or source rename. Empty output/exit 1 is a real no-match."""
            options = {
                "unit": "Unit",
                "imports_of": "ImportsOf",
                "imported_by": "ImportedBy",
                "references": "References",
                "defined_in": "DefinedIn",
            }
            if operation not in options or not name.strip() or len(name) > 1024:
                raise ValueError(
                    "Require a supported DCU query operation and nonempty name up to 1024 characters"
                )
            result = await self.run(
                [
                    "DcuIndex",
                    "Query",
                    str(self.file(index_file, (".json",))),
                    "--" + options[operation] + "=" + name,
                ],
                timeout,
                (0, 1),
            )
            if result["exit_code"] == 1 and result["output"].strip():
                raise RuntimeError("DPT query failed; inspect " + result["log"])
            result["matches"] = result["output"].splitlines()
            return result

        @mcp.tool()
        async def dpt_project_info(
            project: str, platform: str = "Win32", config: str = "Debug"
        ) -> dict[str, Any]:
            """Use DPT DProjPrintConfigs/CurConfig/OutputFile/SearchPaths to inspect a real .dproj and selected IDE EnvOptions. No build/preprocessor execution; arbitrary named project configurations are supported."""
            file = str(self.file(project, (".dproj",)))
            if platform not in ("Win32", "Win64") or not config or len(config) > 200:
                raise ValueError("Require Win32/Win64 and an explicit configuration")
            configs = await self.run(["DProjPrintConfigs", file])
            configurations = configs.pop("output").splitlines()
            if config not in configurations:
                raise ValueError(
                    "Configuration is absent from DProjPrintConfigs: " + config
                )
            current = await self.run(["DProjPrintCurConfig", file])
            output = await self.run(["DProjPrintOutputFile", file, platform, config])
            paths = await self.run(["DProjPrintSearchPaths", file, platform, config])
            return {
                "configurations": configurations,
                "current_configuration": current["output"].strip(),
                "output_file": output["output"].strip(),
                "search_paths": paths["output"].splitlines(),
                "logs": [r["log"] for r in (configs, current, output, paths)],
            }

        @mcp.tool()
        async def dpt_build_and_run(
            project: str,
            platform: str = "Win32",
            config: str = "Debug",
            arguments: list[str] | None = None,
            working_directory: str | None = None,
            only_if_changed: bool = False,
            no_wait: bool = False,
            timeout: float = 300,
        ) -> dict[str, Any]:
            """One DPT BuildAndRun operation for a selected .dproj/IDE. Preserves Windows argument boundaries and explicit working directory. Waited mode returns the application's exit code; no_wait returns its reported PID without claiming it is still running. Project build hooks/workflows may run. Timeout is never automatically replayed; inspect processes and output first."""
            self.require_adaptation("quoted_run_arguments")
            file = self.file(project, (".dproj",))
            arguments = arguments or []
            if (
                len(arguments) > 100
                or sum(map(len, arguments)) > 16000
                or any("\0" in item for item in arguments)
            ):
                raise ValueError(
                    "Require up to 100 arguments/16000 characters without NUL"
                )
            directory = Path(working_directory) if working_directory else file.parent
            if not directory.is_absolute() or not directory.is_dir():
                raise ValueError("Require an existing absolute working directory")
            info = await dpt_project_info(str(file), platform, config)
            if Path(info["output_file"]).suffix.lower() != ".exe":
                raise ValueError(
                    "BuildAndRun requires an EXE project, not a DLL/package"
                )
            command = ["BuildAndRun", str(file), platform, config]
            if only_if_changed:
                command.append("--OnlyIfChanged")
            if no_wait:
                command.append("--NoWait")
            result = await self.run(
                [*command, "--", *arguments],
                timeout,
                range(-(2**31), 2**32),
                {"DELPHI_MCP_RUN_CWD": str(directory.resolve())},
            )
            launched = bool(re.search(r"(?m)^(Running |Starting ).+", result["output"]))
            result.update(
                {
                    "success": result["exit_code"] == 0 and launched,
                    "launch_reported": launched,
                    "target": info["output_file"],
                    "platform": platform,
                    "config": config,
                    "working_directory": str(directory.resolve()),
                    "no_wait": no_wait,
                }
            )
            if launched:
                pid = re.search(
                    r"(?m)^DELPHI_MCP_TARGET_PID=(\d+)\s*$", result["output"]
                )
                if not pid and result["exit_code"] == 0:
                    raise RuntimeError(
                        "DPT did not report the launched PID; outcome unknown, inspect before another launch"
                    )
                if pid:
                    result["process_id"] = int(pid[1])
                    if not no_wait:
                        result["runtime_exit_code"] = result["exit_code"]
            return result

        @mcp.tool()
        async def dpt_export_build_environment(
            target_directory: str, timeout: float = 600
        ) -> dict[str, Any]:
            """One DPT ExportBuildEnvironment operation into a new absolute directory outside Git/IDE trees. Copies licensed compiler files and private registry/environment settings; keep the export private. Verifies required compiler/registry/template/init artifacts. Does not import, elevate or activate a destination machine; destination license and paths still need validation."""
            self.require_adaptation("export_version")
            target = Path(target_directory)
            if (
                not target.is_absolute()
                or target.exists()
                or target.resolve().is_relative_to(self.toolchain.root)
            ):
                raise ValueError(
                    "Export requires a new absolute directory outside the selected IDE"
                )
            if any((parent / ".git").exists() for parent in (target, *target.parents)):
                raise ValueError(
                    "Export licensed/private environment files outside Git checkouts"
                )
            view = self.registry_view(self.toolchain.root, self.toolchain.ide_version)
            result = await self.run(
                ["ExportBuildEnvironment", str(target)],
                timeout,
                (0,),
                {"DELPHI_MCP_REG_VIEW": view},
            )
            required = [
                "BDS/bin/dcc32.exe",
                "BDS/bin/dcc64.exe",
                "DPT.exe",
                "Templates/ConsoleApp.TMPL.dproj",
                "Registry/BDS_Registry_HKCU.reg",
                "Registry/BDS_Registry_HKLM.reg",
            ]
            missing = [
                p
                for p in required
                if not (target / p).is_file() or (target / p).stat().st_size == 0
            ]
            scripts = list(target.glob("Init*BuildEnvironment.bat"))
            if missing or not scripts:
                raise RuntimeError(
                    "DPT export is incomplete; preserved at "
                    + str(target)
                    + "; missing: "
                    + ", ".join(missing)
                )
            files = [p for p in target.rglob("*") if p.is_file()]
            result.update(
                {
                    "success": True,
                    "target_directory": str(target),
                    "source_delphi_root": str(self.toolchain.root),
                    "ide_version": self.toolchain.ide_version,
                    "registry_view": view,
                    "file_count": len(files),
                    "bytes": sum(p.stat().st_size for p in files),
                    "initialization_scripts": [str(p) for p in scripts],
                    "destination_validated": False,
                    "activation_required": True,
                }
            )
            (target / "delphi-mcp-export.json").write_text(
                json.dumps(
                    {k: v for k, v in result.items() if k != "output"}, indent=2
                ),
                encoding="utf-8",
            )
            return result

        @mcp.tool()
        async def dpt_lint(
            style_file: str, files: list[str], timeout: float = 120
        ) -> dict[str, Any]:
            """Run vendor DPT Lint with an explicit Pascal style and its .Linting.wiki. Uses a private FitNesse suite and child-only Java PATH; does not format source. Requires configured Java 21+ and FitNesse. Returns failure findings separately from execution errors and retains fresh XML reports."""
            style = self.file(style_file, (".pas",))
            self.file(str(style.with_suffix(".Linting.wiki")), (".wiki",))
            if not 1 <= len(files) <= 100:
                raise ValueError("Provide 1..100 explicit lint targets")
            targets = [
                str(self.file(file, (".pas", ".dpr", ".dpk", ".inc"))) for file in files
            ]
            if (
                not self.lint_digest
                or not self.executable.is_file()
                or hashlib.sha256(self.executable.read_bytes()).hexdigest()
                != self.lint_digest
            ):
                raise ValueError(
                    "DPT Lint requires the installer-built loopback-adapted executable; rerun installation from WDDelphiTools sources"
                )
            jar = self.fitnesse_home / "fitnesse-standalone.jar"
            if (
                not jar.is_file()
                or not (self.fitnesse_home / "FitNesseRoot").is_dir()
                or not (self.java_home / "bin/java.exe").is_file()
            ):
                raise ValueError(
                    "Configure DPT FitNesse home and Java 21+ home via installer/profile or DELPHI_DPT_FITNESSE_HOME and DELPHI_DPT_JAVA_HOME"
                )
            folder = self.state / "lint" / uuid.uuid4().hex
            folder.mkdir(parents=True)
            shutil.copy2(jar, folder / jar.name)
            shutil.copytree(
                self.fitnesse_home / "FitNesseRoot",
                folder / "FitNesseRoot",
                ignore=shutil.ignore_patterns("testResults", "SuiteDptLint"),
            )
            env = {
                "JAVA_HOME": str(self.java_home),
                "PATH": str(self.java_home / "bin")
                + os.pathsep
                + self.toolchain.environment()["PATH"],
            }
            result = await self.run(
                ["Lint", "--fitnesse-dir=" + str(folder), str(style), *targets],
                timeout,
                (0, 1),
                env,
            )
            if (
                "Linting passed." not in result["output"]
                and "Linting failed." not in result["output"]
            ):
                raise RuntimeError(
                    "DPT Lint did not complete a suite; inspect " + result["log"]
                )
            reports = sorted((folder / "FitNesseRoot/files/testResults").rglob("*.xml"))
            if not reports:
                raise RuntimeError(
                    "DPT Lint produced no fresh XML report; inspect " + result["log"]
                )
            counts = []
            for report in reports:
                document = ET.parse(report).getroot()
                if document.tag == "suiteResults":
                    final = document.find("finalCounts")
                    if final is not None:
                        counts.append(
                            {
                                name: int(final.findtext(name, "0"))
                                for name in ("right", "wrong", "ignores", "exceptions")
                            }
                        )
            if not counts or sum(c["right"] + c["wrong"] for c in counts) == 0:
                raise RuntimeError(
                    "DPT Lint executed no assertions; inspect " + result["log"]
                )
            if any(c["exceptions"] for c in counts):
                raise RuntimeError(
                    "DPT Lint suite contains execution exceptions; inspect "
                    + result["log"]
                )
            result["counts"] = counts
            result["passed"] = (
                result["exit_code"] == 0
                and all(c["wrong"] == 0 for c in counts)
                and "Linting passed." in result["output"]
            )
            result["reports"] = [str(p) for p in reports]
            result["fitnesse_run"] = str(folder)
            return result
