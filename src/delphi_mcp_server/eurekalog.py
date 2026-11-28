"""Local vendor utilities; never registers global postmortem handlers."""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import struct
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .services import service_evidence
from .toolchain import Toolchain, decode_output, installed_configuration, run_process


def pe_platform(path: Path) -> str:
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError(f"Not a PE image: {path}")
        stream.seek(0x3C)
        offset = struct.unpack("<I", stream.read(4))[0]
        stream.seek(offset)
        if stream.read(4) != b"PE\0\0":
            raise ValueError("Invalid PE signature")
        machine = struct.unpack("<H", stream.read(2))[0]
    if machine not in (0x14C, 0x8664):
        raise ValueError(f"Unsupported PE machine: {machine:#x}")
    return "Win32" if machine == 0x14C else "Win64"


def process_image(pid: int) -> Path:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.QueryFullProcessImageNameW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = ctypes.c_ulong(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return Path(buffer.value)
    finally:
        kernel.CloseHandle(handle)


class EurekaLogTools:
    def __init__(self, toolchain: Toolchain, root: Path | None = None):
        self.toolchain = toolchain
        self.root = Path(
            root
            or os.environ.get("EUREKALOG_PATH")
            or installed_configuration()
            .get("components", {})
            .get("eurekalog", {})
            .get("root")
            or r"D:\tools\EurekaLog7"
        ).resolve()

    def package(self) -> Path:
        if self.toolchain.ide_version != "23.0":
            raise ValueError("EurekaLog integration validates BDS 23.0 / Studio29 only")
        path = self.root / "Packages/Studio29/ecc32.exe"
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    def info(self) -> dict:
        dlls = list((self.root / "WinSDK").rglob("dbghelp.dll"))
        dlls += [
            p
            for d in ("Bin", "Bin64")
            if (p := self.root / d / "dbghelp.dll").is_file()
        ]
        return {
            "root": str(self.root),
            "postprocessor": str(self.root / "Packages/Studio29/ecc32.exe")
            if (self.root / "Packages/Studio29/ecc32.exe").is_file()
            and self.toolchain.ide_version == "23.0"
            else None,
            "instrumentation_available": (
                self.root / "Packages/Studio29/ecc32.exe"
            ).is_file()
            and self.toolchain.ide_version == "23.0",
            "libraries": {
                p: str(self.root / f"Lib/{p}/Release/Studio29")
                for p in ("Win32", "Win64")
            },
            "help": str(self.root / "Help"),
            "dbghelp": [{"path": str(p), "platform": pe_platform(p)} for p in dlls],
            "tools": {
                n: str(self.root / "Bin64" / n)
                for n in (
                    "ThreadsSnapshot.exe",
                    "ModuleInformer.exe",
                    "AddressLookup.exe",
                    "Cacher.exe",
                )
            },
        }

    async def prepare(self, project: Path, options: Path, config: str) -> dict:
        project, options = project.resolve(), options.resolve()
        if (
            project.suffix.lower() not in (".dpr", ".dproj", ".dpk")
            or not project.is_file()
            or not options.is_file()
        ):
            raise ValueError(
                "Require existing Delphi project and exported .eof settings"
            )
        source = project
        if project.suffix.lower() == ".dproj":
            node = ET.parse(project).find(".//{*}MainSource")
            if node is None or not node.text:
                raise ValueError("MainSource not found in .dproj")
            source = project.parent / node.text
        backup = source.with_name(
            source.name + f".before-eurekalog-{uuid.uuid4().hex[:8]}.bak"
        )
        shutil.copy2(source, backup)
        code, output = await run_process(
            [
                str(self.package()),
                f"--el_prepare={project}",
                f"--el_config={options}",
                f"--el_buildconfig={config}",
                "--el_ide=29",
            ],
            project.parent,
            self.toolchain.environment(),
            120,
        )
        return {
            "success": code == 0,
            "exit_code": code,
            "output": output[-20000:],
            "source": str(source),
            "backup": str(backup),
            "source_changed": source.read_bytes() != backup.read_bytes(),
        }

    async def postprocess(
        self, project: Path, target: Path, options: Path, config: str
    ) -> dict:
        project, target, options = (
            project.resolve(),
            target.resolve(),
            options.resolve(),
        )
        if not project.is_file() or not options.is_file():
            raise ValueError("Require existing project and .eof settings")
        platform = pe_platform(target)
        if not target.with_suffix(".map").is_file():
            raise ValueError("Matching .map required; rebuild with map_file=true")
        backup = target.with_name(
            target.name + f".before-eurekalog-{uuid.uuid4().hex[:8]}.bak"
        )
        shutil.copy2(target, backup)
        code, output = await run_process(
            [
                str(self.package()),
                f"--el_alter_exe={project};{target}",
                f"--el_config={options}",
                f"--el_buildconfig={config}",
                "--el_ide=29",
            ],
            project.parent,
            self.toolchain.environment(),
            120,
        )
        return {
            "success": code == 0,
            "exit_code": code,
            "platform": platform,
            "target": str(target),
            "backup": str(backup),
            "output": output[-20000:],
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }

    async def module_info(self, image: Path, detail: int = 0) -> dict:
        image = image.resolve()
        platform = pe_platform(image)
        if not 0 <= detail <= 5:
            raise ValueError("detail must be 0..5")
        code, output = await run_process(
            [
                str(
                    self.root
                    / ("Bin" if platform == "Win32" else "Bin64")
                    / "ModuleInformer.exe"
                ),
                f"/analyze={image}",
                str(detail),
            ],
            image.parent,
            self.toolchain.environment(),
            60,
        )
        states = {
            0x20040000: "absent",
            0x20040001: "data_only",
            0x20040002: "code_and_data",
        }
        return {
            "success": (code & 0xFFFFFFFF) in states,
            "eurekalog": states.get(code & 0xFFFFFFFF, "analysis_error"),
            "exit_code": code & 0xFFFFFFFF,
            "platform": platform,
            "output": output[-60000:],
        }

    async def snapshot(self, pid: int, output: Path) -> dict:
        if pid <= 0:
            raise ValueError("pid must be positive")
        output = output.resolve()
        if output.exists():
            raise ValueError("Choose a new output path; existing reports are preserved")
        output.parent.mkdir(parents=True, exist_ok=True)
        image = process_image(pid)
        platform = pe_platform(image)
        code, text = await run_process(
            [
                str(
                    self.root
                    / ("Bin" if platform == "Win32" else "Bin64")
                    / "ThreadsSnapshot.exe"
                ),
                f"/pid={pid}",
                f"/filename={output}",
            ],
            output.parent,
            self.toolchain.environment(),
            60,
        )
        return {
            "success": code == 0 and output.is_file() and output.stat().st_size > 0,
            "exit_code": code,
            "report": str(output),
            "platform": platform,
            "image": str(image),
            "output": text[-20000:],
        }

    def register_tools(self, mcp):
        @mcp.tool()
        async def eurekalog_dbghelp(
            platform: str, preferred_path: str | None = None
        ) -> dict[str, Any]:
            """Select matching DbgHelp candidates from WinSDK/Bin/Bin64; validate an explicit DLL before assigning the application's DbgHelpPath. Never copies DLLs or changes PATH."""
            if platform not in ("Win32", "Win64"):
                raise ValueError("platform must be Win32 or Win64")
            candidates = [
                d for d in self.info()["dbghelp"] if d["platform"] == platform
            ]
            if preferred_path:
                path = Path(preferred_path).resolve()
                if path.name.lower() != "dbghelp.dll" or pe_platform(path) != platform:
                    raise ValueError("DbgHelp bitness must match target process")
                return {
                    "platform": platform,
                    "selected": str(path),
                    "candidates": candidates,
                }
            return {"platform": platform, "candidates": candidates}

        @mcp.tool()
        async def eurekalog_service_status(service_name: str) -> dict[str, Any]:
            """Read SCM service configuration/status/PID before attaching or taking a snapshot. Does not install, start, stop or reconfigure the service."""
            if not service_name or "\0" in service_name:
                raise ValueError("service_name required")
            sc = str(
                Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/sc.exe"
            )
            code, status = await run_process(
                [sc, "queryex", service_name],
                Path.cwd(),
                self.toolchain.environment(),
                15,
            )
            config_code, config = await run_process(
                [sc, "qc", service_name], Path.cwd(), self.toolchain.environment(), 15
            )
            match = re.search(r"\bPID\s*:\s*(\d+)", status)
            return {
                "success": code == 0 and config_code == 0,
                "process_id": int(match[1]) if match else None,
                **(
                    service_evidence(service_name)
                    if code == 0 and config_code == 0
                    else {}
                ),
                "status_exit_code": code,
                "config_exit_code": config_code,
                "status": status,
                "configuration": config,
            }

        @mcp.tool()
        async def eurekalog_info() -> dict[str, Any]:
            """Inspect EurekaLog, Studio29 integration, utilities and actual DbgHelp bitness; no SDK/symbol setting changes."""
            return self.info()

        @mcp.tool()
        async def eurekalog_prepare(
            project: str, settings_file: str, config: str = "Debug"
        ) -> dict[str, Any]:
            """Prepare project using vendor ecc32 and exported .eof. Modifies DPR uses; exact backup first. Recompile with EurekaLog DCUs/defines and detailed MAP afterwards."""
            return await self.prepare(Path(project), Path(settings_file), config)

        @mcp.tool()
        async def eurekalog_postprocess(
            project: str, target: str, settings_file: str, config: str = "Debug"
        ) -> dict[str, Any]:
            """Inject EurekaLog settings/symbols into explicit built EXE/DLL/BPL with matching MAP. Backs up binary first; requires prepared/compiled EurekaLog code/profile."""
            return await self.postprocess(
                Path(project), Path(target), Path(settings_file), config
            )

        @mcp.tool()
        async def eurekalog_module_info(image: str, detail: int = 0) -> dict[str, Any]:
            """Vendor PE Analyzer: verify code/data presence, compile IDs and symbols. Decodes its nonzero success exit codes."""
            return await self.module_info(Path(image), detail)

        @mcp.tool()
        async def eurekalog_threads_snapshot(
            process_id: int, output_file: str
        ) -> dict[str, Any]:
            """Capture selected process's threads, stacks and wait chains with 64-bit vendor utility. Briefly inspects/suspends threads; does not register global handlers or monitors."""
            return await self.snapshot(process_id, Path(output_file))

        @mcp.tool()
        async def eurekalog_read_report(
            report: str, max_chars: int = 40000
        ) -> dict[str, Any]:
            """Read local text/XML crash or ThreadsSnapshot evidence. Packed/encrypted .elp requires vendor Viewer text/XML export first."""
            path = Path(report).resolve()
            if not 100 <= max_chars <= 200000:
                raise ValueError("max_chars must be 100..200000")
            if path.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Report exceeds 20 MiB; export a smaller text report")
            data = path.read_bytes()
            if data.startswith(b"PK") or path.suffix.lower() == ".elp":
                raise ValueError(
                    "Packed report: export text/XML with EurekaLog Viewer first"
                )
            text = decode_output(data)
            if "\0" in text[:1000]:
                raise ValueError(
                    "Binary report: export text/XML with EurekaLog Viewer first"
                )
            return {
                "path": str(path),
                "text": text[:max_chars],
                "truncated": len(text) > max_chars,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
