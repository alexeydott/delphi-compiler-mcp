"""Remove only this tool's package registration; keep binaries and other IDEs intact."""

import argparse
import os
import winreg
from pathlib import Path

from delphi_mcp_server.toolchain import Toolchain

parser = argparse.ArgumentParser()
parser.add_argument("--delphi-path", type=Path)
args = parser.parse_args()
version = Toolchain(args.delphi_path).ide_version
if version != "23.0":
    raise SystemExit(
        f"No supported native package registration for BDS {version}; nothing removed"
    )
root = (
    Path(os.environ["LOCALAPPDATA"]) / f"delphi-compiler-mcp/{version}/Win32"
).resolve()
with winreg.CreateKey(
    winreg.HKEY_CURRENT_USER, r"Software\Embarcadero\BDS\23.0\Known Packages"
) as key:
    names = []
    index = 0
    while True:
        try:
            name, _, _ = winreg.EnumValue(key, index)
        except OSError:
            break
        candidate = Path(name)
        if (
            candidate.is_absolute()
            and candidate.name.lower() in ("delphimcpdebugger.bpl", "autopilot.idebridge290.bpl")
            and candidate.resolve().is_relative_to(root)
        ):
            names.append(name)
        index += 1
    for name in names:
        winreg.DeleteValue(key, name)
print("Removed package registrations:", len(names))
