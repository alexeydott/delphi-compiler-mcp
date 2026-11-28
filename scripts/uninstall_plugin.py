"""Remove only this tool's package registration; keep binaries and other IDEs intact."""

import os
import winreg
from pathlib import Path

root = (Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp/23.0/Win32").resolve()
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
            and candidate.name.lower() == "delphimcpdebugger.bpl"
            and candidate.resolve().is_relative_to(root)
        ):
            names.append(name)
        index += 1
    for name in names:
        winreg.DeleteValue(key, name)
print("Removed package registrations:", len(names))
