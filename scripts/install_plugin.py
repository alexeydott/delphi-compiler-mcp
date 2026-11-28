"""Build and register the design package only for the verified BDS 23.0 ABI."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import winreg
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer


async def install(root: Path, bridge_dir: Path | None = None):
    if bridge_dir is not None and not bridge_dir.is_absolute():
        raise ValueError("--bridge-dir must be absolute")
    if root.name.lower() in ("bin", "bin64"):
        root = root.parent
    root = root.resolve()
    if root.name != "23.0" or not (root / "bin/designide290.bpl").is_file():
        raise ValueError(
            "IDE package is verified for RAD Studio 12 / BDS 23.0 (Win32 IDE) only"
        )
    repo = Path(__file__).resolve().parents[1]
    server = DelphiMCPServer(root)
    result = await server._compile_project(
        str(repo / "rad_plugin/DelphiMcpDebugger.dproj"), config="Release", rebuild=True
    )
    if not result["success"]:
        raise RuntimeError(json.dumps(result, ensure_ascii=False))
    source = repo / "rad_plugin/out/23.0/Win32/Release/DelphiMcpDebugger.bpl"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    destination = (
        Path(os.environ["LOCALAPPDATA"])
        / "delphi-compiler-mcp/23.0/Win32"
        / digest[:16]
        / source.name
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        shutil.copy2(source, destination)
    # A hash-specific path allows an installed, loaded package to keep working
    # while the next version is installed for the next IDE restart.
    key_path = r"Software\Embarcadero\BDS\23.0\Known Packages"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        old = []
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
        winreg.SetValueEx(
            key,
            str(destination),
            0,
            winreg.REG_SZ,
            "Delphi Compiler MCP Debugger (BDS 23.0)",
        )
    print(
        json.dumps(
            {
                "package": str(destination),
                "sha256": digest,
                "registry": "HKCU\\" + key_path,
                "build_log": result["log"],
            },
            indent=2,
        )
    )
    if bridge_dir is not None:
        if not bridge_dir.is_absolute():
            raise ValueError("--bridge-dir must be absolute")
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\DelphiCompilerMCP\23.0"
        ) as key:
            winreg.SetValueEx(
                key, "BridgeDirectory", 0, winreg.REG_SZ, str(bridge_dir.resolve())
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delphi-path", type=Path, required=True)
    parser.add_argument("--bridge-dir", type=Path)
    args = parser.parse_args()
    asyncio.run(install(args.delphi_path, args.bridge_dir))
