"""Exercise the real PowerShell installer through dependency validation."""

import shutil
import subprocess
from pathlib import Path

from delphi_mcp_server.toolchain import Toolchain


def test_installer_forwards_optional_path_as_separate_arguments(tmp_path):
    installer = Path(__file__).resolve().parents[1] / "scripts/install.ps1"
    missing = tmp_path / "missing lookup with spaces"
    result = subprocess.run(
        [
            shutil.which("pwsh") or "powershell",
            "-NoProfile",
            "-File",
            str(installer),
            "-DelphiPath",
            str(Toolchain().root),
            "-LookupHome",
            str(missing),
            "-Offline",
            "-SkipPythonInstall",
            "-NoRegisterCodex",
        ],
        capture_output=True,
        timeout=30,
    )
    output = (result.stdout + result.stderr).decode("utf-8", errors="replace")
    assert result.returncode != 0
    assert "Explicit lookup home must contain" in output, output
    assert "unrecognized arguments" not in output, output
