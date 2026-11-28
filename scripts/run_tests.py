"""Reproducible test entry point; live IDE acceptance requires an explicit owned IDE PID."""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


async def main(args):
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    artifacts = root / "tests/artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "coverage", "erase"], check=True)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--parallel-mode",
            "-m",
            "pytest",
            "-q",
            "--junitxml=" + str(artifacts / "pytest.xml"),
        ]
    )
    if result.returncode:
        raise SystemExit(result.returncode)
    server = DelphiMCPServer()
    results = []
    for platform in ("Win32", "Win64"):
        built = await server._compile_project(
            str(root / "tests/native/BridgeTransportTests.dpr"),
            platform=platform,
            rebuild=True,
            search_paths=[str(server.toolchain.root / "source/DunitX")],
        )
        assert built["success"], built
        folder = Path(built["output_dir"])
        code, output = await run_process(
            [str(folder / "BridgeTransportTests.exe")],
            folder,
            server.toolchain.environment(),
            60,
        )
        (artifacts / f"native-{platform}.txt").write_text(output, encoding="utf-8")
        report = ET.parse(folder / "native-results.xml").getroot()
        assert (
            code == 0
            and report.attrib["total"] == "17"
            and report.attrib["errors"] == "0"
            and report.attrib["failures"] == "0"
        ), output
        shutil.copy2(
            folder / "native-results.xml", artifacts / f"native-{platform}.xml"
        )
        results.append(
            {
                "suite": "native",
                "platform": platform,
                "passed": 17,
                "build_log": built["log"],
            }
        )
    if args.eurekalog:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "coverage",
                "run",
                "--parallel-mode",
                "scripts/test_eurekalog.py",
            ]
        )
        if result.returncode:
            raise SystemExit(result.returncode)
    if args.ide_pid:
        command = [
            sys.executable,
            "scripts/live_debug.py",
            "--ide-pid",
            str(args.ide_pid),
        ]
        if args.bridge_dir:
            command += ["--bridge-dir", args.bridge_dir]
        env = dict(os.environ, DELPHI_MCP_TEST_COVERAGE="1")
        with (artifacts / "live-debug-output.txt").open("w", encoding="utf-8") as log:
            result = subprocess.run(
                command, env=env, stdout=log, stderr=subprocess.STDOUT
            )
        if result.returncode:
            raise SystemExit(result.returncode)
        with (artifacts / "data-breakpoints-output.txt").open(
            "w", encoding="utf-8"
        ) as log:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "run",
                    "--parallel-mode",
                    "scripts/test_data_breakpoints.py",
                    "--ide-pid",
                    str(args.ide_pid),
                    "--bridge-dir",
                    args.bridge_dir or str(server.debugger.discovery_dir),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        data_report = json.loads(
            (artifacts / "data-breakpoints.json").read_text(encoding="utf-8")
        )
        assert data_report["success"] and sorted(
            row["platform"] for row in data_report["scenarios"] if "platform" in row
        ) == ["Win32", "Win64"], data_report
        results.append(
            {
                "suite": "data_breakpoints",
                "report": str(artifacts / "data-breakpoints.json"),
                "platforms": 2,
            }
        )
    if args.gui:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "coverage",
                "run",
                "--parallel-mode",
                "scripts/test_gui_debug.py",
            ],
            check=True,
        )
    if args.agent_f9:
        subprocess.run(
            [sys.executable, "-m", "coverage", "run", "--parallel-mode", "scripts/test_agent_f9.py"],
            check=True,
        )
        agent_report = json.loads((artifacts / "agent-f9-results.json").read_text(encoding="utf-8"))
        assert agent_report["success"] and len(agent_report["scenarios"]) == 2
        assert {row["platform"] for row in agent_report["scenarios"]} == {"Win32", "Win64"}
        assert all(row["passed"] and row["startup_dialog_automated"] for row in agent_report["scenarios"])
        results.append({"suite": "agent_f9", "report": str(artifacts / "agent-f9-results.json"), "platforms": 2})
    if args.scm_results:
        scm = json.loads(Path(args.scm_results).read_text(encoding="utf-8"))
        assert scm["success"] and scm["services_removed"], scm
        assert len(scm["scenarios"]) == 4, scm
        results.append(
            {
                "suite": "scm",
                "report": str(Path(args.scm_results).resolve()),
                "passed": len(scm["scenarios"]),
            }
        )
    subprocess.run([sys.executable, "-m", "coverage", "combine"], check=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "json",
            "-o",
            str(artifacts / "coverage.json"),
        ],
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "coverage", "report", "--fail-under=100"], check=True
    )
    (artifacts / "test-run.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ide-pid", type=int)
    parser.add_argument("--bridge-dir")
    parser.add_argument("--eurekalog", action="store_true")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--agent-f9", action="store_true", help="Installed IDE/application bridges and autonomous ordinary F9 on Win32/Win64")
    parser.add_argument(
        "--scm-results", help="Previously completed elevated SCM acceptance JSON"
    )
    asyncio.run(main(parser.parse_args()))
