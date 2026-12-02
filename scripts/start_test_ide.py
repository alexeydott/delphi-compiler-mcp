"""Start a disposable test-root IDE with our bridge and an external Autopilot package."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import winreg
from pathlib import Path

from delphi_mcp_server.debugger import BridgeError, DebuggerBridge
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import installed_configuration, run_process


def copy_deployment_settings(appdata: Path, version: str, test_name: str):
    """Clone only private IDE deployment definitions, never SDK caches or sources."""
    if not re.fullmatch(r"DelphiMcpTest[0-9a-f]{12}", test_name) or not re.fullmatch(
        r"\d+\.\d+", version
    ):
        raise ValueError("Expected an owned test IDE name and BDS version")
    base = appdata.resolve() / "Embarcadero"
    source, destination = base / "BDS" / version, base / test_name / version
    if not destination.resolve().is_relative_to(base) or destination.exists():
        raise ValueError(
            "Deployment settings destination must be a new private test directory"
        )
    destination.mkdir(parents=True)
    for file in source.iterdir():
        if file.is_file() and (
            file.suffix.lower() in {".profile", ".sdk"}
            or file.name == "EnvOptions.proj"
        ):
            shutil.copy2(file, destination / file.name)
    return destination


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


async def main(args):
    pilot_source = args.autopilot_source or installed_configuration().get(
        "components", {}
    ).get("autopilot", {}).get("source_root")
    if not pilot_source:
        raise ValueError(
            "Run the installer or provide --autopilot-source <checkout-root>"
        )
    pilot_project = Path(pilot_source) / "Source/IdeBridge/Autopilot.IdeBridge.dproj"
    if not pilot_project.is_file():
        raise FileNotFoundError(pilot_project)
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
    helper = await s._compile_project(
        str(repo / "helpers/DelphiMcpWin64Pause.dpr"),
        platform="Win64",
        config="Release",
        rebuild=True,
    )
    assert helper["success"], helper
    package_dir = (
        artifacts
        / "ide-package"
        / hashlib.sha256(
            source.read_bytes()
            + (Path(helper["output_dir"]) / "DelphiMcpWin64Pause.exe").read_bytes()
        ).hexdigest()[:16]
    )
    package_dir.mkdir(parents=True, exist_ok=True)
    package = package_dir / source.name
    if not package.exists():
        shutil.copy2(source, package)
    shutil.copy2(Path(helper["output_dir"]) / "DelphiMcpWin64Pause.exe", package_dir)
    autopilot = artifacts / "autopilot" / uuid.uuid4().hex[:12]
    autopilot.mkdir(parents=True, exist_ok=True)
    command = [
        str(s.toolchain.msbuild(env)),
        str(pilot_project),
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
    code, output = await run_process(command, pilot_project.parent, env, 180)
    assert code == 0, output
    test_name = "DelphiMcpTest" + uuid.uuid4().hex[:12]
    registry = rf"Software\Embarcadero\{test_name}\23.0"
    copy_key(r"Software\Embarcadero\BDS\23.0", registry)
    copy_deployment_settings(Path(os.environ["APPDATA"]), "23.0", test_name)
    for sub in ("Known Packages", "Experts"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, registry + "\\" + sub) as key:
            names = []
            index = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                registered = str(name if sub == "Known Packages" else value)
                expanded = registered.replace("$(BDS)", str(s.toolchain.root))
                selected_package = (
                    Path(expanded).resolve().is_relative_to(s.toolchain.root)
                )
                keep_user_package = (
                    sub == "Known Packages"
                    and args.with_user_packages
                    and not Path(expanded)
                    .stem.lower()
                    .startswith(("delphimcp", "autopilot"))
                )
                if not selected_package and not keep_user_package:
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
    readiness = DebuggerBridge(s.toolchain.root, bridge_dir)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if p.poll() is not None:
            raise RuntimeError("Disposable IDE exited during startup")
        try:
            await readiness.connect(p.pid)
            await readiness.close()
            break
        except (BridgeError, OSError):
            await asyncio.sleep(0.2)
    else:
        raise TimeoutError(f"Disposable IDE bridge did not become ready: PID {p.pid}")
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--autopilot-source", type=Path)
    parser.add_argument(
        "--with-user-packages",
        action="store_true",
        help="Retain design-time packages registered in the selected IDE's copied profile",
    )
    asyncio.run(main(parser.parse_args()))
