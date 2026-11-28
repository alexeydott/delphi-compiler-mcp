"""Shared bridge discovery configuration (also read by the IDE package)."""

from __future__ import annotations

import os
from pathlib import Path


def bridge_directory(
    explicit: Path | str | None = None, version: str = "23.0"
) -> tuple[Path, str]:
    value = explicit
    source = "argument"
    if value is None:
        value = os.environ.get("DELPHI_MCP_BRIDGE_DIR")
        source = "environment"
    if value is None and os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, rf"Software\DelphiCompilerMCP\{version}"
            ) as key:
                value = winreg.QueryValueEx(key, "BridgeDirectory")[0]
                source = "registry"
        except FileNotFoundError:
            pass
    if value is None:
        value = (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "delphi-compiler-mcp"
            / "bridges"
        )
        source = "default"
    path = Path(os.path.expandvars(str(value))).expanduser()
    if not path.is_absolute():
        raise ValueError("Bridge directory must be an absolute path")
    return path.resolve(), source
