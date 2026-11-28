"""Build isolated EurekaLog fixtures and verify real reports; GUI triggered via Autopilot."""

import argparse
import asyncio
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import (
    decode_output,
    installed_configuration,
    run_process,
)


async def main(scenario=None):
    repo = Path(__file__).resolve().parents[1]
    server = DelphiMCPServer()

    async def call(name, **arguments):
        _, result = await server.mcp.call_tool(name, arguments)
        return result

    info = await call("eurekalog_info")
    assert Path(info["postprocessor"]).is_file()
    sdk = await call("eurekalog_dbghelp", platform="Win64")
    assert sdk["candidates"]
    service = await call("eurekalog_service_status", service_name="EventLog")
    assert service["success"], service
    env = server.toolchain.environment()
    library = server.eurekalog.root / "Lib/Win32/Release/Studio29"
    gen = await server._compile_project(
        str(repo / "tests/eurekalog/MakeOptions.dpr"),
        rebuild=True,
        search_paths=[str(library)],
    )
    assert gen["success"], gen
    generator = Path(gen["output_dir"]) / "MakeOptions.exe"
    result_file = repo / "tests/artifacts/eurekalog-results.json"
    results = (
        [r for r in json.loads(result_file.read_text()) if r["scenario"] != scenario]
        if scenario and result_file.exists()
        else []
    )
    for platform in ("Win32", "Win64"):
        for kind, name in [
            ("console", "ELConsole"),
            ("dll", "ELLibrary"),
            ("service", "ELService"),
            ("gui", "ELGui"),
        ]:
            if scenario and kind != scenario:
                continue
            folder = repo / "tests/artifacts/eurekalog" / platform / kind
            folder.mkdir(parents=True, exist_ok=True)
            project = folder / (name + ".dpr")
            shutil.copy2(repo / "tests/eurekalog" / (name + ".dpr"), project)
            options = folder / (name + ".eof")
            report = folder / (kind + ".el")
            if report.exists():
                report.rename(
                    folder / (kind + "-previous-" + uuid.uuid4().hex[:8] + ".el")
                )
            code, text = await run_process(
                [str(generator), kind, str(options), str(report)], folder, env, 30
            )
            assert code == 0, text
            prepared = await call(
                "eurekalog_prepare",
                project=str(project),
                settings_file=str(options),
                config="Debug",
            )
            assert prepared["success"], prepared
            paths = [str(server.eurekalog.root / f"Lib/{platform}/Release/Studio29")]
            defines = ["EUREKALOG", "EUREKALOG_VER7"]
            if kind == "gui":
                bridge_source = (
                    installed_configuration()
                    .get("components", {})
                    .get("autopilot", {})
                    .get("bridge_source")
                )
                if not bridge_source:
                    raise ValueError(
                        "Run the installer to record the Autopilot bridge source path"
                    )
                paths += [bridge_source]
                defines += ["AUTOPILOT"]
            built = await server._compile_project(
                str(project),
                platform=platform,
                rebuild=True,
                search_paths=paths,
                defines=defines,
                map_file=True,
            )
            assert built["success"], built
            target = Path(built["output_dir"]) / (
                name + (".dll" if kind == "dll" else ".exe")
            )
            processed = await call(
                "eurekalog_postprocess",
                project=str(project),
                target=str(target),
                settings_file=str(options),
                config="Debug",
            )
            assert processed["success"], processed
            info = await call("eurekalog_module_info", image=str(target))
            (folder / "module-info.txt").write_text(info["output"], encoding="utf-8")
            assert info["eurekalog"] == "code_and_data", info
            row = {
                "platform": platform,
                "scenario": kind,
                "target": str(target),
                "report": str(report),
                "build_log": built["log"],
                "instrumentation": info["eurekalog"],
            }
            if kind == "gui":
                startup = subprocess.STARTUPINFO()
                startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startup.wShowWindow = 0
                target_process = subprocess.Popen(
                    [str(target)], cwd=folder, startupinfo=startup
                )
                try:
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline:
                        attached = await call(
                            "gui_call",
                            tool="attach",
                            arguments={"pid": target_process.pid},
                        )
                        if attached["response"].get("count") == 1:
                            break
                        if target_process.poll() is not None:
                            raise AssertionError("GUI exited before bridge startup")
                        await asyncio.sleep(0.1)
                    await call("gui_backend_info", tool="click")
                    gui_result = await call(
                        "gui_run_scenario",
                        pid=target_process.pid,
                        steps=[
                            {
                                "tool": "get_text",
                                "arguments": {"path": "ELGuiForm"},
                                "expect": {
                                    "result.text": "Delphi MCP EurekaLog GUI test"
                                },
                            },
                            {
                                "tool": "click",
                                "arguments": {"path": "ELGuiForm.btnTrigger"},
                            },
                        ],
                    )
                    assert gui_result["success"], gui_result
                    while not report.exists() and time.monotonic() < deadline:
                        await asyncio.sleep(0.1)
                    text = decode_output(report.read_bytes())
                    assert (
                        "MCP EUREKA GUI SENTINEL" in text
                        and "FailOutsideBridge" in text
                    )
                    row["runtime"] = "passed"
                    row["gui_steps_passed"] = gui_result["passed"]
                    row["report_bytes"] = report.stat().st_size
                finally:
                    if target_process.poll() is None:
                        target_process.terminate()
                        target_process.wait(timeout=10)
            else:
                command = [str(target)]
                expected = 23
                if kind == "dll":
                    host = await server._compile_project(
                        str(repo / "tests/eurekalog/DllHost.dpr"),
                        platform=platform,
                        rebuild=True,
                    )
                    assert host["success"], host
                    command = [
                        str(Path(host["output_dir"]) / "DllHost.exe"),
                        str(target),
                    ]
                    expected = 0
                if kind == "service":
                    command += ["--console-test"]
                    row["service_scope"] = (
                        "same worker/report path executed in console mode; SCM installation/start not tested (current token not elevated)"
                    )
                code, text = await run_process(command, folder, env, 30)
                assert code == expected, (code, text)
                assert report.is_file(), report
                text = decode_output(report.read_bytes())
                assert f"MCP EUREKA {kind.upper()} SENTINEL" in text, text[:2000]
                assert name + ".dpr" in text, "source line missing in report"
                row["runtime"] = "passed"
                row["exit_code"] = code
                row["report_bytes"] = report.stat().st_size
            results.append(row)
            print(platform, kind, row["runtime"], flush=True)
    expected = {
        (p, k) for p in ("Win32", "Win64") for k in ("console", "dll", "service", "gui")
    }
    assert {(r["platform"], r["scenario"]) for r in results} == expected, results
    assert all(r.get("runtime") == "passed" for r in results), results
    (repo / "tests/artifacts/eurekalog-results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    await server.gui.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["console", "dll", "service", "gui"])
    asyncio.run(main(parser.parse_args().scenario))
