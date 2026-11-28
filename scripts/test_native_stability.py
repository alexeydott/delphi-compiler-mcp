"""Repeat fresh native runner processes; never retry a failed RPC in-place."""

import argparse
import asyncio
import json
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


async def main(args):
    repo = Path(__file__).resolve().parents[1]
    folder = repo / "tests/artifacts/native-stability" / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    server = DelphiMCPServer()
    rows = []
    for platform in args.platform or ("Win32", "Win64"):
        for index in range(args.runs):
            if index == 0 or args.rebuild_each:
                built = await server._compile_project(
                    str(repo / "tests/native/BridgeTransportTests.dpr"),
                    platform=platform,
                    rebuild=True,
                    search_paths=[str(server.toolchain.root / "source/DunitX")],
                )
                assert built["success"], built
                output = Path(built["output_dir"])
            xml = output / "native-results.xml"
            xml.unlink(missing_ok=True)
            command = [str(output / "BridgeTransportTests.exe")]
            if args.cold_start:
                command.append("--cold-start")
            code, text = await run_process(
                command,
                output,
                server.toolchain.environment(),
                60,
            )
            log = folder / f"{platform}-{index:03d}.txt"
            log.write_text(text, encoding="utf-8")
            counts = {}
            if xml.is_file():
                report = ET.parse(xml).getroot()
                counts = report.attrib
                (folder / f"{platform}-{index:03d}.xml").write_bytes(xml.read_bytes())
            expected = 1 if args.cold_start else 17
            passed = (
                code == 0
                and counts.get("total") == str(expected)
                and all(
                    counts.get(k) == "0"
                    for k in ("errors", "failures", "ignored", "skipped")
                )
            )
            rows.append(
                {
                    "platform": platform,
                    "run": index,
                    "passed": passed,
                    "exit_code": code,
                    "counts": counts,
                    "log": str(log),
                }
            )
            (folder / "results.json").write_text(
                json.dumps(
                    {"success": all(r["passed"] for r in rows), "runs": rows}, indent=2
                ),
                encoding="utf-8",
            )
            print(platform, index, "PASS" if passed else "FAIL", str(log), flush=True)
            if not passed:
                print(text[-1600:], flush=True)
    print("Report:", folder / "results.json", flush=True)
    return 0 if all(r["passed"] for r in rows) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--platform", action="append", choices=["Win32", "Win64"])
    parser.add_argument("--rebuild-each", action="store_true")
    parser.add_argument(
        "--cold-start",
        action="store_true",
        help="Only the first unauthenticated connection in each fresh process",
    )
    arguments = parser.parse_args()
    if arguments.runs < 1:
        parser.error("runs must be positive")
    sys.exit(asyncio.run(main(arguments)))
