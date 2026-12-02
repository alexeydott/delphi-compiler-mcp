"""Explicit RAD Studio selection and child-only build environments."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import subprocess
import tempfile
from functools import cached_property
from pathlib import Path

DEFAULT_DELPHI = Path(r"D:\Embarcadero RAD Studio\23.0")
BUILD_COMPILERS = {
    "Win32": "dcc32.exe",
    "Win64": "dcc64.exe",
    "Linux64": "dcclinux64.exe",
}


def installed_configuration() -> dict:
    profile = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        / "delphi-compiler-mcp/active-installation.json"
    )
    if not profile.is_file():
        return {}
    data = json.loads(profile.read_text(encoding="utf-8-sig"))
    root = Path(data["delphi_root"])
    if not root.is_absolute():
        raise ValueError(
            "Installed Delphi path must be absolute; rerun the installer with the selected IDE"
        )
    return data


def installed_delphi() -> Path | None:
    data = installed_configuration()
    return Path(data["delphi_root"]) if data else None


def registered_ide_roots() -> list[Path]:
    """Include custom installation directories on other drives in PATH isolation."""
    if os.name != "nt":
        return []
    import winreg

    roots = set()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(
                    hive, r"Software\Embarcadero\BDS", 0, winreg.KEY_READ | view
                ) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(
                                key, winreg.EnumKey(key, index)
                            ) as version:
                                value, _ = winreg.QueryValueEx(version, "RootDir")
                            root = Path(os.path.expandvars(value))
                            if root.is_absolute():
                                roots.add(root.resolve())
                        except OSError:
                            continue
            except OSError:
                continue
    return list(roots)


def decode_output(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode(
            f"cp{ctypes.windll.kernel32.GetOEMCP()}" if os.name == "nt" else "utf-8",
            errors="replace",
        )


class Toolchain:
    def __init__(self, root: Path | None = None):
        self.root = Path(
            root
            or os.environ.get("DELPHI_PATH")
            or installed_delphi()
            or DEFAULT_DELPHI
        ).resolve()
        if self.root.name.lower() in ("bin", "bin64"):
            self.root = self.root.parent

    @cached_property
    def ide_version(self) -> str:
        """Read installation metadata; directory names are not a version contract."""
        rsvars = self.root / "bin/rsvars.bat"
        if rsvars.is_file():
            match = re.search(
                r"(?im)^@?\s*SET\s+BDSCOMMONDIR\s*=.*[\\/](\d+\.\d+)\s*$",
                decode_output(rsvars.read_bytes()),
            )
            if match:
                return match[1]
        if re.fullmatch(r"\d+\.\d+", self.root.name):
            return self.root.name
        raise ValueError("Cannot determine BDS version from selected IDE rsvars.bat")

    def compiler(self, platform: str) -> Path:
        if platform not in BUILD_COMPILERS:
            raise ValueError("platform must be Win32, Win64 or Linux64")
        path = self.root / "bin" / BUILD_COMPILERS[platform]
        if not path.is_file():
            raise FileNotFoundError(f"Selected Delphi compiler not found: {path}")
        return path

    def build_platforms(self) -> list[dict]:
        result = []
        for platform, name in BUILD_COMPILERS.items():
            compiler = self.root / "bin" / name
            rtl = self.root / "lib" / platform.lower() / "release"
            result.append(
                {
                    "platform": platform,
                    "compiler": str(compiler),
                    "compiler_available": compiler.is_file(),
                    "rtl": str(rtl),
                    "rtl_available": rtl.is_dir(),
                    "available": compiler.is_file() and rtl.is_dir(),
                    "sdk_required": platform == "Linux64",
                    "project_file_required": platform == "Linux64",
                    "remote_debugger_required": platform == "Linux64",
                }
            )
        return result

    def clean_environment(self) -> dict[str, str]:
        env = {k.upper(): v for k, v in os.environ.items()}
        for key in list(env):
            if key.startswith(("BDS", "DELPHI", "DCC", "MSBUILD")) or key in (
                "PLATFORM",
                "CONFIG",
                "FRAMEWORKDIR",
                "FRAMEWORKVERSION",
                "FRAMEWORKSDKDIR",
                "LIB",
                "LIBPATH",
                "INCLUDE",
            ):
                env.pop(key)
        siblings = (
            [
                str(p).casefold()
                for p in self.root.parent.iterdir()
                if p.is_dir() and (p / "bin" / "bds.exe").is_file()
            ]
            if self.root.parent.is_dir()
            else []
        )
        siblings.extend(str(p).casefold() for p in registered_ide_roots())
        env["PATH"] = os.pathsep.join(
            p
            for p in env.get("PATH", "").split(os.pathsep)
            if p
            and not any(
                p.strip('"').casefold().startswith(s + os.sep)
                or p.strip('"').casefold() == s
                for s in siblings
            )
            and not re.search(r"(?i)embarcadero.*[\\/]\d+\.\d+([\\/]|$)", p)
        )
        return env

    def environment(self) -> dict[str, str]:
        script = self.root / "bin" / "rsvars.bat"
        if not script.is_file():
            raise FileNotFoundError(
                f"rsvars.bat not found in selected installation: {script}"
            )
        env = self.clean_environment()
        env["DELPHI_MCP_RSVARS"] = str(script)
        with tempfile.TemporaryDirectory(prefix="delphi-mcp-env-") as tmp:
            wrapper = Path(tmp) / "environment.cmd"
            wrapper.write_text(
                '@echo off\ncall "%DELPHI_MCP_RSVARS%" >nul\nif errorlevel 1 exit /b 1\nset\n',
                encoding="ascii",
            )
            result = subprocess.run(
                [
                    env.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
                    "/d",
                    "/c",
                    str(wrapper),
                ],
                env=env,
                capture_output=True,
                timeout=30,
            )
        if result.returncode:
            raise RuntimeError(decode_output(result.stderr or result.stdout))
        for line in decode_output(result.stdout).splitlines():
            key, sep, value = line.partition("=")
            if sep and key:
                env[key.upper()] = value
        if Path(env.get("BDS", "")).resolve() != self.root:
            raise RuntimeError("rsvars.bat selected a different BDS installation")
        env.pop("DELPHI_MCP_RSVARS", None)
        return env

    def msbuild(self, env: dict[str, str]) -> Path:
        path = (
            Path(
                env.get(
                    "FRAMEWORKDIR", r"C:\Windows\Microsoft.NET\Framework\v4.0.30319"
                )
            )
            / "MSBuild.exe"
        )
        if not path.is_file():
            raise FileNotFoundError(f".NET Framework MSBuild not found: {path}")
        return path


async def run_process(
    command: list[str], cwd: Path, env: dict[str, str], timeout: float
) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            if os.name == "nt":
                killer = await asyncio.create_subprocess_exec(
                    str(
                        Path(os.environ.get("SystemRoot", r"C:\Windows"))
                        / "System32"
                        / "taskkill.exe"
                    ),
                    "/PID",
                    str(proc.pid),
                    "/T",
                    "/F",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await killer.wait()
            else:
                proc.kill()
            await proc.communicate()
        raise
    return proc.returncode, decode_output(output)
