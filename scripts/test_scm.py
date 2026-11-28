"""Prepare fixtures as the user; run four disposable LocalService SCM scenarios elevated."""

import argparse
import asyncio
import contextlib
import ctypes
import hashlib
import json
import shutil
import subprocess
import time
import traceback
import uuid
from ctypes import wintypes as W
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.services import query_status, scm_api, service_evidence
from delphi_mcp_server.toolchain import Toolchain, decode_output, run_process


async def prepare(args):
    repo = Path(__file__).resolve().parents[1]
    server = DelphiMCPServer(delphi_path=Path(args.delphi_path))
    env = server.toolchain.environment()
    library = server.eurekalog.root / "Lib/Win32/Release/Studio29"
    generator = await server._compile_project(
        str(repo / "tests/eurekalog/MakeOptions.dpr"),
        search_paths=[str(library)],
        rebuild=True,
    )
    assert generator["success"], generator
    root = repo / "tests/artifacts/scm" / uuid.uuid4().hex[:12]
    rows = []
    for platform in ("Win32", "Win64"):
        folder = root / platform
        reports = folder / "reports"
        reports.mkdir(parents=True)
        project = folder / "ELService.dpr"
        shutil.copy2(repo / "tests/eurekalog/ELService.dpr", project)
        options, report = folder / "service.eof", reports / "service.el"
        code, output = await run_process(
            [
                str(Path(generator["output_dir"]) / "MakeOptions.exe"),
                "service",
                str(options),
                str(report),
            ],
            folder,
            env,
            30,
        )
        assert code == 0, output
        assert (await server.eurekalog.prepare(project, options, "Debug"))["success"]
        built = await server._compile_project(
            str(project),
            platform=platform,
            rebuild=True,
            search_paths=[
                str(server.eurekalog.root / f"Lib/{platform}/Release/Studio29")
            ],
            defines=["EUREKALOG", "EUREKALOG_VER7"],
            map_file=True,
        )
        assert built["success"], built
        target = Path(built["output_dir"]) / "ELService.exe"
        assert (await server.eurekalog.postprocess(project, target, options, "Debug"))[
            "success"
        ]
        assert (await server.eurekalog.module_info(target))[
            "eurekalog"
        ] == "code_and_data"
        # Only these disposable fixture files are granted to the service identity.
        subprocess.run(
            ["icacls", str(folder), "/grant", "*S-1-5-19:(OI)(CI)(RX)", "/T", "/Q"],
            check=True,
        )
        subprocess.run(
            ["icacls", str(reports), "/grant", "*S-1-5-19:(OI)(CI)(M)", "/T", "/Q"],
            check=True,
        )
        rows.append(
            {
                "platform": platform,
                "target": str(target),
                "report": str(report),
                "evidence": str(reports / "runtime.json"),
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }
        )
    manifest = root / "manifest.json"
    manifest.write_text(
        json.dumps(
            {"id": root.name, "delphi_path": args.delphi_path, "rows": rows}, indent=2
        ),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "manifest": str(manifest),
                "run_elevated": f'{repo / ".venv/Scripts/python.exe"} {Path(__file__).resolve()} --run "{manifest}"',
            }
        )
    )


def mutation_api():
    api = scm_api()
    signatures = {
        "CreateServiceW": (
            [
                W.HANDLE,
                W.LPCWSTR,
                W.LPCWSTR,
                W.DWORD,
                W.DWORD,
                W.DWORD,
                W.DWORD,
                W.LPCWSTR,
                W.LPCWSTR,
                ctypes.c_void_p,
                W.LPCWSTR,
                W.LPCWSTR,
                W.LPCWSTR,
            ],
            W.HANDLE,
        ),
        "StartServiceW": ([W.HANDLE, W.DWORD, ctypes.c_void_p], W.BOOL),
        "ControlService": ([W.HANDLE, W.DWORD, ctypes.c_void_p], W.BOOL),
        "DeleteService": ([W.HANDLE], W.BOOL),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    return api


def enable_debug_privilege():
    class Luid(ctypes.Structure):
        _fields_ = [("low", W.DWORD), ("high", W.LONG)]

    class Privileges(ctypes.Structure):
        _fields_ = [("count", W.DWORD), ("luid", Luid), ("attributes", W.DWORD)]

    api = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE)]
    api.LookupPrivilegeValueW.argtypes = [W.LPCWSTR, W.LPCWSTR, ctypes.POINTER(Luid)]
    api.AdjustTokenPrivileges.argtypes = [
        W.HANDLE,
        W.BOOL,
        ctypes.c_void_p,
        W.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    token = W.HANDLE()
    if not api.OpenProcessToken(W.HANDLE(-1), 0x28, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        privileges = Privileges()
        privileges.count, privileges.attributes = 1, 2
        if not api.LookupPrivilegeValueW(
            None, "SeDebugPrivilege", ctypes.byref(privileges.luid)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.set_last_error(0)
        if (
            not api.AdjustTokenPrivileges(
                token, False, ctypes.byref(privileges), 0, None, None
            )
            or ctypes.get_last_error()
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(token)


async def wait_state(api, handle, expected, timeout=45):
    deadline = time.monotonic() + timeout
    while True:
        status = query_status(api, handle)
        if status["state"] == expected:
            return status
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"SCM state timeout: expected {expected}, got {status}"
            )
        await asyncio.sleep(0.1)


async def runtime_evidence(path, mode, phase):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            if value["mode"] == mode and value["phase"] == phase:
                assert value["session_id"] == 0, value
                return value
        except (OSError, ValueError):
            pass
        await asyncio.sleep(0.05)
    raise AssertionError(
        f"Missing service identity/lifecycle evidence: {path}, {mode}, {phase}"
    )


async def terminate_owned_fixture(server, row, name, pid, folder):
    """Only a manifest-owned test PID with the exact prepared binary may be killed."""
    assert name.startswith("DelphiMcpTest_") and pid > 0
    target = Path(row["target"]).resolve()
    assert target.is_relative_to(folder.resolve()) and target.name == "ELService.exe"
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        W.HANDLE,
        W.DWORD,
        W.LPWSTR,
        ctypes.POINTER(W.DWORD),
    ]
    kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    handle = kernel.OpenProcess(0x1000 | 1 | 0x100000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = W.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        assert Path(buffer.value).resolve() == target, (
            "Refusing to terminate a different executable"
        )
        snapshot = folder / ("cleanup-threads-" + uuid.uuid4().hex[:8] + ".txt")
        try:
            await server.eurekalog.snapshot(pid, snapshot)
        finally:
            if not kernel.TerminateProcess(handle, 125):
                raise ctypes.WinError(ctypes.get_last_error())
            assert kernel.WaitForSingleObject(handle, 10000) == 0, (
                "Owned fixture did not exit"
            )
    finally:
        kernel.CloseHandle(handle)


async def cleanup_manifest(manifest):
    enable_debug_privilege()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    server = DelphiMCPServer(delphi_path=Path(data["delphi_path"]))
    api = mutation_api()
    manager = api.OpenSCManagerW(None, None, 3)
    if not manager:
        raise ctypes.WinError(ctypes.get_last_error())
    removed = []
    try:
        for row in data["rows"]:
            for mode in ("normal", "fault"):
                name = f"DelphiMcpTest_{data['id']}_{row['platform']}_{mode}"
                try:
                    status = service_evidence(name)
                except OSError as error:
                    if error.winerror == 1060:
                        continue
                    raise
                if status["process_id"]:
                    await terminate_owned_fixture(
                        server, row, name, status["process_id"], manifest.parent
                    )
                handle = api.OpenServiceW(manager, name, 0x10004)
                if handle:
                    try:
                        assert (
                            api.DeleteService(handle) or ctypes.get_last_error() == 1072
                        )
                    finally:
                        api.CloseServiceHandle(handle)
                elif ctypes.get_last_error() not in (1060, 1072):
                    raise ctypes.WinError(ctypes.get_last_error())
                removed.append(name)
        return {"success": True, "removed": removed}
    finally:
        api.CloseServiceHandle(manager)


async def run_manifest(manifest):
    enable_debug_privilege()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    api = mutation_api()
    manager = api.OpenSCManagerW(None, None, 3)
    if not manager:
        raise ctypes.WinError(ctypes.get_last_error())
    server = DelphiMCPServer(delphi_path=Path(data["delphi_path"]))
    results = []
    try:
        for row in data["rows"]:
            target = Path(row["target"])
            assert hashlib.sha256(target.read_bytes()).hexdigest() == row["sha256"], (
                "Fixture changed after preparation"
            )
            for mode in ("normal", "fault"):
                name = f"DelphiMcpTest_{data['id']}_{row['platform']}_{mode}"
                assert name.startswith("DelphiMcpTest_") and len(name) < 100
                command = subprocess.list2cmdline(
                    [
                        str(target),
                        "--service-name",
                        name,
                        "--mode",
                        mode,
                        "--evidence",
                        row["evidence"],
                    ]
                )
                handle = api.CreateServiceW(
                    manager,
                    name,
                    name,
                    0xF01FF,
                    0x10,
                    3,
                    1,
                    command,
                    None,
                    None,
                    None,
                    r"NT AUTHORITY\LocalService",
                    None,
                )
                if not handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    started = api.StartServiceW(handle, 0, None)
                    start_error = ctypes.get_last_error() if not started else 0
                    assert started or (mode == "fault" and start_error == 1066), (
                        start_error
                    )
                    if mode == "normal":
                        status = await wait_state(api, handle, "running")
                        evidence = await runtime_evidence(
                            Path(row["evidence"]), mode, "running"
                        )
                        assert status["process_id"] == evidence["pid"] > 0
                        _, observed = await server.mcp.call_tool(
                            "eurekalog_service_status", {"service_name": name}
                        )
                        assert (
                            observed["state"] == "running"
                            and observed["process_id"] == evidence["pid"]
                        ), observed
                        assert (
                            observed["config"]["account"].casefold()
                            == r"nt authority\localservice"
                        )
                        if row["platform"] == "Win64":
                            snapshot = manifest.parent / "service-threads.txt"
                            result = await server.eurekalog.snapshot(
                                evidence["pid"], snapshot
                            )
                            assert result["success"], result
                            assert "Thread" in decode_output(snapshot.read_bytes())
                        buffer = ctypes.create_string_buffer(64)
                        if not api.ControlService(handle, 1, buffer):
                            raise ctypes.WinError(ctypes.get_last_error())
                        stopped = await wait_state(api, handle, "stopped")
                        assert (
                            stopped["win32_exit_code"] == 0
                            and stopped["service_exit_code"] == 0
                        ), stopped
                        await runtime_evidence(Path(row["evidence"]), mode, "stopped")
                    else:
                        stopped = await wait_state(api, handle, "stopped")
                        evidence = await runtime_evidence(
                            Path(row["evidence"]), mode, "fault_reported"
                        )
                        assert (
                            stopped["win32_exit_code"] == 1066
                            and stopped["service_exit_code"] == 23
                        ), stopped
                        report = decode_output(Path(row["report"]).read_bytes())
                        assert (
                            "MCP EUREKA SERVICE SENTINEL" in report
                            and "FailWorker" in report
                            and "ELService.dpr" in report
                        )
                    results.append(
                        {
                            "platform": row["platform"],
                            "mode": mode,
                            "service_name": name,
                            "identity": evidence,
                            "stopped": stopped,
                            "passed": True,
                        }
                    )
                    print(row["platform"], mode, "SCM passed", flush=True)
                finally:
                    try:
                        if query_status(api, handle)["state"] != "stopped":
                            api.ControlService(
                                handle, 1, ctypes.create_string_buffer(64)
                            )
                            try:
                                await wait_state(api, handle, "stopped", timeout=10)
                            except AssertionError:
                                active = query_status(api, handle)
                                await terminate_owned_fixture(
                                    server,
                                    row,
                                    name,
                                    active["process_id"],
                                    manifest.parent,
                                )
                                await wait_state(api, handle, "stopped", timeout=10)
                    finally:
                        deleted = api.DeleteService(handle)
                        api.CloseServiceHandle(handle)
                        assert deleted, "Could not delete owned disposable service"
                deadline = time.monotonic() + 15
                while True:
                    probe = api.OpenServiceW(manager, name, 4)
                    if not probe:
                        assert ctypes.get_last_error() == 1060
                        break
                    api.CloseServiceHandle(probe)
                    if time.monotonic() >= deadline:
                        raise AssertionError("Owned service deletion did not complete")
                    await asyncio.sleep(0.1)
        assert len(results) == 4 and all(r["passed"] for r in results)
        return {"success": True, "scenarios": results, "services_removed": True}
    finally:
        api.CloseServiceHandle(manager)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--prepare", action="store_true")
    choice.add_argument("--run", type=Path)
    choice.add_argument("--cleanup", type=Path)
    parser.add_argument("--delphi-path", default=None)
    arguments = parser.parse_args()
    if arguments.prepare:
        arguments.delphi_path = str(
            Toolchain(
                Path(arguments.delphi_path) if arguments.delphi_path else None
            ).root
        )
        asyncio.run(prepare(arguments))
    else:
        selected = arguments.run or arguments.cleanup
        result_file = selected.parent / (
            "scm-results.json" if arguments.run else "cleanup-results.json"
        )
        with (
            (
                selected.parent
                / ("scm-run.log" if arguments.run else "cleanup-run.log")
            ).open("w", encoding="utf-8") as log,
            contextlib.redirect_stdout(log),
            contextlib.redirect_stderr(log),
        ):
            try:
                result = asyncio.run(
                    run_manifest(selected)
                    if arguments.run
                    else cleanup_manifest(selected)
                )
            except BaseException as error:
                traceback.print_exc()
                result = {"success": False, "error": str(error)}
            result_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
        raise SystemExit(0 if result["success"] else 1)
