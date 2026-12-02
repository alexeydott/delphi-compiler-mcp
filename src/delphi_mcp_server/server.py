"""One MCP endpoint for Delphi builds and the IDE debugger."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import __version__
from .debugger import DebuggerBridge
from .dpt import DptTools
from .eurekalog import EurekaLogTools
from .gui import AutopilotAdapter
from .lsp import LspBridge
from .toolchain import Toolchain, run_process


class DelphiMCPServer:
    def __init__(
        self,
        delphi_path: Path | None = None,
        log_file: Path | None = None,
        debug: bool = False,
        bridge_dir: Path | None = None,
        eurekalog_path: Path | None = None,
        autopilot_exe: Path | None = None,
        lsp_exe: Path | None = None,
        lookup_home: Path | None = None,
        dpt_exe: Path | None = None,
        rsm_exe: Path | None = None,
        lookup_database: Path | None = None,
    ):
        self.toolchain = Toolchain(delphi_path)
        self.log_dir = (
            log_file.parent
            if log_file
            else Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "delphi-compiler-mcp"
            / "logs"
        ).resolve()
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = log_file
        logging.basicConfig(level=logging.DEBUG if debug else logging.INFO)
        self.debugger = DebuggerBridge(
            self.toolchain.root, bridge_dir, self.toolchain.ide_version
        )
        self.eurekalog = EurekaLogTools(self.toolchain, eurekalog_path)
        self.gui = AutopilotAdapter(self.debugger, autopilot_exe)
        self.lsp = LspBridge(self.toolchain, lsp_exe, lookup_home, lookup_database)
        self.dpt = DptTools(self.toolchain, dpt_exe, rsm_exe)
        self._build_lock = asyncio.Lock()

        @asynccontextmanager
        async def lifespan(app):
            try:
                yield {}
            finally:
                await self.lsp.close()
                await self.gui.close()
                await self.debugger.close()

        self.mcp = FastMCP("delphi-compiler-mcp", lifespan=lifespan)
        # FastMCP 1.x omits the low-level server's version constructor option.
        self.mcp._mcp_server.version = __version__
        self._register_tools()

    def _register_tools(self):
        @self.mcp.tool()
        async def list_build_platforms() -> dict[str, Any]:
            """List MCP-supported build targets and actual compiler/RTL availability in the selected Delphi. No automatic choice: ask the user unless the target is already authorized. Availability is not a license, project compatibility, Linux SDK or PAServer verification; use debug_prepare_project for the actual target."""
            return {
                "delphi_root": str(self.toolchain.root),
                "platforms": self.toolchain.build_platforms(),
                "selection_required": True,
            }

        @self.mcp.tool()
        async def toolchain_info() -> dict[str, Any]:
            """Verify the selected RAD Studio environment; never falls back to PATH."""
            env = await asyncio.to_thread(self.toolchain.environment)
            return {
                "delphi_root": str(self.toolchain.root),
                "ide_version": self.toolchain.ide_version,
                "debugger_package_supported": self.toolchain.ide_version == "23.0",
                "bds": env["BDS"],
                "common_dir": env.get("BDSCOMMONDIR"),
                "dcc32": str(self.toolchain.compiler("Win32")),
                "dcc64": str(self.toolchain.compiler("Win64")),
                "msbuild": str(self.toolchain.msbuild(env)),
                "path": env["PATH"],
            }

        @self.mcp.tool()
        async def compile(
            project: str | None = None,
            platform: str = "Win32",
            config: str = "Debug",
            rebuild: bool = False,
            timeout: float = 300,
            search_paths: list[str] | None = None,
            defines: list[str] | None = None,
            map_file: bool = False,
            msbuild_properties: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            """Compile .dproj/.groupproj/.dpr/.dpk. Debug by default. MSBuild projects accept project feature switches through msbuild_properties (for example WithAutopilot/WithEurekaLog) without editing the project or replacing its defines/search paths. Toolchain/config/compiler properties are reserved. Bare sources use isolated output and explicit RTL paths. Returns diagnostics and full log."""
            return await self._compile_project(
                project,
                platform=platform,
                config=config,
                rebuild=rebuild,
                timeout=timeout,
                search_paths=search_paths,
                defines=defines,
                map_file=map_file,
                msbuild_properties=msbuild_properties,
            )

        @self.mcp.tool()
        async def build(
            project: str | None = None,
            platform: str = "Win32",
            config: str = "Release",
            timeout: float = 300,
            msbuild_properties: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            """Rebuild all units; Release by default. Pass config=Debug for debugger symbols. msbuild_properties supplies project feature switches without editing files; selected toolchain/config/compiler settings remain reserved."""
            return await self._compile_project(
                project,
                platform=platform,
                config=config,
                rebuild=True,
                timeout=timeout,
                msbuild_properties=msbuild_properties,
            )

        self.debugger.register_tools(self.mcp)
        self.eurekalog.register_tools(self.mcp)
        self.gui.register_tools(self.mcp)
        self.lsp.register_tools(self.mcp)
        self.dpt.register_tools(self.mcp)

    def discover_project(self) -> Path:
        candidates = sorted(Path.cwd().glob("*.dproj"))
        if not candidates:
            candidates = sorted(Path.cwd().glob("*.dpr"))
        if len(candidates) != 1:
            raise ValueError(
                "Pass an explicit project path: current directory must contain exactly one .dproj or .dpr"
            )
        return candidates[0]

    async def _compile_project(
        self,
        project: str | None = None,
        *,
        platform: str = "Win32",
        config: str = "Debug",
        rebuild: bool = False,
        timeout: float = 300,
        search_paths: list[str] | None = None,
        defines: list[str] | None = None,
        debug_build: bool | None = None,
        map_file: bool = False,
        msbuild_properties: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if debug_build is not None:
            config = "Debug" if debug_build else "Release"
        if not 0 < timeout <= 3600:
            raise ValueError("timeout must be in (0, 3600]")
        if not re.fullmatch(r"[\w .-]+", config):
            raise ValueError("Invalid build configuration")
        compiler = self.toolchain.compiler(platform)
        path = Path(project).resolve() if project else self.discover_project().resolve()
        if (
            path.suffix.lower() in (".dpr", ".dpk")
            and path.with_suffix(".dproj").is_file()
        ):
            path = path.with_suffix(".dproj")
        if not path.is_file() or path.suffix.lower() not in (
            ".dproj",
            ".groupproj",
            ".dpr",
            ".dpk",
        ):
            raise ValueError(f"Project file not found or unsupported: {path}")
        if platform == "Linux64" and path.suffix.lower() not in (
            ".dproj",
            ".groupproj",
        ):
            raise ValueError(
                "Linux64 requires a .dproj/.groupproj with its selected imported Linux SDK; a bare source cannot supply linker/sysroot settings"
            )
        properties = msbuild_properties or {}
        if properties and path.suffix.lower() not in (".dproj", ".groupproj"):
            raise ValueError("MSBuild properties require a .dproj or .groupproj")
        for key, value in properties.items():
            if (
                not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
                or key.casefold().startswith(("bds", "dcc", "msbuild", "framework"))
                or key.casefold() in ("platform", "config", "configuration")
                or any(c in value for c in "\0\r\n")
            ):
                raise ValueError(
                    "Invalid/reserved MSBuild property; use explicit platform/config/defines/search_paths and the selected toolchain"
                )
        async with self._build_lock:
            env = await asyncio.to_thread(self.toolchain.environment)
            if path.suffix.lower() in (".dproj", ".groupproj"):
                command = [
                    str(self.toolchain.msbuild(env)),
                    str(path),
                    "/nologo",
                    "/v:minimal",
                    "/nr:false",
                    "/t:Build" if rebuild else "/t:Make",
                    f"/p:Config={config}",
                    f"/p:Platform={platform}",
                    f"/p:BDS={self.toolchain.root}",
                    f"/p:BDSBIN={self.toolchain.root / 'bin'}",
                    f"/p:BDSLIB={self.toolchain.root / 'lib'}",
                    f"/p:BDSCOMMONDIR={env['BDSCOMMONDIR']}",
                ]
                if config.casefold() == "debug":
                    command += [
                        "/p:DCC_DebugInformation=2",
                        "/p:DCC_DebugInfoInExe=true",
                        "/p:DCC_LocalDebugSymbols=true",
                        "/p:DCC_Optimize=false",
                        "/p:DCC_GenerateStackFrames=true",
                        "/p:DCC_DebugDCUs=true",
                    ]
                    if platform != "Linux64":
                        command += ["/p:DCC_RemoteDebug=true"]
                if search_paths:
                    command += ["/p:DCC_UnitSearchPath=" + "%3B".join(search_paths)]
                if map_file:
                    command += ["/p:DCC_MapFile=3"]
                if defines:
                    command += ["/p:DCC_Define=" + "%3B".join(defines)]
                command += [
                    "/p:" + key + "=" + value.replace("%", "%25").replace(";", "%3B")
                    for key, value in properties.items()
                ]
                output_dir = None
            else:
                output_dir = path.parent / ".mcp-build" / platform / config
                output_dir.mkdir(parents=True, exist_ok=True)
                lib = self.toolchain.root / "lib" / platform.lower() / "release"
                command = [
                    str(compiler),
                    "--no-config",
                    "-B" if rebuild else "-M",
                    "-Q",
                    f"-U{';'.join([str(lib), *(search_paths or [])])}",
                    f"-I{';'.join([str(lib), *(search_paths or [])])}",
                    "-NSSystem;System.Win;Winapi;Vcl;Vcl.Imaging;Data;Xml",
                    f"-E{output_dir}",
                    f"-NU{output_dir}",
                    f"-LE{output_dir}",
                    f"-LN{output_dir}",
                    "-D" + ";".join([config.upper(), *(defines or [])]),
                ]
                command += (
                    ["-$D+", "-$L+", "-$Y+", "-$O-", "-$W+", "-V"]
                    if config.casefold() == "debug"
                    else ["-$D-", "-$L-", "-$O+"]
                )
                command.append(str(path))
                if map_file:
                    command.append("-GD")
            log = (
                self.log_file
                or self.log_dir
                / f"{path.stem}-{platform}-{config}-{uuid.uuid4().hex[:12]}.log"
            )
            try:
                code, output = await run_process(command, path.parent, env, timeout)
            except asyncio.TimeoutError:
                log.write_text(
                    f"Build timed out after {timeout}s; build process tree terminated.\n",
                    encoding="utf-8",
                )
                return {
                    "success": False,
                    "timed_out": True,
                    "log": str(log),
                    "project": str(path),
                }
            log.write_text(
                f"BDS={self.toolchain.root}\nCOMMAND={command!r}\n\n{output}",
                encoding="utf-8",
            )
            diagnostics = [
                line
                for line in output.splitlines()
                if re.search(r"\b(error|fatal|warning|hint)\b", line, re.I)
            ]
            return {
                "success": code == 0,
                "exit_code": code,
                "project": str(path),
                "platform": platform,
                "config": config,
                "delphi_root": str(self.toolchain.root),
                "log": str(log),
                "diagnostics": diagnostics[:100],
                "output_tail": output[-12000:],
                "output_dir": str(output_dir) if output_dir else None,
            }

    def run_stdio(self):
        self.mcp.run(transport="stdio")

    def run_http(self, host="127.0.0.1", port=8080):
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("HTTP transport is local-only")
        self.mcp.settings.host = host
        self.mcp.settings.port = port
        self.mcp.run(transport="streamable-http")
