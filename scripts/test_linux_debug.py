"""Reproducible Linux64 build/debug acceptance; all evidence stays ignored."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import uuid
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def main(args):
    ide = {"pid": args.ide_pid, "bridge_dir": args.bridge_dir}
    cfg = json.loads(Path(args.client_config).read_text(encoding="utf-8-sig"))[
        "mcpServers"
    ]["delphi-compiler-mcp"]
    if args.project:
        project = Path(args.project).resolve()
        if not project.is_relative_to(ROOT / "tests/artifacts"):
            raise ValueError(
                "Only disposable fixtures under tests/artifacts are accepted"
            )
    else:
        fixture = ROOT / "tests/artifacts/linux-projects" / uuid.uuid4().hex[:12]
        fixture.mkdir(parents=True)
        for name in ("LinuxTarget.dpr", "LinuxTarget.dproj"):
            shutil.copy2(ROOT / "tests/fixtures" / name, fixture / name)
        project = fixture / "LinuxTarget.dproj"
    source = str(project.with_suffix(".dpr"))
    project = str(project)
    selections = {
        key: value
        for key, value in [
            ("remote_profile", args.remote_profile),
            ("sdk_name", args.sdk_name),
        ]
        if value is not None
    }
    markers = {
        key: next(
            i
            for i, s in enumerate(Path(source).read_text().splitlines(), 1)
            if key in s
        )
        for key in ("LINUX_CALL", "LINUX_INSIDE", "LINUX_AFTER")
    }
    report = {"success": False, "calls": []}
    owned_points = set()
    expected_target = (
        Path(project).parent / ".mcp-build/Linux64/Debug" / Path(project).stem
    )
    params = StdioServerParameters(
        command=cfg["command"],
        args=[
            *cfg["args"],
            *(["--bridge-dir", ide["bridge_dir"]] if ide["bridge_dir"] else []),
        ],
        env=cfg.get("env"),
        cwd=str(ROOT),
    )
    try:
        async with stdio_client(params) as streams:
            async with ClientSession(
                *streams, read_timeout_seconds=timedelta(seconds=300)
            ) as session:
                await session.initialize()
                assert len((await session.list_tools()).tools) == 75
                await session.call_tool("list_build_platforms", {})

                async def call(name, allow_error=False, **args):
                    r = await session.call_tool(name, args)
                    value = r.structuredContent
                    if value is None:
                        text = "\n".join(c.text for c in r.content if c.type == "text")
                        try:
                            value = json.loads(text)
                        except ValueError:
                            value = {"error": text}
                    report["calls"].append(
                        {
                            "tool": name,
                            "arguments": args,
                            "result": value,
                            "isError": r.isError,
                        }
                    )
                    if not r.isError and name == "debug_set_breakpoint":
                        owned_points.add((args["file"], args["line"]))
                    if not r.isError and name == "debug_remove_breakpoint":
                        owned_points.discard((args["file"], args["line"]))
                    print(name, flush=True)
                    if not allow_error:
                        assert not r.isError, (name, value)
                    return value

                async def evaluate(expression):
                    v = await call("debug_evaluate", expression=expression)
                    for _ in range(100):
                        if v.get("status") != "pending":
                            return v
                        await asyncio.sleep(0.1)
                        v = await call(
                            "debug_evaluation_result", evaluation_id=v["evaluation_id"]
                        )
                    raise AssertionError(v)

                try:
                    initial = await call("debug_connect", ide_pid=ide["pid"])
                    if initial["state"] in ("running", "stopped", "exception", "fault"):
                        assert (
                            Path(initial.get("local_project_target", "")).resolve()
                            == expected_target.resolve()
                        ), "Another debuggee is active; preserving it"
                        await call("debug_stop")
                        await call("debug_wait_for_stop", timeout=20)
                    pre = await call(
                        "debug_prepare_project",
                        project=project,
                        platform="Linux64",
                        add_platform=True,
                        test_connection=True,
                        **selections,
                    )
                    assert pre["linux"]["ready"]
                    for option in (
                        {"remote_profile": "__nonexistent_linux_profile__"},
                        {"sdk_name": "__nonexistent_linux_sdk__"},
                        {"config": "Release"},
                    ):
                        bad = await call(
                            "debug_prepare_project",
                            allow_error=True,
                            project=project,
                            platform="Linux64",
                            **option,
                        )
                        assert "error" in bad, bad
                    built = await call(
                        "build",
                        project=project,
                        platform="Linux64",
                        config="Debug",
                        msbuild_properties=pre["linux"]["msbuild_properties"],
                    )
                    assert built["success"], built
                    assert Path(pre["target"]).resolve() == expected_target.resolve(), (
                        "Fixture output escaped the owned build directory"
                    )
                    assert Path(pre["target"]).read_bytes()[:4] == b"\x7fELF"
                    report["target_sha256"] = hashlib.sha256(
                        Path(pre["target"]).read_bytes()
                    ).hexdigest()
                    report["project"] = project
                    report["source_sha256"] = hashlib.sha256(
                        Path(source).read_bytes()
                    ).hexdigest()
                    existing = await call("debug_list_breakpoints")
                    assert not any(
                        Path(point["file"]).resolve() == Path(source).resolve()
                        and point["line"] in markers.values()
                        for point in existing["breakpoints"]
                    ), "Use a clean disposable fixture; preserving existing breakpoints"
                    target = Path(pre["target"])
                    original_binary = target.read_bytes()
                    try:
                        for invalid in (
                            b"MZ" + bytes(62),
                            original_binary[:4] + bytes(60),
                        ):
                            target.write_bytes(invalid)
                            refused = await call(
                                "debug_launch",
                                allow_error=True,
                                project=project,
                                platform="Linux64",
                            )
                            assert "ELF" in refused.get("error", ""), refused
                    finally:
                        target.write_bytes(original_binary)
                    await call(
                        "debug_set_breakpoint", file=source, line=markers["LINUX_CALL"]
                    )
                    await call(
                        "debug_launch",
                        project=project,
                        platform="Linux64",
                        args=["hello world", "quote' $HOME \\"],
                    )
                    stop = await call("debug_wait_for_stop", timeout=45)
                    assert stop["matched"] and stop["state"] == "stopped", stop
                    status = await call("debug_status")
                    assert (
                        status["process_scope"] == "remote"
                        and status["thread"]["line"] == markers["LINUX_CALL"]
                    ), status
                    assert (
                        "attach" not in status["capabilities"]
                        and "data_breakpoints" not in status["capabilities"]
                    )
                    await call("debug_threads")
                    await call("debug_stack_trace")
                    assert (await evaluate("Value"))["value"] == "40"
                    first = await evaluate("FirstArg")
                    second = await evaluate("SecondArg")
                    assert "hello world" in first["value"], first
                    assert (await evaluate("FirstLength"))["value"] == str(
                        len("hello world")
                    )
                    assert (await evaluate("SecondLength"))["value"] == str(
                        len("quote' $HOME \\")
                    ), second
                    assert "$HOME" in second["value"] and "quote" in second["value"], (
                        second
                    )
                    await call("debug_step_into")
                    await call("debug_wait_for_stop", timeout=20)
                    for _ in range(7):
                        s = await call("debug_status")
                        if s.get("thread", {}).get("line") == markers["LINUX_INSIDE"]:
                            break
                        await call("debug_step_over")
                        await call("debug_wait_for_stop", timeout=20)
                    assert (await evaluate("LocalValue"))["value"] == "42"
                    await call("debug_step_out")
                    await call("debug_wait_for_stop", timeout=20)
                    await call(
                        "debug_set_breakpoint",
                        file=source,
                        line=markers["LINUX_AFTER"],
                        condition="Value=42",
                    )
                    await call(
                        "debug_remove_breakpoint",
                        file=source,
                        line=markers["LINUX_CALL"],
                    )
                    await call("debug_continue")
                    await call("debug_wait_for_stop", timeout=20)
                    assert (await evaluate("Value"))["value"] == "42"
                    await call(
                        "debug_remove_breakpoint",
                        file=source,
                        line=markers["LINUX_AFTER"],
                    )
                    await call("debug_continue")
                    await call("debug_wait_for_stop", timeout=20)
                    await call(
                        "debug_launch",
                        project=project,
                        platform="Linux64",
                        args=["--wait"],
                    )
                    for _ in range(100):
                        status = await call("debug_status")
                        if status["state"] == "running":
                            break
                        await asyncio.sleep(0.1)
                    assert status["state"] == "running", status
                    await asyncio.sleep(0.5)
                    for _ in range(2):
                        pause = await call("debug_pause")
                        assert pause["method"] == "linux_native"
                        stopped = await call("debug_wait_for_stop", timeout=20)
                        assert stopped["matched"] and stopped["state"] in (
                            "stopped",
                            "exception",
                            "fault",
                        ), stopped
                        await call("debug_continue")
                        await asyncio.sleep(0.25)
                    await call("debug_stop")
                    rejected = await call(
                        "debug_attach", allow_error=True, process_id=1
                    )
                    assert "not supported" in rejected.get("error", ""), rejected
                    report["success"] = True
                finally:
                    try:
                        status = await call("debug_status")
                        target = status.get("local_project_target")
                        if (
                            target
                            and Path(target).resolve() == expected_target.resolve()
                            and status["state"]
                            in ("running", "stopped", "exception", "fault")
                        ):
                            await call("debug_stop")
                            await call("debug_wait_for_stop", timeout=20)
                        for file, line in list(owned_points):
                            await call("debug_remove_breakpoint", file=file, line=line)
                    except Exception as error:
                        report["cleanup_error"] = str(error)
                    finally:
                        await call("debug_disconnect")
    finally:
        (ROOT / "tests/artifacts/linux-live-results.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Real Linux64 fixture acceptance through an explicitly selected disposable IDE/PAServer. Never opens user projects."
    )
    parser.add_argument("--ide-pid", type=int, required=True)
    parser.add_argument("--bridge-dir")
    parser.add_argument(
        "--client-config",
        default=str(
            Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
            / "skills/delphi-compiler-mcp/references/mcp_config.json"
        ),
    )
    parser.add_argument("--project")
    parser.add_argument("--remote-profile")
    parser.add_argument("--sdk-name")
    asyncio.run(main(parser.parse_args()))
