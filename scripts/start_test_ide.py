"""Start a disposable test-root IDE with our bridge and an external Autopilot package."""

import asyncio
import hashlib
import json
import shutil
import subprocess
import uuid
import winreg
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


def copy_key(source, destination):
    with (
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, source) as src,
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, destination) as dst,
    ):
        index = 0
        while True:
            try:
                name, value, kind = winreg.EnumValue(src, index)
            except OSError:
                break
            winreg.SetValueEx(dst, name, 0, kind, value)
            index += 1
        index = 0
        while True:
            try:
                name = winreg.EnumKey(src, index)
            except OSError:
                break
            copy_key(source + "\\" + name, destination + "\\" + name)
            index += 1


async def main():
    repo = Path(__file__).resolve().parents[1]
    artifacts = repo / "tests/artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    s = DelphiMCPServer()
    env = s.toolchain.environment()
    for platform in ("Win32", "Win64"):
        result = await s._compile_project(
            str(repo / "tests/fixtures/DebugTarget.dproj"),
            platform=platform,
            rebuild=True,
        )
        assert result["success"], result
    result = await s._compile_project(
        str(repo / "rad_plugin/DelphiMcpDebugger.dproj"), config="Release", rebuild=True
    )
    assert result["success"], result
    source = repo / "rad_plugin/out/23.0/Win32/Release/DelphiMcpDebugger.bpl"
    package_dir = (
        artifacts / "ide-package" / hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    )
    package_dir.mkdir(parents=True, exist_ok=True)
    package = package_dir / source.name
    if not package.exists():
        shutil.copy2(source, package)
    autopilot = artifacts / "autopilot" / uuid.uuid4().hex[:12]
    autopilot.mkdir(parents=True, exist_ok=True)
    command = [
        str(s.toolchain.msbuild(env)),
        r"D:\tools\delphi-autopilot\Source\IdeBridge\Autopilot.IdeBridge.dproj",
        "/t:Build",
        "/p:Platform=Win32",
        "/p:Config=Debug",
        f"/p:BDS={s.toolchain.root}",
        f"/p:DCC_BplOutput={autopilot}",
        f"/p:DCC_DcpOutput={autopilot}",
        f"/p:DCC_DcuOutput={autopilot}",
        "/v:minimal",
        "/nologo",
    ]
    code, output = await run_process(
        command, Path(r"D:\tools\delphi-autopilot\Source\IdeBridge"), env, 180
    )
    assert code == 0, output
    test_name = "DelphiMcpTest" + uuid.uuid4().hex[:12]
    registry = rf"Software\Embarcadero\{test_name}\23.0"
    copy_key(r"Software\Embarcadero\BDS\23.0", registry)
    for sub in ("Known Packages", "Experts"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, registry + "\\" + sub) as key:
            names = []
            index = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                if not str(name if sub == "Known Packages" else value).startswith(
                    "$(BDS)"
                ):
                    names.append(name)
                index += 1
            for name in names:
                winreg.DeleteValue(key, name)
            if sub == "Known Packages":
                winreg.SetValueEx(
                    key,
                    str(package),
                    0,
                    winreg.REG_SZ,
                    "Delphi compiler MCP test bridge",
                )
                winreg.SetValueEx(
                    key,
                    str(next(autopilot.glob("*.bpl"))),
                    0,
                    winreg.REG_SZ,
                    "Autopilot isolated test bridge",
                )
    bridge_dir = artifacts / "custom-discovery"
    env["DELPHI_MCP_BRIDGE_DIR"] = str(bridge_dir)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    p = subprocess.Popen(
        [
            str(s.toolchain.root / "bin/bds.exe"),
            "-pDelphi",
            "-r" + test_name,
            "-np",
            "-ns",
        ],
        env=env,
        startupinfo=startup,
    )
    data = {
        "pid": p.pid,
        "bridge_dir": str(bridge_dir),
        "registry_root": "HKCU\\" + registry,
        "package": str(package),
    }
    (artifacts / "test-ide.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    print(json.dumps(data))


if __name__ == "__main__":
    asyncio.run(main())
