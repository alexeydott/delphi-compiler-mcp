"""Set this MCP entry's recovery deadline while preserving other TOML settings."""

import argparse
import os
import tempfile
from pathlib import Path

import tomlkit


def configure(path: Path, seconds: int = 300):
    if seconds <= 0:
        raise ValueError("timeout must be positive")
    document = tomlkit.parse(path.read_text(encoding="utf-8-sig"))
    entry = document["mcp_servers"]["delphi-compiler-mcp"]
    entry["tool_timeout_sec"] = max(seconds, entry.get("tool_timeout_sec", 0))
    data = tomlkit.dumps(document)
    tomlkit.parse(data)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=path.parent,
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    configure(args.config, args.timeout)
