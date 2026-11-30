"""Fresh generated MCP entries + installed IDE packages, Win32/Win64 acceptance.

Uses exact process configuration from README/installed-skill locations and a
private IDE registry root. Builds and debugger operations use actual MCP calls;
source fixtures and reports stay in ignored artifacts. Never opens user projects.
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
import winreg
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from start_test_ide import copy_key

from delphi_mcp_server.eurekalog import pe_platform
from delphi_mcp_server.toolchain import Toolchain, installed_configuration

ROOT = Path(__file__).resolve().parents[1]


async def main():
    p = installed_configuration()
    if not p:
        raise RuntimeError(
            "Run the installer before testing the installed MCP configuration"
        )
    tc = Toolchain(Path(p["delphi_root"]))
    if tc.ide_version != "23.0":
        raise RuntimeError(
            "Installed debugger acceptance is validated for BDS 23.0 only"
        )
    skill = Path.home() / ".codex/skills/delphi-compiler-mcp/references"
    skill_cfg = skill / "mcp_config.json"
    skill_entry = json.loads(skill_cfg.read_text(encoding="utf-8-sig"))["mcpServers"][
        "delphi-compiler-mcp"
    ]
    candidates = list(
        (Path(os.environ["LOCALAPPDATA"]) / "delphi-compiler-mcp/installations").glob(
            "*/mcp_config.json"
        )
    )
    cfg = None
    for path in candidates:
        try:
            entry = json.loads(path.read_text(encoding="utf-8-sig"))["mcpServers"][
                "delphi-compiler-mcp"
            ]
        except (OSError, ValueError, KeyError):
            continue
        if entry == skill_entry:
            cfg = path
            break
    if cfg is None:
        raise RuntimeError(
            "Generated and installed-skill MCP entries differ; refresh the installed skill"
        )
    routes = [("README", cfg), ("installed_skill", skill_cfg)]
    fixture = ROOT / "tests/artifacts/fresh-projects" / uuid.uuid4().hex[:12]
    fixture.mkdir(parents=True)
    for name in ("DebugTarget.dpr", "DebugTarget.dproj"):
        shutil.copy2(ROOT / "tests/fixtures" / name, fixture / name)
    source = fixture / "DebugTarget.dpr"
    project = fixture / "DebugTarget.dproj"
    lines = source.read_text().splitlines()
    stop_line = next(i for i, s in enumerate(lines, 1) if "BREAK_CALL" in s)
    keyname = r"Software\Embarcadero\BDS\23.0\Known Packages"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, keyname) as key:
        packages = []
        index = 0
        while True:
            try:
                name, _, _ = winreg.EnumValue(key, index)
            except OSError:
                break
            if Path(name).name.casefold() == "delphimcpdebugger.bpl":
                packages.append(Path(name))
            index += 1
    assert len(packages) == 1, packages
    debugger_package = packages[0]
    if p.get("components", {}).get("ide_autopilot", {}).get("status") != "installed":
        raise RuntimeError(
            "Run the full BDS 23.0 installer before installed-session acceptance"
        )
    pilot_package = Path(p["components"]["ide_autopilot"]["package"])
    report = {
        "success": False,
        "debugger_source_sha256": hashlib.sha256(
            (ROOT / "rad_plugin/Mcp.Debugger.pas").read_bytes()
        ).hexdigest(),
        "fixture_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "sessions": [],
        "scenarios": [],
        "calls": [],
        "loaded_packages": [],
    }
    ide = None
    owned_discovery = None
    try:
        for label, config in routes:
            entry = json.loads(config.read_text(encoding="utf-8-sig"))["mcpServers"][
                "delphi-compiler-mcp"
            ]
            # Exact generated process fields, with a different working directory.
            with tempfile.TemporaryDirectory(prefix="installed-mcp-client-") as cwd:
                params = StdioServerParameters(
                    command=entry["command"],
                    args=entry["args"],
                    env=entry.get("env"),
                    cwd=cwd,
                )
                async with stdio_client(params) as streams:
                    async with ClientSession(
                        *streams, read_timeout_seconds=timedelta(seconds=300)
                    ) as client:
                        init = await client.initialize()
                        listed = await client.list_tools()
                        names = [t.name for t in listed.tools]
                        assert len(names) == len(set(names)) == 74, names
                        assert {
                            "compile",
                            "build",
                            "debug_pause",
                            "gui_call",
                            "lsp_definition",
                            "dpt_project_info",
                            "rsm_analyze",
                            "eurekalog_info",
                        } <= set(names)
                        assert all(
                            t.inputSchema.get("type") == "object" for t in listed.tools
                        )

                        async def call(name, session_label=label, **args):
                            response = await client.call_tool(name, args)
                            assert not response.isError, (name, response)
                            value = response.structuredContent
                            if value is None:
                                value = json.loads(response.content[0].text)
                            report["calls"].append(
                                {
                                    "session": session_label,
                                    "tool": name,
                                    "arguments": args,
                                    "result": value,
                                }
                            )
                            print(session_label, name, flush=True)
                            return value

                        async def state(expected):
                            for _ in range(200):
                                value = await call("debug_status")
                                if value["state"] in expected:
                                    return value
                                await asyncio.sleep(0.1)
                            raise AssertionError(value)

                        async def evaluate(expression):
                            value = await call("debug_evaluate", expression=expression)
                            for _ in range(100):
                                if value.get("status") != "pending":
                                    return value
                                await asyncio.sleep(0.05)
                                value = await call(
                                    "debug_evaluation_result",
                                    evaluation_id=value["evaluation_id"],
                                )
                            raise AssertionError(value)

                        info = await call("toolchain_info")
                        assert (
                            Path(info["delphi_root"]) == tc.root
                            and info["ide_version"] == "23.0"
                        ), info
                        discovery = await call("debug_discovery_info")
                        report["sessions"].append(
                            {
                                "route": label,
                                "tool_count": 74,
                                "tools": names,
                                "server": init.serverInfo.model_dump(),
                                "exact_generated_entry": True,
                                "different_working_directory": True,
                                "entry_sha256": hashlib.sha256(
                                    json.dumps(entry, sort_keys=True).encode()
                                ).hexdigest(),
                            }
                        )
                        if ide is None:
                            token = uuid.uuid4().hex[:12]
                            registry_name = "DelphiMcpFresh" + token
                            reg = "Software\\Embarcadero\\" + registry_name + "\\23.0"
                            copy_key(r"Software\Embarcadero\BDS\23.0", reg)
                            for sub in ("Known Packages", "Experts"):
                                with winreg.CreateKey(
                                    winreg.HKEY_CURRENT_USER, reg + "\\" + sub
                                ) as key:
                                    remove = []
                                    i = 0
                                    while True:
                                        try:
                                            name, value, _ = winreg.EnumValue(key, i)
                                        except OSError:
                                            break
                                        path = Path(
                                            str(
                                                name
                                                if sub == "Known Packages"
                                                else value
                                            ).replace("$(BDS)", str(tc.root))
                                        )
                                        if not path.resolve().is_relative_to(tc.root):
                                            remove.append(name)
                                        i += 1
                                    for name in remove:
                                        winreg.DeleteValue(key, name)
                                    if sub == "Known Packages":
                                        for package in (
                                            debugger_package,
                                            pilot_package,
                                        ):
                                            winreg.SetValueEx(
                                                key,
                                                str(package),
                                                0,
                                                winreg.REG_SZ,
                                                "Owned fresh-session validation",
                                            )
                            env = tc.environment()
                            env["DELPHI_MCP_BRIDGE_DIR"] = discovery["directory"]
                            startup = subprocess.STARTUPINFO()
                            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                            startup.wShowWindow = 0
                            ide = subprocess.Popen(
                                [
                                    str(tc.root / "bin/bds.exe"),
                                    "-pDelphi",
                                    "-r" + registry_name,
                                    "-np",
                                    "-ns",
                                ],
                                env=env,
                                startupinfo=startup,
                            )
                        connected = False
                        for _ in range(300):
                            assert ide.poll() is None, "Owned IDE exited during startup"
                            response = await client.call_tool(
                                "debug_connect", {"ide_pid": ide.pid}
                            )
                            if not response.isError:
                                connected = True
                                break
                            await asyncio.sleep(0.2)
                        assert connected, (
                            "Owned installed IDE bridge did not become ready"
                        )
                        if owned_discovery is None:
                            endpoint_file = (
                                Path(discovery["directory"]) / f"{ide.pid}.json"
                            )
                            owned_discovery = (
                                endpoint_file,
                                hashlib.sha256(endpoint_file.read_bytes()).digest(),
                            )
                        if not report["loaded_packages"]:
                            command = f"@((Get-Process -Id {ide.pid}).Modules | Where-Object {{ $_.ModuleName -like 'Autopilot.IdeBridge*.bpl' -or $_.ModuleName -eq 'DelphiMcpDebugger.bpl' }} | Select-Object -ExpandProperty FileName) | ConvertTo-Json -Compress"
                            shell = (
                                Path(os.environ["WINDIR"])
                                / "SysWOW64/WindowsPowerShell/v1.0/powershell.exe"
                            )
                            loaded = subprocess.run(
                                [str(shell), "-NoProfile", "-Command", command],
                                capture_output=True,
                                check=True,
                            )
                            modules = json.loads(loaded.stdout.decode("utf-8-sig"))
                            assert {x.casefold() for x in modules} == {
                                str(debugger_package).casefold(),
                                str(pilot_package).casefold(),
                            }, modules
                            report["loaded_packages"] = modules
                        try:
                            for platform in ("Win32", "Win64"):
                                active = False
                                try:
                                    built = await call(
                                        "build",
                                        project=str(project),
                                        platform=platform,
                                        config="Debug",
                                    )
                                    assert built["success"], built
                                    compiled = await call(
                                        "compile",
                                        project=str(project),
                                        platform=platform,
                                        config="Debug",
                                    )
                                    assert compiled["success"], compiled
                                    prepared = await call(
                                        "debug_prepare_project",
                                        project=str(project),
                                        platform=platform,
                                        config="Debug",
                                    )
                                    exe = Path(prepared["target"])
                                    assert (
                                        pe_platform(exe) == platform
                                        and exe.with_suffix(".rsm").stat().st_size > 0
                                    )
                                    paths = prepared["debug_source_paths"]
                                    assert (
                                        not paths["unresolved"]
                                        and str(source.parent) in paths["directories"]
                                    ), paths
                                    await call(
                                        "debug_set_breakpoint",
                                        file=str(source),
                                        line=stop_line,
                                    )
                                    active = True
                                    await call(
                                        "debug_launch",
                                        project=str(project),
                                        platform=platform,
                                        config="Debug",
                                    )
                                    stopped = await call(
                                        "debug_wait_for_stop", timeout=20
                                    )
                                    assert (
                                        stopped["state"] == "stopped"
                                        and stopped["thread"]["line"] == stop_line
                                    ), stopped
                                    assert (
                                        Path(stopped["thread"]["file"]).resolve()
                                        == source
                                    ), stopped
                                    before = await evaluate("Value")
                                    assert (
                                        before["success"] and before["value"] == "40"
                                    ), before
                                    stack = await call("debug_stack_trace")
                                    assert stack["frames"], stack
                                    await call("debug_step_into")
                                    stepped = await call(
                                        "debug_wait_for_stop", timeout=20
                                    )
                                    assert stepped["state"] == "stopped", stepped
                                    await call("debug_step_over")
                                    stepped = await call(
                                        "debug_wait_for_stop", timeout=20
                                    )
                                    assert stepped["state"] == "stopped", stepped
                                    inside = next(
                                        i
                                        for i, text in enumerate(lines, 1)
                                        if "BREAK_INSIDE" in text
                                    )
                                    for _ in range(4):
                                        if stepped["thread"]["line"] == inside:
                                            break
                                        await call("debug_step_over")
                                        stepped = await call(
                                            "debug_wait_for_stop", timeout=20
                                        )
                                    assert stepped["thread"]["line"] == inside, stepped
                                    local = await evaluate("LocalValue")
                                    assert (
                                        local["success"] and local["value"] == "42"
                                    ), local
                                    await call("debug_step_out")
                                    stepped = await call(
                                        "debug_wait_for_stop", timeout=20
                                    )
                                    assert stepped["state"] == "stopped", stepped
                                    after_line = next(
                                        i
                                        for i, text in enumerate(lines, 1)
                                        if "BREAK_AFTER" in text
                                    )
                                    await call(
                                        "debug_set_breakpoint",
                                        file=str(source),
                                        line=after_line,
                                    )
                                    await call("debug_continue")
                                    assigned = await call(
                                        "debug_wait_for_stop", timeout=20
                                    )
                                    assert assigned["thread"]["line"] == after_line, (
                                        assigned
                                    )
                                    after = await evaluate("Value")
                                    assert (
                                        after["success"] and after["value"] == "42"
                                    ), after
                                    await call(
                                        "debug_remove_breakpoint",
                                        file=str(source),
                                        line=after_line,
                                    )
                                    await call(
                                        "debug_remove_breakpoint",
                                        file=str(source),
                                        line=stop_line,
                                    )
                                    active = False
                                    await call("debug_continue")
                                    await state({"no_process", "terminated"})
                                    run = subprocess.run(
                                        [str(exe)], capture_output=True, timeout=15
                                    )
                                    assert (
                                        run.returncode == 0
                                        and run.stdout.strip() == b"Value=42"
                                    ), run
                                    for mode in ("--wait", "--busy", "--hang"):
                                        await call(
                                            "debug_launch",
                                            project=str(project),
                                            platform=platform,
                                            config="Debug",
                                            args=[mode],
                                        )
                                        running = await state({"running"})
                                        baseline = running["address_breakpoint_count"]
                                        await asyncio.sleep(0.2)
                                        for _ in range(2):
                                            pause = await call("debug_pause")
                                            assert (
                                                pause["accepted"]
                                                and pause["method"]
                                                == platform.lower() + "_break_in"
                                            ), pause
                                            paused = await call(
                                                "debug_wait_for_stop", timeout=20
                                            )
                                            assert (
                                                paused["state"] == "stopped"
                                                and not paused.get("pause_pending")
                                                and paused["address_breakpoint_count"]
                                                == baseline
                                            ), paused
                                            await call("debug_continue")
                                            await state({"running"})
                                        await call("debug_stop")
                                        await state({"no_process", "terminated"})
                                    report["scenarios"].append(
                                        {
                                            "route": label,
                                            "platform": platform,
                                            "build": True,
                                            "compile": True,
                                            "rsm": True,
                                            "source_found": True,
                                            "value_before": 40,
                                            "value_after": 42,
                                            "local_value": 42,
                                            "output": "Value=42",
                                            "pause_resume_cycles": 6,
                                            "pause_modes": [
                                                "sleep_loop",
                                                "busy_loop",
                                                "kernel_wait",
                                            ],
                                            "passed": True,
                                        }
                                    )
                                finally:
                                    current = await call("debug_status")
                                    if current["state"] not in (
                                        "no_process",
                                        "terminated",
                                    ):
                                        await call("debug_stop")
                                    if active:
                                        await call(
                                            "debug_remove_breakpoint",
                                            file=str(source),
                                            line=stop_line,
                                        )
                        finally:
                            await call("debug_disconnect")
        report["success"] = True
    finally:
        if ide is not None and ide.poll() is None:
            ide.terminate()
            ide.wait(timeout=15)
        if owned_discovery is not None:
            endpoint_file, digest = owned_discovery
            if (
                endpoint_file.is_file()
                and hashlib.sha256(endpoint_file.read_bytes()).digest() == digest
            ):
                endpoint_file.unlink()  # Only this exact terminated IDE's discovery file.
        (ROOT / "tests/artifacts/fresh-installed-session-results.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "success": report["success"],
                "sessions": len(report["sessions"]),
                "scenarios": report["scenarios"],
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
