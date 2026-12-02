"""Scenario adapter over an independently installed Autopilot MCP server."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import uuid
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .toolchain import installed_configuration


def decode_result(response, artifacts: Path) -> dict:
    texts, images = [], []
    for block in response.content:
        if block.type == "text":
            try:
                texts.append(json.loads(block.text))
            except ValueError:
                texts.append({"text": block.text})
        elif block.type == "image":
            artifacts.mkdir(parents=True, exist_ok=True)
            path = artifacts / (uuid.uuid4().hex + ".png")
            path.write_bytes(base64.b64decode(block.data))
            images.append(str(path))
    value = (
        texts[0]
        if len(texts) == 1 and isinstance(texts[0], dict)
        else {"content": texts}
    )
    if images:
        value["images"] = images
    if response.isError or value.get("ok") is False:
        return {"success": False, "response": value}
    result = value.get("result", value)
    failed = isinstance(result, dict) and (
        bool(result.get("stoppedReason")) or result.get("matched") is False
    )
    return {"success": not failed, "response": value}


class AutopilotAdapter:
    def __init__(self, debugger, executable: Path | None = None):
        self.debugger = debugger
        self.executable = Path(
            executable
            or os.environ.get("AUTOPILOT_MCP_EXE")
            or installed_configuration()
            .get("components", {})
            .get("autopilot", {})
            .get("executable")
            or r"D:\tools\delphi-autopilot\Source\McpServer\Win32_Release\Autopilot.Mcp.exe"
        ).resolve()
        self.artifacts = (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "delphi-compiler-mcp/gui-artifacts"
        )
        self.queue = asyncio.Queue()
        self.task = None
        self.ready = None
        self.tools = {}

    async def _worker(self, ready):
        try:
            async with stdio_client(
                StdioServerParameters(command=str(self.executable))
            ) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    self.tools = {
                        t.name: t.model_dump(by_alias=True)
                        for t in (await client.list_tools()).tools
                    }
                    ready.set_result(True)
                    while (item := await self.queue.get()) is not None:
                        tool, args, future = item
                        try:
                            value = decode_result(
                                await client.call_tool(tool, args), self.artifacts
                            )
                            if not future.done():
                                future.set_result(value)
                        except Exception as error:
                            if not future.done():
                                future.set_exception(error)
        except BaseException as error:
            if not ready.done():
                ready.set_exception(error)
            while not self.queue.empty():
                item = self.queue.get_nowait()
                if item is not None and not item[2].done():
                    item[2].set_exception(
                        RuntimeError(
                            "Autopilot backend disconnected; do not replay GUI mutations"
                        )
                    )
            raise

    async def start(self):
        if self.task is None or self.task.done():
            if not self.executable.is_file():
                raise FileNotFoundError(self.executable)
            self.ready = asyncio.get_running_loop().create_future()
            self.task = asyncio.create_task(self._worker(self.ready))
        await asyncio.wait_for(asyncio.shield(self.ready), 15)

    async def close(self):
        if self.task:
            await self.queue.put(None)
            try:
                await asyncio.wait_for(self.task, 10)
            except (Exception, asyncio.CancelledError):
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def call(self, tool: str, args: dict):
        await self.start()
        if tool not in self.tools:
            raise ValueError(
                f"Unknown Autopilot tool: {tool}; inspect gui_backend_info"
            )
        pid = args.get("pid")
        if tool != "attach" and (not isinstance(pid, int) or pid <= 0):
            raise ValueError("An explicit target pid is required")
        if (
            self.debugger.rpc.writer is not None
            and pid
            and pid != getattr(self.debugger, "ide_pid", None)
        ):
            status = await self.debugger.call("debug/status")
            if (
                status.get("process_scope") != "remote"
                and status.get("process_id") == pid
                and status["state"]
                in (
                    "stopped",
                    "exception",
                    "fault",
                )
            ):
                raise RuntimeError(
                    "Target is stopped in the debugger. Continue before GUI operations."
                )
        future = asyncio.get_running_loop().create_future()
        await self.queue.put((tool, args, future))
        return await future

    async def scenario(self, pid: int, steps: list[dict]):
        if not 1 <= len(steps) <= 100:
            raise ValueError("Require 1..100 scenario steps")
        if pid <= 0:
            raise ValueError("pid must be positive")
        for step in steps:
            if (
                not isinstance(step.get("tool"), str)
                or not isinstance(step.get("arguments", {}), dict)
                or not isinstance(step.get("expect", {}), dict)
            ):
                raise ValueError(
                    "Each step requires tool, object arguments and object expect"
                )
            if step.get("arguments", {}).get("pid", pid) != pid:
                raise ValueError("A scenario may control only its selected pid")
        results = []
        for step in steps:
            args = dict(step.get("arguments", {}))
            if args.get("pid", pid) != pid:
                raise ValueError("A scenario may control only its selected pid")
            args["pid"] = pid
            try:
                value = await self.call(step["tool"], args)
            except Exception as error:
                results.append(
                    {"tool": step["tool"], "success": False, "error": str(error)}
                )
                break
            row = {"tool": step["tool"], **value}
            for key, expected in step.get("expect", {}).items():
                observed = value["response"]
                try:
                    for part in key.split("."):
                        observed = observed[part]
                except (KeyError, TypeError):
                    observed = {"missing": key}
                if observed != expected:
                    row.update(
                        success=False,
                        assertion={
                            "path": key,
                            "expected": expected,
                            "actual": observed,
                        },
                    )
                    break
            results.append(row)
            if not row["success"]:
                break
        passed = sum(bool(r["success"]) for r in results)
        return {
            "success": passed == len(steps),
            "passed": passed,
            "total": len(steps),
            "executed": len(results),
            "pid": pid,
            "steps": results,
        }

    def register_tools(self, mcp):
        @mcp.tool()
        async def gui_backend_info(tool: str | None = None) -> dict[str, Any]:
            """Discover the installed Autopilot backend and its native schemas (case-sensitive argument names). No vendor source/binary is bundled."""
            await self.start()
            if tool:
                if tool not in self.tools:
                    raise ValueError("Unknown tool")
                return self.tools[tool]
            return {
                "executable": str(self.executable),
                "tools": list(self.tools),
                "upstream": "https://github.com/GabrielOnDelphi/Autopilot-for-Delphi",
            }

        @mcp.tool()
        async def gui_call(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
            """Call one native Autopilot tool. Pass explicit pid except attach discovery. Checks nested bridge errors and stoppedReason; never replays on failure."""
            return await self.call(tool, arguments)

        @mcp.tool()
        async def gui_run_scenario(
            pid: int, steps: list[dict[str, Any]]
        ) -> dict[str, Any]:
            """Run sequential Autopilot steps: {tool, arguments, expect?}. expect maps response dotted paths to exact expected values, e.g. result.text. Stop on first error/mismatch; returns passed/total and evidence. No global input automation."""
            return await self.scenario(pid, steps)
