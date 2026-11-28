"""Install the separately obtained Autopilot IDE bridge for the selected BDS ABI."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import uuid
import winreg
from pathlib import Path

from delphi_mcp_server.eurekalog import pe_platform
from delphi_mcp_server.toolchain import Toolchain, run_process


async def install(delphi_path, source_root, output):
    toolchain = Toolchain(Path(delphi_path))
    if toolchain.ide_version != "23.0" or not (toolchain.root / "bin/designide290.bpl").is_file():
        raise ValueError("Autopilot IDE package: validated BDS 23.0 / Win32 IDE only")
    source_root = Path(source_root).resolve()
    project = source_root / "Source/IdeBridge/Autopilot.IdeBridge.dproj"
    if not project.is_file():
        raise FileNotFoundError("Obtain the official Autopilot source including Source/IdeBridge")
    state = Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp"
    folder = state / "dependencies/builds" / ("ide-autopilot-" + uuid.uuid4().hex[:12])
    folder.mkdir(parents=True)
    env = toolchain.environment()
    command = [
        str(toolchain.msbuild(env)), str(project), "/t:Build", "/p:Platform=Win32",
        "/p:Config=Release", "/nologo", "/v:minimal", "/nr:false",
        f"/p:BDS={toolchain.root}", f"/p:BDSBIN={toolchain.root / 'bin'}",
        f"/p:BDSLIB={toolchain.root / 'lib'}",
        f"/p:DCC_BplOutput={folder}", f"/p:DCC_DcpOutput={folder}",
        f"/p:DCC_DcuOutput={folder}",
    ]
    code, log = await run_process(command, project.parent, env, 180)
    log_file = folder / "build.log"
    log_file.write_text(log, encoding="utf-8")
    packages = list(folder.glob("Autopilot.IdeBridge*.bpl"))
    if code or len(packages) != 1:
        raise RuntimeError(f"Autopilot IDE build failed; inspect {log_file}")
    source = packages[0]
    if pe_platform(source) != "Win32":
        raise ValueError("IDE bridge must match the Win32 IDE, not the debuggee")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    destination = state / "23.0/Win32" / ("autopilot-" + digest[:16]) / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        shutil.copy2(source, destination)
    key_name = r"Software\Embarcadero\BDS\23.0\Known Packages"
    old = []
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_name) as key:
        index = 0
        while True:
            try:
                name, value, kind = winreg.EnumValue(key, index)
            except OSError:
                break
            if Path(name).name.casefold() == source.name.casefold():
                old.append((name, value, kind))
            index += 1
        backup = destination.parent / "previous-registration.json"
        if not backup.exists():
            backup.write_text(json.dumps(old, indent=2), encoding="utf-8")
        for name, _, _ in old:
            winreg.DeleteValue(key, name)
        winreg.SetValueEx(key, str(destination), 0, winreg.REG_SZ, "Autopilot IDE bridge (BDS 23.0)")
    report = {
        "status": "installed", "delphi_root": str(toolchain.root),
        "ide_version": "23.0", "platform": "Win32", "package": str(destination),
        "source_root": str(source_root), "sha256": digest, "build_log": str(log_file),
        "registry": "HKCU\\" + key_name, "restart_required": True,
    }
    Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delphi-path", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(install(args.delphi_path, args.source_root, args.output))
