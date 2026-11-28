"""Selected-installation handler for compatible dpt://openunit links."""

import argparse
import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .debugger import BridgeError
from .lsp import source_text
from .server import DelphiMCPServer


def parse_url(url):
    if len(url) > 32768 or any(ord(c) < 32 for c in url):
        raise ValueError("Invalid DPT URL length/control characters")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "dpt"
        or parsed.netloc.lower() != "openunit"
        or parsed.path not in ("", "/")
        or parsed.fragment
    ):
        raise ValueError("Only dpt://openunit/?file=... links are supported")
    values = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    if set(values) - {"file", "line", "member", "ide_pid"} or any(
        len(v) != 1 for v in values.values()
    ):
        raise ValueError("Unknown or duplicate DPT URL parameters")
    file = Path(values.get("file", [""])[0])
    if (
        not file.is_absolute()
        or len(file.drive) != 2
        or not file.is_file()
        or file.suffix.lower() not in (".pas", ".pp", ".inc", ".dpr", ".dpk")
    ):
        raise ValueError(
            "DPT link requires an existing local absolute Pascal source file"
        )
    line = int(values.get("line", ["1"])[0])
    pid = int(values["ide_pid"][0]) if "ide_pid" in values else None
    if line < 1 or (pid is not None and pid < 1):
        raise ValueError("Line and optional IDE PID must be positive")
    member = values.get("member", [""])[0]
    if member:
        if "line" in values or len(member) > 512:
            raise ValueError(
                "Use either line or member, with member up to 512 characters"
            )
        text = source_text(file)
        implementation = re.search(r"(?im)^\s*implementation\b", text)
        if implementation is None:
            raise ValueError("Member implementation section not found")
        pattern = (
            r"(?im)^[ \t]*(?:class[ \t]+)?(?:procedure|function|constructor|destructor)[ \t]+"
            + re.escape(member)
            + r"\b"
        )
        matches = list(re.finditer(pattern, text[implementation.end() :]))
        if len(matches) != 1:
            raise ValueError(
                "Member implementation is absent or overloaded; resolve with LSP and pass its line"
            )
        line = text.count("\n", 0, implementation.end() + matches[0].start()) + 1
    return {"file": str(file.resolve()), "line": line, "ide_pid": pid}


def make_url(file, line=1, ide_pid=None):
    values = {"file": str(Path(file).resolve()), "line": line}
    if ide_pid is not None:
        values["ide_pid"] = ide_pid
    url = "dpt://openunit/?" + urlencode(values)
    parse_url(url)
    return url


async def open_url(url, server):
    target = parse_url(url)
    pid = target.pop("ide_pid")
    bridge = server.debugger
    try:
        if pid is None and not bridge.endpoints():
            process = subprocess.Popen(
                [str(server.toolchain.root / "bin/bds.exe"), "-np", "-ns"],
                env=server.toolchain.environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
            deadline = time.monotonic() + 60
            while True:
                if process.poll() is not None:
                    raise RuntimeError(
                        "Selected IDE exited before its bridge became ready"
                    )
                try:
                    await bridge.connect(process.pid)
                    break
                except (BridgeError, OSError):
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            "Selected IDE bridge did not become ready; restart the installed IDE package"
                        ) from None
                    await asyncio.sleep(0.2)
        else:
            await bridge.connect(pid)
        return await bridge.call("debug/openUnit", target)
    finally:
        await bridge.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--profile", type=Path, required=True)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8-sig"))
    server = DelphiMCPServer(
        delphi_path=Path(profile["delphi_root"]),
        bridge_dir=Path(profile["bridge_directory"])
        if profile.get("bridge_directory")
        else None,
    )
    log = server.log_dir / ("dpt-url-" + str(time.time_ns()) + ".json")
    try:
        result = asyncio.run(open_url(args.url, server))
        log.write_text(
            json.dumps({"success": True, "result": result}), encoding="utf-8"
        )
    except Exception as error:
        log.write_text(
            json.dumps({"success": False, "error": str(error)}), encoding="utf-8"
        )
        if sys.stderr is not None:
            print(str(error) + "; log: " + str(log), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
